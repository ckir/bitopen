package exchanges

import (
	"context"
	"encoding/json"
	"fmt"
	"net/url"
	"strings"
	"sync"
	"time"

	"github.com/gorilla/websocket"
	"go.uber.org/zap"

	"github.com/crypto-risk/market-data-service/internal/models"
)

type BinanceClient struct {
	url      string
	symbols  []string
	stream   string
	logger   *zap.Logger
	mu       sync.Mutex
	conn     *websocket.Conn
	done     chan struct{}
	ticks    chan models.MarketTick
	reconnectDelay time.Duration
}

type BinanceTradeEvent struct {
	EventType string `json:"e"`
	EventTime int64  `json:"E"`
	Symbol    string `json:"s"`
	TradeID   int64  `json:"t"`
	Price     string `json:"p"`
	Quantity  string `json:"q"`
	TradeTime int64  `json:"T"`
	IsBuyerMaker bool `json:"m"`
}

type BinanceDepthEvent struct {
	EventType string `json:"e"`
	EventTime int64  `json:"E"`
	Symbol    string `json:"s"`
	FirstUpdateID int64 `json:"U"`
	FinalUpdateID int64 `json:"u"`
	Bids      [][]string `json:"b"`
	Asks      [][]string `json:"a"`
}

func NewBinanceClient(baseURL string, symbols []string) *BinanceClient {
	// Build stream URL for combined streams
	streams := make([]string, len(symbols))
	for i, sym := range symbols {
		lowerSym := strings.ToLower(sym)
		streams[i] = lowerSym + "@trade"
	}
	streamPath := strings.Join(streams, "/")
	fullURL := fmt.Sprintf("%s/stream?streams=%s", baseURL, url.QueryEscape(streamPath))

	return &BinanceClient{
		url:           fullURL,
		symbols:       symbols,
		stream:        "trade",
		logger:        zap.NewNop(),
		done:          make(chan struct{}),
		ticks:         make(chan models.MarketTick, 1000),
		reconnectDelay: 5 * time.Second,
	}
}

func (c *BinanceClient) SetLogger(logger *zap.Logger) {
	c.logger = logger
}

func (c *BinanceClient) Connect(ctx context.Context) error {
	c.mu.Lock()
	defer c.mu.Unlock()

	if c.conn != nil {
		return nil
	}

	dialer := websocket.Dialer{
		HandshakeTimeout: 10 * time.Second,
	}

	conn, _, err := dialer.DialContext(ctx, c.url, nil)
	if err != nil {
		return fmt.Errorf("failed to connect to Binance: %w", err)
	}

	c.conn = conn
	c.done = make(chan struct{})

	go c.readLoop(ctx)

	c.logger.Info("Connected to Binance", zap.String("url", c.url), zap.Strings("symbols", c.symbols))
	return nil
}

func (c *BinanceClient) readLoop(ctx context.Context) {
	defer func() {
		c.mu.Lock()
		c.conn = nil
		c.mu.Unlock()
		close(c.ticks)
	}()

	for {
		select {
		case <-ctx.Done():
			return
		case <-c.done:
			return
		default:
			_, message, err := c.conn.ReadMessage()
			if err != nil {
				c.logger.Error("Binance read error", zap.Error(err))
				// Trigger reconnect
				go c.reconnect(ctx)
				return
			}

			c.processMessage(message)
		}
	}
}

func (c *BinanceClient) processMessage(data []byte) {
	// Binance combined stream wraps messages in {"stream":"...","data":{...}}
	var wrapper struct {
		Stream string          `json:"stream"`
		Data   json.RawMessage `json:"data"`
	}

	if err := json.Unmarshal(data, &wrapper); err != nil {
		c.logger.Debug("Failed to unmarshal Binance wrapper", zap.Error(err), zap.String("data", string(data)))
		return
	}

	var trade BinanceTradeEvent
	if err := json.Unmarshal(wrapper.Data, &trade); err != nil {
		c.logger.Debug("Failed to unmarshal Binance trade", zap.Error(err))
		return
	}

	if trade.EventType != "trade" {
		return
	}

	price, _ := parseFloat(trade.Price)
	qty, _ := parseFloat(trade.Quantity)

	tick := models.MarketTick{
		Timestamp: trade.TradeTime,
		Symbol:    trade.Symbol,
		Exchange:  models.ExchangeBinance,
		Last:      price,
		Volume:    qty,
		Bid:       price, // Approximate for trade-only stream
		Ask:       price,
		BidSize:   0,
		AskSize:   0,
	}

	select {
	case c.ticks <- tick:
	default:
		c.logger.Warn("Binance tick channel full, dropping tick")
	}
}

func (c *BinanceClient) reconnect(ctx context.Context) {
	c.mu.Lock()
	if c.conn != nil {
		c.conn.Close()
		c.conn = nil
	}
	c.mu.Unlock()

	select {
	case <-ctx.Done():
		return
	case <-time.After(c.reconnectDelay):
	}

	c.logger.Info("Reconnecting to Binance...")
	if err := c.Connect(ctx); err != nil {
		c.logger.Error("Binance reconnect failed", zap.Error(err))
		// Exponential backoff
		c.reconnectDelay = min(c.reconnectDelay*2, 60*time.Second)
		go c.reconnect(ctx)
	} else {
		c.reconnectDelay = 5 * time.Second
	}
}

func (c *BinanceClient) Ticks() <-chan models.MarketTick {
	return c.ticks
}

func (c *BinanceClient) Close() error {
	c.mu.Lock()
	defer c.mu.Unlock()

	close(c.done)
	if c.conn != nil {
		return c.conn.Close()
	}
	return nil
}

// ConnectAndCollect is a test helper that connects and collects N ticks
func (c *BinanceClient) ConnectAndCollect(ctx context.Context, count int) ([]models.MarketTick, error) {
	// Override URL for test server
	serverURL := c.url
	if strings.Contains(serverURL, "httptest") {
		c.url = serverURL
	}

	if err := c.Connect(ctx); err != nil {
		return nil, err
	}
	defer c.Close()

	var ticks []models.MarketTick
	for len(ticks) < count {
		select {
		case tick, ok := <-c.ticks:
			if !ok {
				return ticks, nil
			}
			ticks = append(ticks, tick)
		case <-ctx.Done():
			return ticks, ctx.Err()
		case <-time.After(5 * time.Second):
			return ticks, fmt.Errorf("timeout waiting for ticks")
		}
	}
	return ticks, nil
}