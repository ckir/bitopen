package exchanges

import (
	"context"
	"sync"
	"time"

	"github.com/gorilla/websocket"
	"go.uber.org/zap"

	"github.com/crypto-risk/market-data-service/internal/models"
)

const (
	defaultInitialBackoff = 1 * time.Second
	defaultMaxBackoff     = 60 * time.Second
	defaultReadTimeout    = 30 * time.Second
)

// WSClient manages a single WebSocket connection with automatic reconnect,
// exponential backoff, read deadlines, and a single-owner ticks channel.
type WSClient struct {
	url       string
	logger    *zap.Logger
	onConnect func(conn *websocket.Conn) error
	onMessage func(data []byte) []models.MarketTick

	ticks          chan models.MarketTick
	closeTicksOnce sync.Once

	done      chan struct{}
	closeOnce sync.Once

	mu   sync.Mutex
	conn *websocket.Conn

	initialBackoff time.Duration
	maxBackoff     time.Duration
	readTimeout    time.Duration
}

// NewWSClient creates a new WSClient for the given WebSocket URL.
func NewWSClient(
	url string,
	onConnect func(conn *websocket.Conn) error,
	onMessage func(data []byte) []models.MarketTick,
) *WSClient {
	return &WSClient{
		url:            url,
		logger:         zap.NewNop(),
		onConnect:      onConnect,
		onMessage:      onMessage,
		ticks:          make(chan models.MarketTick, 1000),
		done:           make(chan struct{}),
		initialBackoff: defaultInitialBackoff,
		maxBackoff:     defaultMaxBackoff,
		readTimeout:    defaultReadTimeout,
	}
}

// SetLogger sets the logger for the WSClient.
func (c *WSClient) SetLogger(logger *zap.Logger) {
	c.logger = logger
}

// Ticks returns the read-only channel of parsed MarketTicks.
// The channel is closed once when Run returns.
func (c *WSClient) Ticks() <-chan models.MarketTick {
	return c.ticks
}

// Run connects to the WebSocket server and reads messages until ctx is cancelled
// or Close is called. It owns reconnection with exponential backoff (capped at 60s).
func (c *WSClient) Run(ctx context.Context) error {
	defer c.closeTicks()

	backoff := c.initialBackoff
	dialer := websocket.Dialer{
		HandshakeTimeout: 10 * time.Second,
	}

	for {
		if ctx.Err() != nil || c.isClosed() {
			return ctx.Err()
		}

		conn, _, err := dialer.DialContext(ctx, c.url, nil)
		if err != nil {
			c.logger.Error("WebSocket dial failed", zap.String("url", c.url), zap.Error(err), zap.Duration("backoff", backoff))
			if !c.sleepBackoff(ctx, backoff) {
				return ctx.Err()
			}
			backoff = min(backoff*2, c.maxBackoff)
			continue
		}

		conn.SetReadDeadline(time.Now().Add(c.readTimeout))
		conn.SetPongHandler(func(string) error {
			conn.SetReadDeadline(time.Now().Add(c.readTimeout))
			return nil
		})

		if c.onConnect != nil {
			if err := c.onConnect(conn); err != nil {
				conn.Close()
				c.logger.Error("WebSocket onConnect failed", zap.String("url", c.url), zap.Error(err), zap.Duration("backoff", backoff))
				if !c.sleepBackoff(ctx, backoff) {
					return ctx.Err()
				}
				backoff = min(backoff*2, c.maxBackoff)
				continue
			}
		}

		c.mu.Lock()
		if c.isClosed() {
			c.mu.Unlock()
			conn.Close()
			return nil
		}
		c.conn = conn
		c.mu.Unlock()

		// Reset backoff after a successful connection.
		backoff = c.initialBackoff
		c.logger.Info("WebSocket connected", zap.String("url", c.url))

		c.readLoop(ctx, conn)

		c.mu.Lock()
		if c.conn == conn {
			c.conn = nil
		}
		c.mu.Unlock()
		conn.Close()

		if ctx.Err() != nil || c.isClosed() {
			return ctx.Err()
		}

		if !c.sleepBackoff(ctx, backoff) {
			return ctx.Err()
		}
		backoff = min(backoff*2, c.maxBackoff)
	}
}

func (c *WSClient) readLoop(ctx context.Context, conn *websocket.Conn) {
	for {
		if ctx.Err() != nil || c.isClosed() {
			return
		}

		conn.SetReadDeadline(time.Now().Add(c.readTimeout))
		_, message, err := conn.ReadMessage()
		if err != nil {
			if ctx.Err() == nil && !c.isClosed() {
				c.logger.Error("WebSocket read error", zap.String("url", c.url), zap.Error(err))
			}
			return
		}

		if c.onMessage == nil {
			continue
		}

		ticks := c.onMessage(message)
		for _, tick := range ticks {
			select {
			case c.ticks <- tick:
			case <-ctx.Done():
				return
			case <-c.done:
				return
			default:
				c.logger.Warn("Tick channel full, dropping tick", zap.String("symbol", tick.Symbol))
			}
		}
	}
}

// Close idempotently closes the WebSocket connection and signals Run to stop.
func (c *WSClient) Close() error {
	var err error
	c.closeOnce.Do(func() {
		close(c.done)
		c.mu.Lock()
		if c.conn != nil {
			err = c.conn.Close()
			c.conn = nil
		}
		c.mu.Unlock()
	})
	return err
}

func (c *WSClient) closeTicks() {
	c.closeTicksOnce.Do(func() {
		close(c.ticks)
	})
}

func (c *WSClient) isClosed() bool {
	select {
	case <-c.done:
		return true
	default:
		return false
	}
}

func (c *WSClient) sleepBackoff(ctx context.Context, d time.Duration) bool {
	timer := time.NewTimer(d)
	defer timer.Stop()

	select {
	case <-ctx.Done():
		return false
	case <-c.done:
		return false
	case <-timer.C:
		return true
	}
}
