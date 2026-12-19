package main

import (
	"context"
	"flag"
	"fmt"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/promhttp"
	"go.uber.org/zap"

	"github.com/crypto-risk/market-data-service/internal/config"
	"github.com/crypto-risk/market-data-service/internal/exchanges"
	"github.com/crypto-risk/market-data-service/internal/grpc"
	"github.com/crypto-risk/market-data-service/internal/kafka"
	"github.com/crypto-risk/market-data-service/internal/models"
	"github.com/crypto-risk/market-data-service/internal/storage"
)

var (
	ticksReceived = prometheus.NewCounterVec(
		prometheus.CounterOpts{
			Name: "market_data_ticks_received_total",
			Help: "Total number of market ticks received",
		},
		[]string{"exchange", "symbol"},
	)
	ticksProduced = prometheus.NewCounterVec(
		prometheus.CounterOpts{
			Name: "market_data_ticks_produced_total",
			Help: "Total number of market ticks produced to Kafka",
		},
		[]string{"exchange", "symbol"},
	)
	ticksStored = prometheus.NewCounterVec(
		prometheus.CounterOpts{
			Name: "market_data_ticks_stored_total",
			Help: "Total number of market ticks stored in TimescaleDB",
		},
		[]string{"exchange", "symbol"},
	)
	reconnects = prometheus.NewCounterVec(
		prometheus.CounterOpts{
			Name: "market_data_reconnects_total",
			Help: "Total number of WebSocket reconnects",
		},
		[]string{"exchange"},
	)
	errors = prometheus.NewCounterVec(
		prometheus.CounterOpts{
			Name: "market_data_errors_total",
			Help: "Total number of errors",
		},
		[]string{"exchange", "operation"},
	)
	processingLatency = prometheus.NewHistogramVec(
		prometheus.HistogramOpts{
			Name:    "market_data_processing_latency_seconds",
			Help:    "Market tick processing latency in seconds",
			Buckets: prometheus.DefBuckets,
		},
		[]string{"exchange"},
	)
)

func init() {
	prometheus.MustRegister(ticksReceived, ticksProduced, ticksStored, reconnects, errors, processingLatency)
}

func main() {
	flag.String("config", "", "Path to config file")
	flag.Parse()

	cfg, err := config.Load()
	if err != nil {
		fmt.Fprintf(os.Stderr, "Failed to load config: %v\n", err)
		os.Exit(1)
	}

	logger, err := setupLogger(cfg.Logging)
	if err != nil {
		fmt.Fprintf(os.Stderr, "Failed to setup logger: %v\n", err)
		os.Exit(1)
	}
	defer logger.Sync()

	logger.Info("Starting Market Data Service",
		zap.String("kafka_topic", cfg.Kafka.Topic),
		zap.Int("grpc_port", cfg.GRPC.Port),
	)

	// Parse batch timeouts
	kafkaBatchTimeout, err := time.ParseDuration(cfg.Kafka.BatchTimeout)
	if err != nil {
		kafkaBatchTimeout = 100 * time.Millisecond
	}

	storageBatchTimeout, err := time.ParseDuration(cfg.Storage.TimescaleDB.BatchTimeout)
	if err != nil {
		storageBatchTimeout = time.Second
	}

	// Create Kafka producer
	producer := kafka.NewMarketTickProducer(
		cfg.Kafka.Brokers,
		cfg.Kafka.Topic,
		cfg.Kafka.BatchSize,
		kafkaBatchTimeout,
	)
	producer.SetLogger(logger)
	defer producer.Close()

	// Create TimescaleDB storage
	store, err := storage.NewTimescaleDBStorage(
		cfg.Storage.TimescaleDB.URL,
		cfg.Storage.TimescaleDB.PoolSize,
		cfg.Storage.TimescaleDB.BatchSize,
		storageBatchTimeout,
	)
	if err != nil {
		logger.Fatal("Failed to create TimescaleDB storage", zap.Error(err))
	}
	defer store.Close()

	// Start gRPC server
	grpcServer, _, err := grpc.StartGRPCServer(cfg.GRPC.Port, store, logger)
	if err != nil {
		logger.Fatal("Failed to start gRPC server", zap.Error(err))
	}
	defer grpcServer.GracefulStop()

	// Create exchange clients
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()

	exchangeClients := make([]ExchangeClient, 0)

	if cfg.Exchanges.Binance.Enabled {
		client := exchanges.NewBinanceClient(cfg.Exchanges.Binance.URL, cfg.Exchanges.Binance.Symbols)
		client.SetLogger(logger)
		exchangeClients = append(exchangeClients, client)
	}

	if cfg.Exchanges.Coinbase.Enabled {
		client := exchanges.NewCoinbaseClient(cfg.Exchanges.Coinbase.URL, cfg.Exchanges.Coinbase.Products)
		client.SetLogger(logger)
		exchangeClients = append(exchangeClients, client)
	}

	if cfg.Exchanges.Deribit.Enabled {
		client := exchanges.NewDeribitClient(cfg.Exchanges.Deribit.URL, cfg.Exchanges.Deribit.Instruments)
		client.SetLogger(logger)
		exchangeClients = append(exchangeClients, client)
	}

	// Start exchange clients
	for _, client := range exchangeClients {
		go runExchangeClient(ctx, client, producer, store, logger)
	}

	// Start metrics server
	go func() {
		http.Handle(cfg.Metrics.Path, promhttp.Handler())
		http.HandleFunc("/health", func(w http.ResponseWriter, r *http.Request) {
			w.WriteHeader(http.StatusOK)
			w.Write([]byte("OK"))
		})
		http.HandleFunc("/ready", func(w http.ResponseWriter, r *http.Request) {
			w.WriteHeader(http.StatusOK)
			w.Write([]byte("READY"))
		})
		addr := fmt.Sprintf(":%d", cfg.Metrics.Port)
		logger.Info("Starting metrics server", zap.String("addr", addr))
		if err := http.ListenAndServe(addr, nil); err != nil {
			logger.Error("Metrics server failed", zap.Error(err))
		}
	}()

	// Wait for shutdown signal
	sigCh := make(chan os.Signal, 1)
	signal.Notify(sigCh, syscall.SIGINT, syscall.SIGTERM)

	<-sigCh
	logger.Info("Shutdown signal received")
	cancel()

	// Give goroutines time to clean up
	time.Sleep(2 * time.Second)
	logger.Info("Market Data Service stopped")
}

type ExchangeClient interface {
	Connect(context.Context) error
	Ticks() <-chan models.MarketTick
	Close() error
}

func runExchangeClient(ctx context.Context, client ExchangeClient, producer *kafka.MarketTickProducer, store *storage.TimescaleDBStorage, logger *zap.Logger) {
	for {
		if err := client.Connect(ctx); err != nil {
			logger.Error("Failed to connect to exchange", zap.Error(err))
			select {
			case <-ctx.Done():
				return
			case <-time.After(5 * time.Second):
				continue
			}
		}

		ticks := client.Ticks()
		for {
			select {
			case <-ctx.Done():
				client.Close()
				return
			case tick, ok := <-ticks:
				if !ok {
					logger.Info("Exchange tick channel closed, reconnecting...")
					reconnects.WithLabelValues("unknown").Inc()
					break
				}

				start := time.Now()

				// Record metrics
				ticksReceived.WithLabelValues(string(tick.Exchange), tick.Symbol).Inc()

				// Produce to Kafka
				if err := producer.Write(ctx, tick); err != nil {
					logger.Error("Failed to produce tick to Kafka", zap.Error(err))
					errors.WithLabelValues(string(tick.Exchange), "kafka_produce").Inc()
				} else {
					ticksProduced.WithLabelValues(string(tick.Exchange), tick.Symbol).Inc()
				}

				// Store in TimescaleDB
				if err := store.Write(ctx, tick); err != nil {
					logger.Error("Failed to store tick in TimescaleDB", zap.Error(err))
					errors.WithLabelValues(string(tick.Exchange), "db_store").Inc()
				} else {
					ticksStored.WithLabelValues(string(tick.Exchange), tick.Symbol).Inc()
				}

				processingLatency.WithLabelValues(string(tick.Exchange)).Observe(time.Since(start).Seconds())
			}
		}

		select {
		case <-ctx.Done():
			client.Close()
			return
		case <-time.After(1 * time.Second):
		}
	}
}

func setupLogger(logging models.LoggingConfig) (*zap.Logger, error) {
	var level zap.AtomicLevel
	switch logging.Level {
	case "debug":
		level = zap.NewAtomicLevelAt(zap.DebugLevel)
	case "info":
		level = zap.NewAtomicLevelAt(zap.InfoLevel)
	case "warn":
		level = zap.NewAtomicLevelAt(zap.WarnLevel)
	case "error":
		level = zap.NewAtomicLevelAt(zap.ErrorLevel)
	default:
		level = zap.NewAtomicLevelAt(zap.InfoLevel)
	}

	var config zap.Config
	if logging.Format == "json" {
		config = zap.NewProductionConfig()
	} else {
		config = zap.NewDevelopmentConfig()
	}
	config.Level = level

	return config.Build()
}