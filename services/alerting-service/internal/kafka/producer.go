package kafka

import (
	"context"
	"fmt"
	"time"

	"github.com/segmentio/kafka-go"
	"google.golang.org/protobuf/proto"
	"google.golang.org/protobuf/types/known/timestamppb"

	"github.com/crypto-risk/alerting-service/internal/models"
	cryptoriskv1 "github.com/crypto-risk/proto/crypto_risk/v1"
)

const (
	AlertsTopic = "alerts.v1"
	DLQTopic    = "signals.dlq.v1"
)

// AlertPublisher publishes fired alerts to Kafka.
type AlertPublisher interface {
	PublishAlert(ctx context.Context, alert models.Alert) error
	Close() error
}

// DLQPublisher publishes failed messages to the dead-letter queue topic.
type DLQPublisher interface {
	PublishDLQ(ctx context.Context, msg kafka.Message, reason string) error
	Close() error
}

// AlertProducer publishes Alert protobuf messages to alerts.v1.
type AlertProducer struct {
	writer *kafka.Writer
}

// NewAlertProducer creates a new AlertProducer for the given brokers and topic.
// If topic is empty, it defaults to AlertsTopic ("alerts.v1").
func NewAlertProducer(brokers []string, topic string) *AlertProducer {
	if topic == "" {
		topic = AlertsTopic
	}
	return &AlertProducer{
		writer: &kafka.Writer{
			Addr:         kafka.TCP(brokers...),
			Topic:        topic,
			Balancer:     &kafka.LeastBytes{},
			RequiredAcks: kafka.RequireAll,
			BatchTimeout: 10 * time.Millisecond,
		},
	}
}

// PublishAlert converts a models.Alert to a crypto_risk.v1.Alert proto and writes it to Kafka.
func (p *AlertProducer) PublishAlert(ctx context.Context, alert models.Alert) error {
	pbAlert := alertModelToProto(alert)
	payload, err := proto.Marshal(pbAlert)
	if err != nil {
		return fmt.Errorf("marshal alert proto: %w", err)
	}

	return p.writer.WriteMessages(ctx, kafka.Message{
		Key:   []byte(alert.ID),
		Value: payload,
	})
}

// Close closes the underlying Kafka writer.
func (p *AlertProducer) Close() error {
	if p.writer == nil {
		return nil
	}
	return p.writer.Close()
}

// DLQProducer publishes failed signal messages to signals.dlq.v1.
type DLQProducer struct {
	writer *kafka.Writer
}

// NewDLQProducer creates a new DLQProducer for the given brokers.
func NewDLQProducer(brokers []string) *DLQProducer {
	return &DLQProducer{
		writer: &kafka.Writer{
			Addr:         kafka.TCP(brokers...),
			Topic:        DLQTopic,
			Balancer:     &kafka.LeastBytes{},
			RequiredAcks: kafka.RequireAll,
			BatchTimeout: 10 * time.Millisecond,
		},
	}
}

// PublishDLQ forwards a failed Kafka message to the DLQ topic with failure metadata headers.
func (p *DLQProducer) PublishDLQ(ctx context.Context, msg kafka.Message, reason string) error {
	headers := append([]kafka.Header{}, msg.Headers...)
	headers = append(headers,
		kafka.Header{Key: "dlq-reason", Value: []byte(reason)},
		kafka.Header{Key: "original-topic", Value: []byte(msg.Topic)},
	)
	return p.writer.WriteMessages(ctx, kafka.Message{
		Key:     msg.Key,
		Value:   msg.Value,
		Headers: headers,
	})
}

// Close closes the underlying Kafka writer.
func (p *DLQProducer) Close() error {
	if p.writer == nil {
		return nil
	}
	return p.writer.Close()
}

func alertModelToProto(a models.Alert) *cryptoriskv1.Alert {
	expConst := a.Signal.ExpectedConstant
	return &cryptoriskv1.Alert{
		AlertId:  a.ID,
		RuleId:   a.Rule,
		RuleName: a.Rule,
		Severity: a.Severity,
		FiredAt:  timestamppb.New(a.Timestamp),
		Message:  a.Message,
		Signal: &cryptoriskv1.Signal{
			SignalId:         a.Signal.SignalID,
			Timestamp:        timestamppb.New(a.Signal.Timestamp),
			Curve:            curveFromString(a.Signal.Curve),
			BreakProb_1Y:     a.Signal.BreakProb1Y,
			BreakProb_5Y:     a.Signal.BreakProb5Y,
			ExpectedConstant: &expConst,
			Confidence:       a.Signal.Confidence,
			EvidenceIds:      a.Signal.EvidenceIDs,
			ModelVersion:     a.Signal.ModelVersion,
		},
	}
}

func curveFromString(s string) cryptoriskv1.Curve {
	if v, ok := cryptoriskv1.Curve_value[s]; ok {
		return cryptoriskv1.Curve(v)
	}
	return cryptoriskv1.Curve_CURVE_UNSPECIFIED
}
