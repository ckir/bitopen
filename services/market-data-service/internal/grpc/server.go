package grpc

import (
	"context"
	"fmt"
	"net"
	"time"

	"go.uber.org/zap"
	"google.golang.org/grpc"
	"google.golang.org/grpc/health"
	"google.golang.org/grpc/health/grpc_health_v1"
	"google.golang.org/grpc/reflection"

	"github.com/crypto-risk/market-data-service/internal/models"
	"github.com/crypto-risk/market-data-service/internal/storage"
)

// MarketDataServer provides gRPC API for market data queries
type MarketDataServer struct {
	storage *storage.TimescaleDBStorage
	logger  *zap.Logger
}

// OHLCV represents Open-High-Low-Close-Volume data
type OHLCV struct {
	Bucket    int64
	Symbol    string
	Exchange  string
	Open      float64
	High      float64
	Low       float64
	Close     float64
	Volume    float64
}

// MarketTick represents a single market tick
type MarketTick struct {
	Timestamp int64
	Symbol    string
	Exchange  string
	Last      float64
	Volume    float64
	Bid       float64
	Ask       float64
	BidSize   float64
	AskSize   float64
}

// SymbolInfo represents a trading symbol
type SymbolInfo struct {
	Symbol   string
	Exchange string
}

func NewMarketDataServer(storage *storage.TimescaleDBStorage, logger *zap.Logger) *MarketDataServer {
	return &MarketDataServer{
		storage: storage,
		logger:  logger,
	}
}

func (s *MarketDataServer) GetOHLCV(ctx context.Context, symbol, exchange string, start, end time.Time, interval time.Duration) ([]OHLCV, error) {
	ohlcv, err := s.storage.QueryOHLCV(ctx, symbol, models.Exchange(exchange), start, end, interval)
	if err != nil {
		return nil, fmt.Errorf("failed to query OHLCV: %w", err)
	}

	var result []OHLCV
	for _, o := range ohlcv {
		result = append(result, OHLCV{
			Bucket:   o.Bucket,
			Symbol:   o.Symbol,
			Exchange: string(o.Exchange),
			Open:     o.Open,
			High:     o.High,
			Low:      o.Low,
			Close:    o.Close,
			Volume:   o.Volume,
		})
	}

	return result, nil
}

func (s *MarketDataServer) GetTicks(ctx context.Context, symbol, exchange string, start, end time.Time, limit int) ([]MarketTick, error) {
	ticks, err := s.storage.QueryTicks(ctx, symbol, models.Exchange(exchange), start, end, limit)
	if err != nil {
		return nil, fmt.Errorf("failed to query ticks: %w", err)
	}

	var result []MarketTick
	for _, tick := range ticks {
		result = append(result, MarketTick{
			Timestamp: tick.Timestamp,
			Symbol:    tick.Symbol,
			Exchange:  string(tick.Exchange),
			Last:      tick.Last,
			Volume:    tick.Volume,
			Bid:       float64Val(tick.Bid),
			Ask:       float64Val(tick.Ask),
			BidSize:   tick.BidSize,
			AskSize:   tick.AskSize,
		})
	}

	return result, nil
}

func (s *MarketDataServer) GetLatestTick(ctx context.Context, symbol, exchange string) (*MarketTick, error) {
	end := time.Now()
	start := end.Add(-24 * time.Hour)

	ticks, err := s.storage.QueryTicks(ctx, symbol, models.Exchange(exchange), start, end, 1)
	if err != nil {
		return nil, fmt.Errorf("failed to query latest tick: %w", err)
	}

	if len(ticks) == 0 {
		return nil, nil
	}

	tick := ticks[0]
	return &MarketTick{
		Timestamp: tick.Timestamp,
		Symbol:    tick.Symbol,
		Exchange:  string(tick.Exchange),
		Last:      tick.Last,
		Volume:    tick.Volume,
		Bid:       float64Val(tick.Bid),
		Ask:       float64Val(tick.Ask),
		BidSize:   tick.BidSize,
		AskSize:   tick.AskSize,
	}, nil
}

func float64Val(p *float64) float64 {
	if p == nil {
		return 0
	}
	return *p
}

func (s *MarketDataServer) GetSymbols(ctx context.Context, lookback time.Duration) ([]SymbolInfo, error) {
	query := `
		SELECT DISTINCT symbol, exchange
		FROM market_ticks
		WHERE timestamp > $1
		ORDER BY symbol, exchange
	`

	rows, err := s.storage.Query(ctx, query, time.Now().Add(-lookback).UnixMilli())
	if err != nil {
		return nil, fmt.Errorf("failed to query symbols: %w", err)
	}
	defer rows.Close()

	var symbols []SymbolInfo
	for rows.Next() {
		var symbol, exchange string
		if err := rows.Scan(&symbol, &exchange); err != nil {
			continue
		}
		symbols = append(symbols, SymbolInfo{
			Symbol:   symbol,
			Exchange: exchange,
		})
	}

	return symbols, nil
}

func StartGRPCServer(port int, storage *storage.TimescaleDBStorage, logger *zap.Logger) (*grpc.Server, net.Listener, error) {
	lis, err := net.Listen("tcp", fmt.Sprintf(":%d", port))
	if err != nil {
		return nil, nil, fmt.Errorf("failed to listen: %w", err)
	}

	server := grpc.NewServer(
		grpc.MaxRecvMsgSize(1024*1024*10), // 10MB
		grpc.MaxSendMsgSize(1024*1024*10),
	)

	// Register our service (using a simple interface for now)
	// In production, this would use generated protobuf code
	_ = NewMarketDataServer(storage, logger)

	// Health check
	healthServer := health.NewServer()
	healthServer.SetServingStatus("marketdata.MarketDataService", grpc_health_v1.HealthCheckResponse_SERVING)
	grpc_health_v1.RegisterHealthServer(server, healthServer)

	// Enable reflection for debugging
	reflection.Register(server)

	go func() {
		logger.Info("Starting gRPC server", zap.Int("port", port))
		if err := server.Serve(lis); err != nil {
			logger.Error("gRPC server failed", zap.Error(err))
		}
	}()

	return server, lis, nil
}