package storage

import (
	"context"
	"errors"
	"sync"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
	"go.uber.org/zap"

	"github.com/crypto-risk/market-data-service/internal/models"
)

type mockDBPool struct {
	mu          sync.Mutex
	copyCalls   int
	copiedRows  [][]any
	copyErr     error
	pingErr     error
	tableName   pgx.Identifier
	columnNames []string
}

func (m *mockDBPool) CopyFrom(ctx context.Context, tableName pgx.Identifier, columnNames []string, rowSrc pgx.CopyFromSource) (int64, error) {
	m.mu.Lock()
	defer m.mu.Unlock()

	m.copyCalls++
	m.tableName = tableName
	m.columnNames = columnNames

	if m.copyErr != nil {
		return 0, m.copyErr
	}

	var count int64
	for rowSrc.Next() {
		vals, err := rowSrc.Values()
		if err != nil {
			return count, err
		}
		m.copiedRows = append(m.copiedRows, vals)
		count++
	}
	return count, rowSrc.Err()
}

func (m *mockDBPool) Query(ctx context.Context, sql string, args ...any) (pgx.Rows, error) {
	return nil, nil
}

func (m *mockDBPool) Ping(ctx context.Context) error {
	return m.pingErr
}

func (m *mockDBPool) Close() {}

func newTestStorage(pool *mockDBPool, batchSize int, batchTimeout time.Duration) *TimescaleDBStorage {
	return &TimescaleDBStorage{
		pool:         pool,
		logger:       zap.NewNop(),
		batchSize:    batchSize,
		maxBuffer:    10 * batchSize,
		batchTimeout: batchTimeout,
		buffer:       make([]models.MarketTick, 0, batchSize),
	}
}

func TestTimescaleDBStorage_CopyFromBatch(t *testing.T) {
	pool := &mockDBPool{}
	store := newTestStorage(pool, 2, time.Second)
	defer store.Close()

	var flushedCount int
	store.SetOnFlush(func(ticks []models.MarketTick) {
		flushedCount += len(ticks)
	})

	bid := 50000.0
	ask := 50001.0
	err := store.Write(context.Background(), models.MarketTick{
		Symbol:    "BTCUSDT",
		Exchange:  models.ExchangeBinance,
		Timestamp: 1700000000000,
		Bid:       &bid,
		Ask:       &ask,
		Last:      50000.5,
		Volume:    1.25,
	})
	require.NoError(t, err)
	assert.Equal(t, 0, pool.copyCalls)

	err = store.Write(context.Background(), models.MarketTick{
		Symbol:    "ETHUSDT",
		Exchange:  models.ExchangeBinance,
		Timestamp: 1700000001000,
		Last:      3000.0,
		Volume:    2.5,
	})
	require.NoError(t, err)

	assert.Equal(t, 1, pool.copyCalls)
	assert.Equal(t, pgx.Identifier{"market_ticks"}, pool.tableName)
	assert.Equal(t, []string{"symbol", "timestamp", "bid", "ask", "last", "volume", "open_interest", "exchange"}, pool.columnNames)
	require.Len(t, pool.copiedRows, 2)
	assert.Equal(t, "BTCUSDT", pool.copiedRows[0][0])
	_, isTime := pool.copiedRows[0][1].(time.Time)
	assert.True(t, isTime, "timestamp should be time.Time")
	assert.Equal(t, 2, flushedCount)
}

func TestTimescaleDBStorage_RepeatedTimerFlush(t *testing.T) {
	pool := &mockDBPool{}
	store := newTestStorage(pool, 10, 20*time.Millisecond)
	defer store.Close()

	// First partial batch
	require.NoError(t, store.Write(context.Background(), models.MarketTick{
		Symbol:   "BTCUSDT",
		Exchange: models.ExchangeBinance,
		Last:     50000,
	}))

	require.Eventually(t, func() bool {
		pool.mu.Lock()
		defer pool.mu.Unlock()
		return pool.copyCalls == 1
	}, 500*time.Millisecond, 10*time.Millisecond)

	// Second partial batch should also flush via timer
	require.NoError(t, store.Write(context.Background(), models.MarketTick{
		Symbol:   "ETHUSDT",
		Exchange: models.ExchangeBinance,
		Last:     3000,
	}))

	require.Eventually(t, func() bool {
		pool.mu.Lock()
		defer pool.mu.Unlock()
		return pool.copyCalls == 2
	}, 500*time.Millisecond, 10*time.Millisecond)
}

func TestTimescaleDBStorage_MaxBufferCapOnOutage(t *testing.T) {
	pool := &mockDBPool{copyErr: errors.New("db down")}
	store := newTestStorage(pool, 2, time.Hour) // maxBuffer = 20
	defer store.Close()

	for i := 0; i < 25; i++ {
		err := store.Write(context.Background(), models.MarketTick{
			Symbol:   "BTCUSDT",
			Exchange: models.ExchangeBinance,
			Last:     float64(i),
		})
		// Write may return error when attempting flush at batchSize, which is expected
		_ = err
	}

	store.mu.Lock()
	bufLen := len(store.buffer)
	oldestLast := store.buffer[0].Last
	newestLast := store.buffer[bufLen-1].Last
	store.mu.Unlock()

	assert.Equal(t, 20, bufLen)
	assert.Equal(t, float64(5), oldestLast)
	assert.Equal(t, float64(24), newestLast)
}
