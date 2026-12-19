package kafka

import (
	"context"
	"errors"
	"io"
	"log/slog"
	"sync"
	"testing"
	"time"

	"github.com/segmentio/kafka-go"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
	"google.golang.org/protobuf/proto"
	"google.golang.org/protobuf/types/known/timestamppb"

	"github.com/crypto-risk/alerting-service/internal/models"
	"github.com/crypto-risk/alerting-service/internal/notifiers"
	"github.com/crypto-risk/alerting-service/internal/rules"
	cryptoriskv1 "github.com/crypto-risk/proto/crypto_risk/v1"
)

type mockReader struct {
	mu        sync.Mutex
	messages  []kafka.Message
	idx       int
	committed []kafka.Message
	closed    bool
	cancelFn  context.CancelFunc
}

func (m *mockReader) FetchMessage(ctx context.Context) (kafka.Message, error) {
	m.mu.Lock()
	if m.idx >= len(m.messages) {
		m.mu.Unlock()
		if m.cancelFn != nil {
			m.cancelFn()
		}
		<-ctx.Done()
		return kafka.Message{}, ctx.Err()
	}
	msg := m.messages[m.idx]
	m.idx++
	m.mu.Unlock()
	return msg, nil
}

func (m *mockReader) CommitMessages(_ context.Context, msgs ...kafka.Message) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.committed = append(m.committed, msgs...)
	return nil
}

func (m *mockReader) Close() error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.closed = true
	return nil
}

type mockAlertPublisher struct {
	mu     sync.Mutex
	alerts []models.Alert
}

func (m *mockAlertPublisher) PublishAlert(_ context.Context, alert models.Alert) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.alerts = append(m.alerts, alert)
	return nil
}

func (m *mockAlertPublisher) Close() error { return nil }

type mockDLQPublisher struct {
	mu      sync.Mutex
	msgs    []kafka.Message
	reasons []string
}

func (m *mockDLQPublisher) PublishDLQ(_ context.Context, msg kafka.Message, reason string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.msgs = append(m.msgs, msg)
	m.reasons = append(m.reasons, reason)
	return nil
}

func (m *mockDLQPublisher) Close() error { return nil }

type mockAlertStore struct {
	mu     sync.Mutex
	alerts []models.Alert
}

func (m *mockAlertStore) SaveAlert(_ context.Context, alert models.Alert) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.alerts = append(m.alerts, alert)
	return nil
}

type failingNotifier struct {
	mu    sync.Mutex
	calls int
}

func (n *failingNotifier) Name() string { return "failing-test" }

func (n *failingNotifier) Send(_ context.Context, _ models.Alert) error {
	n.mu.Lock()
	defer n.mu.Unlock()
	n.calls++
	return errors.New("notifier unavailable")
}

func testLogger() *slog.Logger {
	return slog.New(slog.NewTextHandler(io.Discard, nil))
}

func TestNewSignalConsumer_StartOffsetAndCommitInterval(t *testing.T) {
	engine, err := rules.NewRuleEngine(rules.DefaultRules())
	require.NoError(t, err)

	commitInterval := 12 * time.Second
	c := NewSignalConsumer(
		[]string{"localhost:9092"},
		"signals.v1",
		"alerting-group",
		commitInterval,
		engine,
		notifiers.NewNotifierRegistry(),
		nil,
		nil,
		nil,
		MetricsHooks{},
		testLogger(),
	)
	defer c.Close()

	kr, ok := c.reader.(*kafka.Reader)
	require.True(t, ok, "reader should be *kafka.Reader")
	cfg := kr.Config()
	assert.Equal(t, kafka.FirstOffset, cfg.StartOffset)
	assert.Equal(t, commitInterval, cfg.CommitInterval)
	assert.Equal(t, commitInterval, c.commitInterval)
}

func TestSignalConsumer_ProtoDecodeAndAlertsEmission(t *testing.T) {
	engine, err := rules.NewRuleEngine([]models.Rule{
		{
			Name:      "high-break-prob",
			Condition: "signal.break_prob_1y > 0.5",
			Severity:  "critical",
			Cooldown:  0,
		},
	})
	require.NoError(t, err)

	expConst := 0.123
	pbSignal := &cryptoriskv1.Signal{
		SignalId:         "sig-proto-1",
		Timestamp:        timestamppb.New(time.Now().UTC()),
		Curve:            cryptoriskv1.Curve_CURVE_SECP256K1,
		BreakProb_1Y:     0.85,
		BreakProb_5Y:     0.95,
		ExpectedConstant: &expConst,
		Confidence:       0.92,
		EvidenceIds:      []string{"ev-1"},
		ModelVersion:     "v1.0.0",
	}
	raw, err := proto.Marshal(pbSignal)
	require.NoError(t, err)

	ctx, cancel := context.WithCancel(context.Background())
	reader := &mockReader{
		messages: []kafka.Message{{Topic: "signals.v1", Offset: 0, Value: raw}},
		cancelFn: cancel,
	}
	alertPub := &mockAlertPublisher{}
	dlqPub := &mockDLQPublisher{}
	alertStore := &mockAlertStore{}

	var signalsCount, alertsCount int
	c := &SignalConsumer{
		reader:        reader,
		ruleEngine:    engine,
		notifierReg:   notifiers.NewNotifierRegistry(),
		alertProducer: alertPub,
		dlqProducer:   dlqPub,
		alertStore:    alertStore,
		logger:        testLogger(),
		maxRetries:    2,
		retryBackoff:  1 * time.Millisecond,
		metrics: MetricsHooks{
			OnSignalProcessed: func() { signalsCount++ },
			OnAlertTriggered:  func(_, _ string) { alertsCount++ },
		},
	}

	err = c.Start(ctx)
	assert.ErrorIs(t, err, context.Canceled)

	assert.Equal(t, 1, signalsCount)
	assert.Equal(t, 1, alertsCount)
	require.Len(t, alertPub.alerts, 1)
	assert.Equal(t, "sig-proto-1", alertPub.alerts[0].Signal.SignalID)
	assert.Equal(t, "CURVE_SECP256K1", alertPub.alerts[0].Signal.Curve)
	require.Len(t, alertStore.alerts, 1)
	assert.Empty(t, dlqPub.msgs)
	assert.Len(t, reader.committed, 1)

	// Verify proto conversion for alerts.v1
	pbAlert := alertModelToProto(alertPub.alerts[0])
	marshaledAlert, err := proto.Marshal(pbAlert)
	require.NoError(t, err)
	var decoded cryptoriskv1.Alert
	require.NoError(t, proto.Unmarshal(marshaledAlert, &decoded))
	assert.Equal(t, alertPub.alerts[0].ID, decoded.GetAlertId())
	assert.Equal(t, "sig-proto-1", decoded.GetSignal().GetSignalId())
}

func TestSignalConsumer_DLQOnInvalidProto(t *testing.T) {
	engine, err := rules.NewRuleEngine(rules.DefaultRules())
	require.NoError(t, err)

	ctx, cancel := context.WithCancel(context.Background())
	badMsg := kafka.Message{
		Topic:     "signals.v1",
		Partition: 0,
		Offset:    42,
		Key:       []byte("bad-key"),
		Value:     []byte{0xff, 0xff, 0xff, 0xff}, // invalid protobuf wire format
	}
	reader := &mockReader{
		messages: []kafka.Message{badMsg},
		cancelFn: cancel,
	}
	dlqPub := &mockDLQPublisher{}

	c := &SignalConsumer{
		reader:       reader,
		ruleEngine:   engine,
		notifierReg:  notifiers.NewNotifierRegistry(),
		dlqProducer:  dlqPub,
		logger:       testLogger(),
		maxRetries:   3,
		retryBackoff: 1 * time.Millisecond,
	}

	err = c.Start(ctx)
	assert.ErrorIs(t, err, context.Canceled)

	require.Len(t, dlqPub.msgs, 1)
	assert.Equal(t, badMsg.Value, dlqPub.msgs[0].Value)
	assert.Contains(t, dlqPub.reasons[0], "failed to unmarshal signal proto")
	assert.Len(t, reader.committed, 1, "poisoned message should be committed after DLQ")
}

func TestSignalConsumer_NotifierFailureStillPersistsAndPublishes(t *testing.T) {
	engine, err := rules.NewRuleEngine([]models.Rule{
		{
			Name:      "always-fire",
			Condition: "signal.break_prob_1y > 0.1",
			Severity:  "warning",
			Cooldown:  0,
		},
	})
	require.NoError(t, err)

	reg := notifiers.NewNotifierRegistry()
	fn := &failingNotifier{}
	reg.Register(fn)

	pbSignal := &cryptoriskv1.Signal{
		SignalId:     "sig-notify-fail",
		Timestamp:    timestamppb.New(time.Now().UTC()),
		Curve:        cryptoriskv1.Curve_CURVE_P256,
		BreakProb_1Y: 0.75,
	}
	raw, err := proto.Marshal(pbSignal)
	require.NoError(t, err)

	ctx, cancel := context.WithCancel(context.Background())
	reader := &mockReader{
		messages: []kafka.Message{{Topic: "signals.v1", Offset: 1, Value: raw}},
		cancelFn: cancel,
	}
	alertPub := &mockAlertPublisher{}
	alertStore := &mockAlertStore{}

	c := &SignalConsumer{
		reader:        reader,
		ruleEngine:    engine,
		notifierReg:   reg,
		alertProducer: alertPub,
		alertStore:    alertStore,
		logger:        testLogger(),
		maxRetries:    3,
		retryBackoff:  1 * time.Millisecond,
	}

	err = c.Start(ctx)
	assert.ErrorIs(t, err, context.Canceled)

	assert.Equal(t, 3, fn.calls, "notifier should be retried maxRetries times")
	require.Len(t, alertStore.alerts, 1, "alert should still be persisted when notifiers fail")
	require.Len(t, alertPub.alerts, 1, "alert should still be published when notifiers fail")
}
