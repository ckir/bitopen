package grpc

import (
	"context"
	"errors"
	"io"
	"net"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
	"go.uber.org/zap"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/health/grpc_health_v1"
	"google.golang.org/grpc/reflection/grpc_reflection_v1"
	"google.golang.org/grpc/status"
	"google.golang.org/grpc/test/bufconn"
	"google.golang.org/protobuf/types/known/timestamppb"

	"github.com/crypto-risk/market-data-service/internal/models"
	pb "github.com/crypto-risk/proto/crypto_risk/v1"
)

type mockStorage struct {
	ohlcv   []models.OHLCV
	ticks   []models.MarketTick
	pingErr error
}

func (m *mockStorage) QueryOHLCV(ctx context.Context, symbol string, exchange models.Exchange, bucketStart, bucketEnd time.Time, bucketInterval time.Duration) ([]models.OHLCV, error) {
	return m.ohlcv, nil
}

func (m *mockStorage) QueryTicks(ctx context.Context, symbol string, exchange models.Exchange, start, end time.Time, limit int) ([]models.MarketTick, error) {
	return m.ticks, nil
}

func (m *mockStorage) Query(ctx context.Context, query string, args ...interface{}) (pgx.Rows, error) {
	return nil, nil
}

func (m *mockStorage) Ping(ctx context.Context) error {
	return m.pingErr
}

func dialBufconn(t *testing.T, srv *grpc.Server) *grpc.ClientConn {
	t.Helper()
	lis := bufconn.Listen(1024 * 1024)
	go func() {
		_ = srv.Serve(lis)
	}()
	t.Cleanup(func() {
		srv.Stop()
		_ = lis.Close()
	})

	conn, err := grpc.NewClient("passthrough:///bufnet",
		grpc.WithContextDialer(func(ctx context.Context, _ string) (net.Conn, error) {
			return lis.DialContext(ctx)
		}),
		grpc.WithTransportCredentials(insecure.NewCredentials()),
	)
	require.NoError(t, err)
	t.Cleanup(func() { _ = conn.Close() })
	return conn
}

func TestGRPCServer_GetOHLCV(t *testing.T) {
	ts := time.Date(2026, 1, 1, 12, 0, 0, 0, time.UTC)
	store := &mockStorage{
		ohlcv: []models.OHLCV{
			{
				Bucket:   ts.UnixMilli(),
				Symbol:   "BTCUSDT",
				Exchange: models.ExchangeBinance,
				Open:     50000,
				High:     50500,
				Low:      49900,
				Close:    50200,
				Volume:   12.5,
			},
		},
	}

	srv := NewGRPCServer(store, zap.NewNop())
	conn := dialBufconn(t, srv)
	client := pb.NewMarketDataServiceClient(conn)

	resp, err := client.GetOHLCV(context.Background(), &pb.GetOHLCVRequest{
		Symbol:    "BTCUSDT",
		Exchange:  "binance",
		Interval:  "1m",
		StartTime: timestamppb.New(ts.Add(-time.Hour)),
		EndTime:   timestamppb.New(ts.Add(time.Hour)),
	})
	require.NoError(t, err)
	require.Len(t, resp.Bars, 1)
	assert.Equal(t, "BTCUSDT", resp.Bars[0].Symbol)
	assert.Equal(t, 50000.0, resp.Bars[0].Open)
	assert.Equal(t, 50200.0, resp.Bars[0].Close)
}

func TestGRPCServer_HealthCheckGatedOnPing(t *testing.T) {
	store := &mockStorage{}
	srv := NewGRPCServer(store, zap.NewNop())
	conn := dialBufconn(t, srv)
	healthClient := grpc_health_v1.NewHealthClient(conn)

	// Healthy when Ping succeeds
	resp, err := healthClient.Check(context.Background(), &grpc_health_v1.HealthCheckRequest{})
	require.NoError(t, err)
	assert.Equal(t, grpc_health_v1.HealthCheckResponse_SERVING, resp.Status)

	// NOT_SERVING when Ping fails
	store.pingErr = errors.New("connection refused")
	resp, err = healthClient.Check(context.Background(), &grpc_health_v1.HealthCheckRequest{})
	require.NoError(t, err)
	assert.Equal(t, grpc_health_v1.HealthCheckResponse_NOT_SERVING, resp.Status)
}

func TestGRPCServer_ReflectionDisabledByDefault(t *testing.T) {
	t.Setenv("GRPC_REFLECTION", "")
	store := &mockStorage{}
	srv := NewGRPCServer(store, zap.NewNop())
	conn := dialBufconn(t, srv)

	refClient := grpc_reflection_v1.NewServerReflectionClient(conn)
	stream, err := refClient.ServerReflectionInfo(context.Background())
	require.NoError(t, err)

	err = stream.Send(&grpc_reflection_v1.ServerReflectionRequest{
		MessageRequest: &grpc_reflection_v1.ServerReflectionRequest_ListServices{
			ListServices: "",
		},
	})
	// Send may return io.EOF when the server has already terminated the stream;
	// the real status is then surfaced by Recv.
	if err == nil || errors.Is(err, io.EOF) {
		_, err = stream.Recv()
	}
	require.Error(t, err)
	st, ok := status.FromError(err)
	require.True(t, ok)
	assert.Equal(t, codes.Unimplemented, st.Code())
}
