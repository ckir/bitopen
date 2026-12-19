package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"

	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/promhttp"
	"github.com/spf13/viper"

	"github.com/crypto-risk/alerting-service/internal/config"
	"github.com/crypto-risk/alerting-service/internal/kafka"
	"github.com/crypto-risk/alerting-service/internal/models"
	"github.com/crypto-risk/alerting-service/internal/notifiers"
	"github.com/crypto-risk/alerting-service/internal/rules"
	"github.com/crypto-risk/alerting-service/internal/store"
)

var (
	alertsTriggered = prometheus.NewCounterVec(
		prometheus.CounterOpts{
			Name: "alerting_alerts_triggered_total",
			Help: "Total number of alerts triggered",
		},
		[]string{"rule", "severity"},
	)
	alertsSent = prometheus.NewCounterVec(
		prometheus.CounterOpts{
			Name: "alerting_notifications_sent_total",
			Help: "Total number of notifications sent",
		},
		[]string{"notifier", "status"},
	)
	signalsProcessed = prometheus.NewCounter(
		prometheus.CounterOpts{
			Name: "alerting_signals_processed_total",
			Help: "Total number of signals processed",
		},
	)
	processingLatency = prometheus.NewHistogram(
		prometheus.HistogramOpts{
			Name:    "alerting_processing_latency_seconds",
			Help:    "Signal processing latency in seconds",
			Buckets: prometheus.DefBuckets,
		},
	)
)

func init() {
	prometheus.MustRegister(alertsTriggered, alertsSent, signalsProcessed, processingLatency)
}

func main() {
	configPath := flag.String("config", "", "Path to config file")
	flag.Parse()

	cfg, err := config.Load(*configPath)
	if err != nil {
		slog.Error("Failed to load config", "error", err)
		os.Exit(1)
	}

	// Setup logger
	logger := setupLogger(cfg.Logging)
	slog.SetDefault(logger)

	logger.Info("Starting Alerting Service",
		"kafka_topic", cfg.Kafka.Topic,
		"kafka_group", cfg.Kafka.GroupID,
	)

	// Create rule engine
	ruleList := rules.DefaultRules()
	if cfg.Rules.RulesFile != "" {
		rv := viper.New()
		rv.SetConfigFile(cfg.Rules.RulesFile)
		if err := rv.ReadInConfig(); err != nil {
			logger.Error("Failed to read rules file", "path", cfg.Rules.RulesFile, "error", err)
			os.Exit(1)
		}
		var fileRules []models.Rule
		if err := rv.UnmarshalKey("rules", &fileRules); err != nil {
			logger.Error("Failed to unmarshal rules file", "path", cfg.Rules.RulesFile, "error", err)
			os.Exit(1)
		}
		if len(fileRules) > 0 {
			ruleList = fileRules
		}
	}

	ruleEngine, err := rules.NewRuleEngine(ruleList)
	if err != nil {
		logger.Error("Failed to create rule engine", "error", err)
		os.Exit(1)
	}

	// Create notifier registry
	notifierReg := notifiers.NewNotifierRegistry()
	for _, n := range notifiers.BuildNotifiers(models.NotifierConfig(cfg.Notifiers)) {
		notifierReg.Register(n)
		logger.Info("Registered notifier", "name", n.Name())
	}

	// Run consumer context
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()

	// Optional alert store
	var alertStore *store.AlertStore
	if cfg.Database.URL != "" {
		alertStore, err = store.NewAlertStore(ctx, cfg.Database.URL)
		if err != nil {
			logger.Error("Failed to connect to alert store", "error", err)
			os.Exit(1)
		}
		defer alertStore.Close()
		logger.Info("Connected to alert store")
	}

	// Create Kafka producers for alerts.v1 and signals.dlq.v1
	alertProducer := kafka.NewAlertProducer(cfg.Kafka.Brokers, kafka.AlertsTopic)
	dlqProducer := kafka.NewDLQProducer(cfg.Kafka.Brokers)

	metricsHooks := kafka.MetricsHooks{
		OnSignalProcessed: func() {
			signalsProcessed.Inc()
		},
		OnAlertTriggered: func(rule, severity string) {
			alertsTriggered.WithLabelValues(rule, severity).Inc()
		},
		OnNotificationSent: func(notifier, status string) {
			alertsSent.WithLabelValues(notifier, status).Inc()
		},
		OnProcessingLatency: func(seconds float64) {
			processingLatency.Observe(seconds)
		},
	}

	// Create signal consumer
	consumer := kafka.NewSignalConsumer(
		cfg.Kafka.Brokers,
		cfg.Kafka.Topic,
		cfg.Kafka.GroupID,
		cfg.Kafka.CommitInterval,
		ruleEngine,
		notifierReg,
		alertProducer,
		dlqProducer,
		alertStore,
		metricsHooks,
		logger,
	)

	// Start metrics server
	mux := http.NewServeMux()
	mux.Handle(cfg.Metrics.Path, promhttp.Handler())
	mux.HandleFunc("/health", func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
		w.Write([]byte("OK"))
	})
	mux.HandleFunc("/ready", func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
		w.Write([]byte("READY"))
	})

	metricsSrv := &http.Server{
		Addr:              fmt.Sprintf(":%d", cfg.Metrics.Port),
		Handler:           mux,
		ReadHeaderTimeout: 5 * time.Second,
	}

	go func() {
		logger.Info("Starting metrics server", "addr", metricsSrv.Addr)
		if err := metricsSrv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
			logger.Error("Metrics server failed", "error", err)
		}
	}()

	// Handle shutdown signals
	sigCh := make(chan os.Signal, 1)
	signal.Notify(sigCh, syscall.SIGINT, syscall.SIGTERM)

	go func() {
		<-sigCh
		logger.Info("Shutdown signal received")
		cancel()
	}()

	// Process signals
	err = consumer.Start(ctx)
	if err != nil && !errors.Is(err, context.Canceled) {
		logger.Error("Consumer error", "error", err)
		os.Exit(1)
	}

	shutdownCtx, shutdownCancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer shutdownCancel()
	if err := metricsSrv.Shutdown(shutdownCtx); err != nil {
		logger.Error("Metrics server shutdown error", "error", err)
	}

	logger.Info("Alerting service stopped")
}

func setupLogger(logging config.LoggingConfig) *slog.Logger {
	var level slog.Level
	switch strings.ToLower(logging.Level) {
	case "debug":
		level = slog.LevelDebug
	case "info":
		level = slog.LevelInfo
	case "warn":
		level = slog.LevelWarn
	case "error":
		level = slog.LevelError
	default:
		level = slog.LevelInfo
	}

	opts := &slog.HandlerOptions{
		Level: level,
	}

	var handler slog.Handler
	if logging.Format == "json" {
		handler = slog.NewJSONHandler(os.Stdout, opts)
	} else {
		handler = slog.NewTextHandler(os.Stdout, opts)
	}

	return slog.New(handler)
}