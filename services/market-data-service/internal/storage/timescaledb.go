package storage

import (
	"context"
	"fmt"
	"sync"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"go.uber.org/zap"

	"github.com/crypto-risk/market-data-service/internal/models"
)

type dbPool interface {
	CopyFrom(ctx context.Context, tableName pgx.Identifier, columnNames []string, rowSrc pgx.CopyFromSource) (int64, error)
	Query(ctx context.Context, sql string, args ...any) (pgx.Rows, error)
	Ping(ctx context.Context) error
	Close()
}

type TimescaleDBStorage struct {
	pool         dbPool
	logger       *zap.Logger
	batchSize    int
	maxBuffer    int
	batchTimeout time.Duration
	mu           sync.Mutex
	buffer       []models.MarketTick
	flushTimer   *time.Timer
	closed       bool
	onFlush      func([]models.MarketTick)
}

func NewTimescaleDBStorage(url string, poolSize, batchSize int, batchTimeout time.Duration) (*TimescaleDBStorage, error) {
	config, err := pgxpool.ParseConfig(url)
	if err != nil {
		return nil, fmt.Errorf("failed to parse TimescaleDB URL: %w", err)
	}

	config.MaxConns = int32(poolSize)
	config.MinConns = int32(poolSize / 2)
	config.MaxConnLifetime = time.Hour
	config.MaxConnIdleTime = 30 * time.Minute

	pool, err := pgxpool.NewWithConfig(context.Background(), config)
	if err != nil {
		return nil, fmt.Errorf("failed to create TimescaleDB pool: %w", err)
	}

	// Test connection
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := pool.Ping(ctx); err != nil {
		return nil, fmt.Errorf("failed to ping TimescaleDB: %w", err)
	}

	return &TimescaleDBStorage{
		pool:         pool,
		logger:       zap.NewNop(),
		batchSize:    batchSize,
		maxBuffer:    10 * batchSize,
		batchTimeout: batchTimeout,
		buffer:       make([]models.MarketTick, 0, batchSize),
	}, nil
}

func (s *TimescaleDBStorage) SetLogger(logger *zap.Logger) {
	s.logger = logger
}

func (s *TimescaleDBStorage) SetOnFlush(fn func([]models.MarketTick)) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.onFlush = fn
}

func (s *TimescaleDBStorage) Write(ctx context.Context, tick models.MarketTick) error {
	s.mu.Lock()
	defer s.mu.Unlock()

	if s.closed {
		return fmt.Errorf("storage closed")
	}

	if s.maxBuffer > 0 && len(s.buffer) >= s.maxBuffer {
		drop := len(s.buffer) - s.maxBuffer + 1
		s.buffer = append(s.buffer[:0], s.buffer[drop:]...)
		s.logger.Warn("Dropping oldest ticks due to buffer cap", zap.Int("dropped", drop), zap.Int("maxBuffer", s.maxBuffer))
	}

	s.buffer = append(s.buffer, tick)

	if len(s.buffer) >= s.batchSize {
		return s.flushLocked(ctx)
	}

	if s.flushTimer == nil {
		s.flushTimer = time.AfterFunc(s.batchTimeout, func() {
			s.mu.Lock()
			defer s.mu.Unlock()
			s.flushTimer = nil
			if s.closed || len(s.buffer) == 0 {
				return
			}
			ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
			defer cancel()
			if err := s.flushLocked(ctx); err != nil {
				s.logger.Error("Failed to flush market ticks on timer", zap.Error(err))
			}
		})
	}

	return nil
}

func (s *TimescaleDBStorage) flushLocked(ctx context.Context) error {
	if s.flushTimer != nil {
		s.flushTimer.Stop()
		s.flushTimer = nil
	}

	if len(s.buffer) == 0 {
		return nil
	}

	rows := s.buffer
	_, err := s.pool.CopyFrom(
		ctx,
		pgx.Identifier{"market_ticks"},
		[]string{"symbol", "timestamp", "bid", "ask", "last", "volume", "open_interest", "exchange"},
		pgx.CopyFromSlice(len(rows), func(i int) ([]any, error) {
			t := rows[i]
			return []any{
				t.Symbol,
				time.UnixMilli(t.Timestamp).UTC(),
				t.Bid,
				t.Ask,
				t.Last,
				t.Volume,
				float64(0),
				string(t.Exchange),
			}, nil
		}),
	)
	if err != nil {
		return fmt.Errorf("failed to CopyFrom market_ticks: %w", err)
	}

	s.logger.Debug("Flushed market ticks to TimescaleDB", zap.Int("count", len(rows)))
	if s.onFlush != nil {
		s.onFlush(rows)
	}
	s.buffer = s.buffer[:0]
	return nil
}

func (s *TimescaleDBStorage) Flush(ctx context.Context) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.flushLocked(ctx)
}

func (s *TimescaleDBStorage) QueryOHLCV(ctx context.Context, symbol string, exchange models.Exchange, bucketStart, bucketEnd time.Time, bucketInterval time.Duration) ([]models.OHLCV, error) {
	intervalStr := fmt.Sprintf("%d seconds", int(bucketInterval.Seconds()))

	query := `
		SELECT time_bucket($1, timestamp) AS bucket,
		       symbol, exchange,
		       first(last, timestamp) AS open,
		       max(last) AS high,
		       min(last) AS low,
		       last(last, timestamp) AS close,
		       sum(volume) AS volume
		FROM market_ticks
		WHERE symbol = $2
		  AND exchange = $3
		  AND timestamp >= $4
		  AND timestamp < $5
		GROUP BY bucket, symbol, exchange
		ORDER BY bucket
	`

	rows, err := s.pool.Query(ctx, query,
		intervalStr,
		symbol,
		string(exchange),
		bucketStart,
		bucketEnd,
	)
	if err != nil {
		return nil, fmt.Errorf("failed to query OHLCV: %w", err)
	}
	defer rows.Close()

	var results []models.OHLCV
	for rows.Next() {
		var o models.OHLCV
		var bucketTime time.Time
		if err := rows.Scan(&bucketTime, &o.Symbol, &o.Exchange, &o.Open, &o.High, &o.Low, &o.Close, &o.Volume); err != nil {
			return nil, fmt.Errorf("failed to scan OHLCV row: %w", err)
		}
		o.Bucket = bucketTime.UnixMilli()
		results = append(results, o)
	}

	return results, rows.Err()
}

func (s *TimescaleDBStorage) QueryTicks(ctx context.Context, symbol string, exchange models.Exchange, start, end time.Time, limit int) ([]models.MarketTick, error) {
	query := `
		SELECT timestamp, symbol, exchange, last, volume, bid, ask, bid_size, ask_size
		FROM market_ticks
		WHERE symbol = $1
		  AND exchange = $2
		  AND timestamp >= $3
		  AND timestamp < $4
		ORDER BY timestamp DESC
		LIMIT $5
	`

	rows, err := s.pool.Query(ctx, query,
		symbol,
		string(exchange),
		start,
		end,
		limit,
	)
	if err != nil {
		return nil, fmt.Errorf("failed to query ticks: %w", err)
	}
	defer rows.Close()

	var results []models.MarketTick
	for rows.Next() {
		var tick models.MarketTick
		var ts time.Time
		var exch string
		if err := rows.Scan(&ts, &tick.Symbol, &exch, &tick.Last, &tick.Volume, &tick.Bid, &tick.Ask, &tick.BidSize, &tick.AskSize); err != nil {
			return nil, fmt.Errorf("failed to scan tick row: %w", err)
		}
		tick.Timestamp = ts.UnixMilli()
		tick.Exchange = models.Exchange(exch)
		results = append(results, tick)
	}

	return results, rows.Err()
}

func (s *TimescaleDBStorage) Close() error {
	s.mu.Lock()
	defer s.mu.Unlock()

	if s.closed {
		return nil
	}
	s.closed = true

	if s.flushTimer != nil {
		s.flushTimer.Stop()
	}

	// Flush any remaining
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	if err := s.flushLocked(ctx); err != nil {
		s.logger.Error("Failed to flush on close", zap.Error(err))
	}

	s.pool.Close()
	return nil
}

func (s *TimescaleDBStorage) Ping(ctx context.Context) error {
	return s.pool.Ping(ctx)
}

// Query executes a raw query and returns rows for scanning
func (s *TimescaleDBStorage) Query(ctx context.Context, query string, args ...interface{}) (pgx.Rows, error) {
	return s.pool.Query(ctx, query, args...)
}