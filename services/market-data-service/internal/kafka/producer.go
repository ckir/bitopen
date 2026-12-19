package kafka

import (
	"context"
	"fmt"
	"time"

	"github.com/segmentio/kafka-go"
	"go.uber.org/zap"
	"google.golang.org/protobuf/proto"
	"google.golang.org/protobuf/types/known/timestamppb"

	"github.com/crypto-risk/market-data-service/internal/models"
	pb "github.com/crypto-risk/proto/crypto_risk/v1"
)

type MarketTickProducer struct {
	writer *kafka.Writer
	logger *zap.Logger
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
		writer: writer,
		logger: zap.NewNop(),
	}
}

func (p *MarketTickProducer) SetLogger(logger *zap.Logger) {
	p.logger = logger
}

func (p *MarketTickProducer) Write(ctx context.Context, tick models.MarketTick) error {
	pbTick := &pb.MarketTick{
		Symbol:    tick.Symbol,
		Exchange:  string(tick.Exchange),
		Timestamp: timestamppb.New(time.UnixMilli(tick.Timestamp)),
		Bid:       tick.Bid,
		Ask:       tick.Ask,
		Last:      tick.Last,
		Volume:    tick.Volume,
	}

	data, err := proto.Marshal(pbTick)
	if err != nil {
		p.logger.Error("Failed to marshal market tick proto", zap.Error(err), zap.String("symbol", tick.Symbol))
		return fmt.Errorf("failed to marshal market tick proto: %w", err)
	}

	msg := kafka.Message{
		Key:   []byte(tick.Symbol),
		Value: data,
		Time:  time.UnixMilli(tick.Timestamp),
	}

	if err := p.writer.WriteMessages(ctx, msg); err != nil {
		p.logger.Error("Failed to write message to Kafka", zap.Error(err), zap.String("symbol", tick.Symbol))
		return err
	}

	return nil
}

func (p *MarketTickProducer) Flush(ctx context.Context) error {
	return nil
}

func (p *MarketTickProducer) Close() error {
	return p.writer.Close()
}

func (p *MarketTickProducer) Stats() kafka.WriterStats {
	return p.writer.Stats()
}
