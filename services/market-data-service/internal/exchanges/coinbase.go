package exchanges

import (
	"context"
	"encoding/json"
	"fmt"
	"sync"
	"time"

	"github.com/gorilla/websocket"
	"go.uber.org/zap"

	"github.com/crypto-risk/market-data-service/internal/models"
)

type CoinbaseClient struct {
	url       string
	products  []string
	logger    *zap.Logger
	mu        sync.Mutex
	conn      *websocket.Conn
	done      chan struct{}
	ticks     chan models.MarketTick
	reconnectDelay time.Duration
}

type CoinbaseMessage struct {
	Type        string `json:"type"`
	ProductID   string `json:"product_id"`
	TradeID     int64  `json:"trade_id"`
	Sequence    int64  `json:"sequence"`
	Time        string `json:"time"`
	Size        string `json:"size"`
	Price       string `json:"price"`
	Side        string `json:"side"`
	Channels    []CoinbaseChannel `json:"channels"`
}

type CoinbaseChannel struct {
	Name        string   `json:"name"`
	ProductIDs  []string `json:"product_ids"`
}

func NewCoinbaseClient(baseURL string, products []string) *CoinbaseClient {
	return &CoinbaseClient{
		url:            baseURL,
		products:       products,
		logger:         zap.NewNop(),
		done:           make(chan struct{}),
		ticks:          make(chan models.MarketTick, 1000),
		reconnectDelay: 5 * time.Second,
	}
}

func (c *CoinbaseClient) SetLogger(logger *zap.Logger) {
	c.logger = logger
}

func (c *CoinbaseClient) Connect(ctx context.Context) error {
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
		return fmt.Errorf("failed to connect to Coinbase: %w", err)
	}

	c.conn = conn
	c.done = make(chan struct{})

	// Subscribe to matches channel
	subMsg := map[string]interface{}{
		"type": "subscribe",
		"product_ids": c.products,
		"channels": []string{"matches"},
	}
	if err := conn.WriteJSON(subMsg); err != nil {
		conn.Close()
		return fmt.Errorf("failed to subscribe to Coinbase: %w", err)
	}

	go c.readLoop(ctx)

	c.logger.Info("Connected to Coinbase", zap.String("url", c.url), zap.Strings("products", c.products))
	return nil
}

func (c *CoinbaseClient) readLoop(ctx context.Context) {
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
				c.logger.Error("Coinbase read error", zap.Error(err))
				go c.reconnect(ctx)
				return
			}

			c.processMessage(message)
		}
	}
}

func (c *CoinbaseClient) processMessage(data []byte) {
	var msg CoinbaseMessage
	if err := json.Unmarshal(data, &msg); err != nil {
		c.logger.Debug("Failed to unmarshal Coinbase message", zap.Error(err))
		return
	}

	// Skip subscription confirmation messages
	if msg.Type == "subscriptions" || msg.Type == "heartbeat" {
		return
	}

	if msg.Type != "match" {
		return
	}

	price, _ := parseFloat(msg.Price)
	size, _ := parseFloat(msg.Size)

	// Parse timestamp
	ts, err := time.Parse(time.RFC3339Nano, msg.Time)
	if err != nil {
		ts = time.Now()
	}

	tick := models.MarketTick{
		Timestamp: ts.UnixMilli(),
		Symbol:    msg.ProductID,
		Exchange:  models.ExchangeCoinbase,
		Last:      price,
		Volume:    size,
		Bid:       price,
		Ask:       price,
		BidSize:   0,
		AskSize:   0,
	}

	select {
	case c.ticks <- tick:
	default:
		c.logger.Warn("Coinbase tick channel full, dropping tick")
	}
}

func (c *CoinbaseClient) reconnect(ctx context.Context) {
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

	c.logger.Info("Reconnecting to Coinbase...")
	if err := c.Connect(ctx); err != nil {
		c.logger.Error("Coinbase reconnect failed", zap.Error(err))
		c.reconnectDelay = min(c.reconnectDelay*2, 60*time.Second)
		go c.reconnect(ctx)
	} else {
		c.reconnectDelay = 5 * time.Second
	}
}

func (c *CoinbaseClient) Ticks() <-chan models.MarketTick {
	return c.ticks
}

func (c *CoinbaseClient) Close() error {
	c.mu.Lock()
	defer c.mu.Unlock()

	close(c.done)
	if c.conn != nil {
		return c.conn.Close()
	}
	return nil
}

func (c *CoinbaseClient) ConnectAndCollect(ctx context.Context, count int) ([]models.MarketTick, error) {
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