package kafka

import (
	"context"
	"encoding/json"
	"fmt"
	"log/slog"
	"time"

	"github.com/segmentio/kafka-go"

	"github.com/crypto-risk/alerting-service/internal/models"
	"github.com/crypto-risk/alerting-service/internal/notifiers"
	"github.com/crypto-risk/alerting-service/internal/rules"
)

type SignalConsumer struct {
	reader       *kafka.Reader
	ruleEngine   *rules.RuleEngine
	notifierReg  *notifiers.NotifierRegistry
	logger       *slog.Logger
	commitInterval time.Duration
}

func NewSignalConsumer(
	brokers []string,
	topic string,
	groupID string,
	ruleEngine *rules.RuleEngine,
	notifierReg *notifiers.NotifierRegistry,
	logger *slog.Logger,
) *SignalConsumer {
	reader := kafka.NewReader(kafka.ReaderConfig{
		Brokers:        brokers,
		Topic:          topic,
		GroupID:        groupID,
		MinBytes:       1,
		MaxBytes:       10e6,
		CommitInterval: 5 * time.Second,
		StartOffset:    kafka.LastOffset,
	})

	return &SignalConsumer{
		reader:         reader,
		ruleEngine:     ruleEngine,
		notifierReg:    notifierReg,
		logger:         logger,
		commitInterval: 5 * time.Second,
	}
}

func (c *SignalConsumer) Start(ctx context.Context) error {
	c.logger.Info("Starting signal consumer", "topic", c.reader.Config().Topic)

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

			if err := c.processMessage(ctx, msg); err != nil {
				c.logger.Error("Failed to process message", "error", err)
				// Don't commit on error, let it be retried
				continue
			}

			if err := c.reader.CommitMessages(ctx, msg); err != nil {
				c.logger.Error("Failed to commit message", "error", err)
			}
		}
	}
}

func (c *SignalConsumer) processMessage(ctx context.Context, msg kafka.Message) error {
	var signal models.Signal
	if err := json.Unmarshal(msg.Value, &signal); err != nil {
		return fmt.Errorf("failed to unmarshal signal: %w", err)
	}

	// Ensure timestamp is set
	if signal.Timestamp.IsZero() {
		signal.Timestamp = time.Now()
	}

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

	// Send notifications
	for _, alert := range alerts {
		c.logger.Info("Sending alert",
			"alert_id", alert.ID,
			"rule", alert.Rule,
			"severity", alert.Severity,
		)

		errs := c.notifierReg.SendAll(ctx, alert)
		for _, err := range errs {
			c.logger.Error("Failed to send notification", "alert_id", alert.ID, "error", err)
		}
	}

	return nil
}

func (c *SignalConsumer) Close() error {
	return c.reader.Close()
}