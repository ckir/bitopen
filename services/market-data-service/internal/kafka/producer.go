package kafka

import (
	"context"
	"encoding/json"
	"fmt"
	"sync"
	"time"

	"github.com/segmentio/kafka-go"
	"go.uber.org/zap"

	"github.com/crypto-risk/market-data-service/internal/models"
)

type MarketTickProducer struct {
	writer    *kafka.Writer
	logger    *zap.Logger
	batchSize int
	batchTimeout time.Duration
	mu        sync.Mutex
	buffer    []models.MarketTick
	flushTimer *time.Timer
	closed    bool
}

func NewMarketTickProducer(brokers []string, topic string, batchSize int, batchTimeout time.Duration) *MarketTickProducer {
	writer := &kafka.Writer{
		Addr:         kafka.TCP(brokers...),
		Topic:        topic,
		Balancer:     &kafka.LeastBytes{},
		BatchSize:    batchSize,
		BatchTimeout: batchTimeout,
		RequiredAcks: kafka.RequireOne,
		Async:        false,
		Compression:  kafka.Snappy,
	}

	return &MarketTickProducer{
		writer:       writer,
		logger:       zap.NewNop(),
		batchSize:    batchSize,
		batchTimeout: batchTimeout,
		buffer:       make([]models.MarketTick, 0, batchSize),
	}
}

func (p *MarketTickProducer) SetLogger(logger *zap.Logger) {
	p.logger = logger
}

func (p *MarketTickProducer) Write(ctx context.Context, tick models.MarketTick) error {
	p.mu.Lock()
	defer p.mu.Unlock()

	if p.closed {
		return fmt.Errorf("producer closed")
	}

	p.buffer = append(p.buffer, tick)

	if len(p.buffer) >= p.batchSize {
		return p.flushLocked(ctx)
	}

	// Start flush timer if not already running
	if p.flushTimer == nil {
		p.flushTimer = time.AfterFunc(p.batchTimeout, func() {
			p.mu.Lock()
			defer p.mu.Unlock()
			if len(p.buffer) > 0 {
				ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
				defer cancel()
				_ = p.flushLocked(ctx)
			}
		})
	}

	return nil
}

func (p *MarketTickProducer) flushLocked(ctx context.Context) error {
	if len(p.buffer) == 0 {
		return nil
	}

	messages := make([]kafka.Message, len(p.buffer))
	for i, tick := range p.buffer {
		data, err := json.Marshal(tick)
		if err != nil {
			p.logger.Error("Failed to marshal market tick", zap.Error(err), zap.String("symbol", tick.Symbol))
			continue
		}
		messages[i] = kafka.Message{
			Key:   []byte(tick.Symbol),
			Value: data,
			Time:  time.UnixMilli(tick.Timestamp),
		}
	}

	if err := p.writer.WriteMessages(ctx, messages...); err != nil {
		p.logger.Error("Failed to write messages to Kafka", zap.Error(err), zap.Int("count", len(messages)))
		return err
	}

	p.buffer = p.buffer[:0]
	p.logger.Debug("Flushed market ticks to Kafka", zap.Int("count", len(messages)))
	return nil
}

func (p *MarketTickProducer) Flush(ctx context.Context) error {
	p.mu.Lock()
	defer p.mu.Unlock()
	return p.flushLocked(ctx)
}

func (p *MarketTickProducer) Close() error {
	p.mu.Lock()
	defer p.mu.Unlock()

	if p.closed {
		return nil
	}
	p.closed = true

	if p.flushTimer != nil {
		p.flushTimer.Stop()
	}

	// Flush any remaining messages
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	if err := p.flushLocked(ctx); err != nil {
		p.logger.Error("Failed to flush on close", zap.Error(err))
	}

	return p.writer.Close()
}

func (p *MarketTickProducer) Stats() kafka.WriterStats {
	return p.writer.Stats()
}