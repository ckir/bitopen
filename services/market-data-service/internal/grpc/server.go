package grpc

import (
	"context"
	"fmt"
	"net"
	"os"
	"time"

	"github.com/jackc/pgx/v5"
	"go.uber.org/zap"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/health/grpc_health_v1"
	"google.golang.org/grpc/reflection"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/types/known/timestamppb"

	"github.com/crypto-risk/market-data-service/internal/models"
	pb "github.com/crypto-risk/proto/crypto_risk/v1"
)

// Storage defines the storage operations needed by the gRPC server.
type Storage interface {
	QueryOHLCV(ctx context.Context, symbol string, exchange models.Exchange, bucketStart, bucketEnd time.Time, bucketInterval time.Duration) ([]models.OHLCV, error)
	QueryTicks(ctx context.Context, symbol string, exchange models.Exchange, start, end time.Time, limit int) ([]models.MarketTick, error)
	Query(ctx context.Context, query string, args ...interface{}) (pgx.Rows, error)
	Ping(ctx context.Context) error
}

// MarketDataServer provides gRPC API for market data queries.
type MarketDataServer struct {
	pb.UnimplementedMarketDataServiceServer
	storage Storage
	logger  *zap.Logger
}

func NewMarketDataServer(storage Storage, logger *zap.Logger) *MarketDataServer {
	return &MarketDataServer{
		storage: storage,
		logger:  logger,
	}
}

func parseInterval(interval string) time.Duration {
	switch interval {
	case "1m", "":
		return time.Minute
	case "5m":
		return 5 * time.Minute
	case "15m":
		return 15 * time.Minute
	case "1h":
		return time.Hour
	case "4h":
		return 4 * time.Hour
	case "1d":
		return 24 * time.Hour
	default:
		if d, err := time.ParseDuration(interval); err == nil && d > 0 {
			return d
		}
		return time.Minute
	}
}

func (s *MarketDataServer) GetOHLCV(ctx context.Context, req *pb.GetOHLCVRequest) (*pb.GetOHLCVResponse, error) {
	end := time.Now()
	if req.EndTime != nil {
		end = req.EndTime.AsTime()
	}
	start := end.Add(-24 * time.Hour)
	if req.StartTime != nil {
		start = req.StartTime.AsTime()
	}
	interval := parseInterval(req.Interval)

	ohlcv, err := s.storage.QueryOHLCV(ctx, req.Symbol, models.Exchange(req.Exchange), start, end, interval)
	if err != nil {
		return nil, status.Errorf(codes.Internal, "failed to query OHLCV: %v", err)
	}

	bars := make([]*pb.OHLCVBar, 0, len(ohlcv))
	for _, o := range ohlcv {
		bars = append(bars, &pb.OHLCVBar{
			Symbol:    o.Symbol,
			Exchange:  string(o.Exchange),
			Timestamp: timestamppb.New(time.UnixMilli(o.Bucket)),
			Open:      o.Open,
			High:      o.High,
			Low:       o.Low,
			Close:     o.Close,
			Volume:    o.Volume,
		})
	}

	return &pb.GetOHLCVResponse{Bars: bars}, nil
}

func (s *MarketDataServer) GetTicks(ctx context.Context, req *pb.GetTicksRequest) (*pb.GetTicksResponse, error) {
	end := time.Now()
	if req.EndTime != nil {
		end = req.EndTime.AsTime()
	}
	start := end.Add(-24 * time.Hour)
	if req.StartTime != nil {
		start = req.StartTime.AsTime()
	}
	limit := int(req.Limit)
	if limit <= 0 {
		limit = 1000
	}

	ticks, err := s.storage.QueryTicks(ctx, req.Symbol, models.Exchange(req.Exchange), start, end, limit)
	if err != nil {
		return nil, status.Errorf(codes.Internal, "failed to query ticks: %v", err)
	}

	pbTicks := make([]*pb.MarketTick, 0, len(ticks))
	for _, tick := range ticks {
		pbTicks = append(pbTicks, toProtoTick(tick))
	}

	return &pb.GetTicksResponse{Ticks: pbTicks}, nil
}

func (s *MarketDataServer) GetLatestTick(ctx context.Context, req *pb.GetLatestTickRequest) (*pb.GetLatestTickResponse, error) {
	end := time.Now()
	start := end.Add(-24 * time.Hour)

	ticks, err := s.storage.QueryTicks(ctx, req.Symbol, models.Exchange(req.Exchange), start, end, 1)
	if err != nil {
		return nil, status.Errorf(codes.Internal, "failed to query latest tick: %v", err)
	}

	if len(ticks) == 0 {
		return nil, status.Errorf(codes.NotFound, "no tick found for %s on %s", req.Symbol, req.Exchange)
	}

	return &pb.GetLatestTickResponse{Tick: toProtoTick(ticks[0])}, nil
}

func (s *MarketDataServer) ListSymbols(ctx context.Context, req *pb.ListSymbolsRequest) (*pb.ListSymbolsResponse, error) {
	cutoff := time.Now().Add(-24 * time.Hour)
	var rows pgx.Rows
	var err error

	if req.Exchange != "" {
		rows, err = s.storage.Query(ctx,
			`SELECT DISTINCT symbol FROM market_ticks WHERE timestamp > $1 AND exchange = $2 ORDER BY symbol`,
			cutoff, req.Exchange,
		)
	} else {
		rows, err = s.storage.Query(ctx,
			`SELECT DISTINCT symbol FROM market_ticks WHERE timestamp > $1 ORDER BY symbol`,
			cutoff,
		)
	}
	if err != nil {
		return nil, status.Errorf(codes.Internal, "failed to query symbols: %v", err)
	}
	defer rows.Close()

	var symbols []string
	for rows.Next() {
		var symbol string
		if err := rows.Scan(&symbol); err != nil {
			continue
		}
		symbols = append(symbols, symbol)
	}

	return &pb.ListSymbolsResponse{Symbols: symbols}, nil
}

func toProtoTick(tick models.MarketTick) *pb.MarketTick {
	return &pb.MarketTick{
		Symbol:    tick.Symbol,
		Exchange:  string(tick.Exchange),
		Timestamp: timestamppb.New(time.UnixMilli(tick.Timestamp)),
		Bid:       tick.Bid,
		Ask:       tick.Ask,
		Last:      tick.Last,
		Volume:    tick.Volume,
	}
}

type healthServer struct {
	grpc_health_v1.UnimplementedHealthServer
	storage Storage
}

func (h *healthServer) Check(ctx context.Context, req *grpc_health_v1.HealthCheckRequest) (*grpc_health_v1.HealthCheckResponse, error) {
	if err := h.storage.Ping(ctx); err != nil {
		return &grpc_health_v1.HealthCheckResponse{
			Status: grpc_health_v1.HealthCheckResponse_NOT_SERVING,
		}, nil
	}
	return &grpc_health_v1.HealthCheckResponse{
		Status: grpc_health_v1.HealthCheckResponse_SERVING,
	}, nil
}

// NewGRPCServer creates and configures the gRPC server with MarketDataService and health check.
func NewGRPCServer(store Storage, logger *zap.Logger) *grpc.Server {
	server := grpc.NewServer(
		grpc.MaxRecvMsgSize(1024*1024*10), // 10MB
		grpc.MaxSendMsgSize(1024*1024*10),
	)

	svc := NewMarketDataServer(store, logger)
	pb.RegisterMarketDataServiceServer(server, svc)

	grpc_health_v1.RegisterHealthServer(server, &healthServer{storage: store})

	if os.Getenv("GRPC_REFLECTION") == "true" {
		reflection.Register(server)
	}

	return server
}

func StartGRPCServer(port int, store Storage, logger *zap.Logger) (*grpc.Server, net.Listener, error) {
	lis, err := net.Listen("tcp", fmt.Sprintf(":%d", port))
	if err != nil {
		return nil, nil, fmt.Errorf("failed to listen: %w", err)
	}

	server := NewGRPCServer(store, logger)

	go func() {
		logger.Info("Starting gRPC server", zap.Int("port", port))
		if err := server.Serve(lis); err != nil {
			logger.Error("gRPC server failed", zap.Error(err))
		}
	}()

	return server, lis, nil
}
