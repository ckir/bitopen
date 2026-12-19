package kafka

import (
	"context"
	"fmt"
	"log/slog"
	"time"

	"github.com/segmentio/kafka-go"
	"google.golang.org/protobuf/proto"

	"github.com/crypto-risk/alerting-service/internal/models"
	"github.com/crypto-risk/alerting-service/internal/notifiers"
	"github.com/crypto-risk/alerting-service/internal/rules"
	cryptoriskv1 "github.com/crypto-risk/proto/crypto_risk/v1"
)

const (
	defaultCommitInterval = 5 * time.Second
	defaultMaxRetries     = 3
	defaultRetryBackoff   = 100 * time.Millisecond
)

// MessageReader abstracts kafka.Reader for testing.
type MessageReader interface {
	FetchMessage(ctx context.Context) (kafka.Message, error)
	CommitMessages(ctx context.Context, msgs ...kafka.Message) error
	Close() error
}

// AlertSaver persists fired alerts.
type AlertSaver interface {
	SaveAlert(ctx context.Context, alert models.Alert) error
}

// MetricsHooks holds callbacks for Prometheus metrics recording.
type MetricsHooks struct {
	OnSignalProcessed   func()
	OnAlertTriggered    func(rule, severity string)
	OnNotificationSent  func(notifier, status string)
	OnProcessingLatency func(seconds float64)
}

// SignalConsumer consumes protobuf Signal messages from Kafka, evaluates rules,
// sends notifications, persists alerts, and publishes Alert protos to alerts.v1.
type SignalConsumer struct {
	reader         MessageReader
	ruleEngine     *rules.RuleEngine
	notifierReg    *notifiers.NotifierRegistry
	alertProducer  AlertPublisher
	dlqProducer    DLQPublisher
	alertStore     AlertSaver
	metrics        MetricsHooks
	logger         *slog.Logger
	commitInterval time.Duration
	maxRetries     int
	retryBackoff   time.Duration
}

// NewSignalConsumer creates a SignalConsumer configured with StartOffset=kafka.FirstOffset
// and the provided commitInterval.
func NewSignalConsumer(
	brokers []string,
	topic string,
	groupID string,
	commitInterval time.Duration,
	ruleEngine *rules.RuleEngine,
	notifierReg *notifiers.NotifierRegistry,
	alertProducer AlertPublisher,
	dlqProducer DLQPublisher,
	alertStore AlertSaver,
	metrics MetricsHooks,
	logger *slog.Logger,
) *SignalConsumer {
	if commitInterval <= 0 {
		commitInterval = defaultCommitInterval
	}

	reader := kafka.NewReader(kafka.ReaderConfig{
		Brokers:        brokers,
		Topic:          topic,
		GroupID:        groupID,
		MinBytes:       1,
		MaxBytes:       10e6,
		CommitInterval: commitInterval,
		StartOffset:    kafka.FirstOffset,
	})

	return &SignalConsumer{
		reader:         reader,
		ruleEngine:     ruleEngine,
		notifierReg:    notifierReg,
		alertProducer:  alertProducer,
		dlqProducer:    dlqProducer,
		alertStore:     alertStore,
		metrics:        metrics,
		logger:         logger,
		commitInterval: commitInterval,
		maxRetries:     defaultMaxRetries,
		retryBackoff:   defaultRetryBackoff,
	}
}

// Start begins consuming messages until ctx is cancelled.
func (c *SignalConsumer) Start(ctx context.Context) error {
	c.logger.Info("Starting signal consumer")

	for {
		select {
		case <-ctx.Done():
			c.logger.Info("Context cancelled, stopping consumer")
			return c.reader.Close()
		default:
			msg, err := c.reader.FetchMessage(ctx)
			if err != nil {
				if ctx.Err() != nil {
					return ctx.Err()
				}
				c.logger.Error("Failed to fetch message", "error", err)
				continue
			}

			if err := c.processWithRetry(ctx, msg); err != nil {
				c.logger.Error("Message processing failed after retries, sending to DLQ",
					"topic", msg.Topic,
					"partition", msg.Partition,
					"offset", msg.Offset,
					"error", err,
				)
				if c.dlqProducer != nil {
					if dlqErr := c.dlqProducer.PublishDLQ(ctx, msg, err.Error()); dlqErr != nil {
						c.logger.Error("Failed to publish to DLQ", "error", dlqErr)
						// Do not commit if DLQ publish itself failed
						continue
					}
				}
			}

			if err := c.reader.CommitMessages(ctx, msg); err != nil {
				c.logger.Error("Failed to commit message", "error", err)
			}
		}
	}
}

func (c *SignalConsumer) processWithRetry(ctx context.Context, msg kafka.Message) error {
	var lastErr error
	backoff := c.retryBackoff
	if backoff <= 0 {
		backoff = defaultRetryBackoff
	}
	attempts := c.maxRetries
	if attempts <= 0 {
		attempts = 1
	}

	for attempt := 1; attempt <= attempts; attempt++ {
		if err := c.processMessage(ctx, msg); err != nil {
			lastErr = err
			if attempt < attempts {
				select {
				case <-ctx.Done():
					return ctx.Err()
				case <-time.After(backoff):
					backoff *= 2
				}
			}
			continue
		}
		return nil
	}
	return lastErr
}

func (c *SignalConsumer) processMessage(ctx context.Context, msg kafka.Message) error {
	start := time.Now()
	defer func() {
		if c.metrics.OnSignalProcessed != nil {
			c.metrics.OnSignalProcessed()
		}
		if c.metrics.OnProcessingLatency != nil {
			c.metrics.OnProcessingLatency(time.Since(start).Seconds())
		}
	}()

	var pbSignal cryptoriskv1.Signal
	if err := proto.Unmarshal(msg.Value, &pbSignal); err != nil {
		return fmt.Errorf("failed to unmarshal signal proto: %w", err)
	}

	signal := signalProtoToModel(&pbSignal)

	c.logger.Debug("Received signal",
		"signal_id", signal.SignalID,
		"curve", signal.Curve,
		"break_prob_1y", signal.BreakProb1Y,
	)

	// Evaluate rules
	alerts := c.ruleEngine.Evaluate(signal)
	if len(alerts) == 0 {
		c.logger.Debug("No alerts triggered", "signal_id", signal.SignalID)
		return nil
	}

	c.logger.Info("Alerts triggered", "count", len(alerts), "signal_id", signal.SignalID)

	// Process each fired alert
	for _, alert := range alerts {
		if c.metrics.OnAlertTriggered != nil {
			c.metrics.OnAlertTriggered(alert.Rule, alert.Severity)
		}

		c.logger.Info("Sending alert",
			"alert_id", alert.ID,
			"rule", alert.Rule,
			"severity", alert.Severity,
		)

		c.sendNotificationsWithRetry(ctx, alert)

		// Persist and publish alert even if all notifiers failed
		if c.alertStore != nil {
			if err := c.alertStore.SaveAlert(ctx, alert); err != nil {
				c.logger.Error("Failed to persist alert", "alert_id", alert.ID, "error", err)
			}
		}

		if c.alertProducer != nil {
			if err := c.alertProducer.PublishAlert(ctx, alert); err != nil {
				c.logger.Error("Failed to publish alert to Kafka", "alert_id", alert.ID, "error", err)
			}
		}
	}

	return nil
}

func (c *SignalConsumer) sendNotificationsWithRetry(ctx context.Context, alert models.Alert) {
	if c.notifierReg == nil {
		return
	}

	attempts := c.maxRetries
	if attempts <= 0 {
		attempts = 1
	}
	backoff := c.retryBackoff
	if backoff <= 0 {
		backoff = defaultRetryBackoff
	}

	for attempt := 1; attempt <= attempts; attempt++ {
		errs := c.notifierReg.SendAll(ctx, alert)
		if len(errs) == 0 {
			if c.metrics.OnNotificationSent != nil {
				c.metrics.OnNotificationSent("all", "success")
			}
			return
		}

		for _, err := range errs {
			c.logger.Error("Failed to send notification",
				"alert_id", alert.ID,
				"attempt", attempt,
				"error", err,
			)
		}
		if c.metrics.OnNotificationSent != nil {
			c.metrics.OnNotificationSent("all", "error")
		}

		if attempt < attempts {
			select {
			case <-ctx.Done():
				return
			case <-time.After(backoff):
				backoff *= 2
			}
		}
	}
}

func signalProtoToModel(pb *cryptoriskv1.Signal) models.Signal {
	ts := time.Now()
	if pb.GetTimestamp() != nil {
		ts = pb.GetTimestamp().AsTime()
	}

	return models.Signal{
		SignalID:         pb.GetSignalId(),
		Timestamp:        ts,
		Curve:            pb.GetCurve().String(),
		BreakProb1Y:      pb.GetBreakProb_1Y(),
		BreakProb5Y:      pb.GetBreakProb_5Y(),
		ExpectedConstant: pb.GetExpectedConstant(),
		Confidence:       pb.GetConfidence(),
		EvidenceIDs:      pb.GetEvidenceIds(),
		ModelVersion:     pb.GetModelVersion(),
	}
}

// Close closes the underlying reader and producers.
func (c *SignalConsumer) Close() error {
	var firstErr error
	if c.reader != nil {
		if err := c.reader.Close(); err != nil && firstErr == nil {
			firstErr = err
		}
	}
	if c.alertProducer != nil {
		if err := c.alertProducer.Close(); err != nil && firstErr == nil {
			firstErr = err
		}
	}
	if c.dlqProducer != nil {
		if err := c.dlqProducer.Close(); err != nil && firstErr == nil {
			firstErr = err
		}
	}
	return firstErr
}
