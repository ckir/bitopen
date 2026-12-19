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

type DeribitClient struct {
	url          string
	instruments  []string
	logger       *zap.Logger
	mu           sync.Mutex
	conn         *websocket.Conn
	done         chan struct{}
	ticks        chan models.MarketTick
	reconnectDelay time.Duration
	requestID    int64
}

type DeribitMessage struct {
	JSONRPC string          `json:"jsonrpc"`
	ID      int64           `json:"id"`
	Method  string          `json:"method"`
	Params  json.RawMessage `json:"params"`
	Result  json.RawMessage `json:"result"`
	Error   *DeribitError   `json:"error"`
}

type DeribitError struct {
	Code    int    `json:"code"`
	Message string `json:"message"`
}

type DeribitSubscriptionParams struct {
	Channel string `json:"channel"`
	Data    []DeribitTrade `json:"data"`
}

type DeribitTrade struct {
	TradeSeq      int64   `json:"trade_seq"`
	TradeID       string  `json:"trade_id"`
	Timestamp     int64   `json:"timestamp"`
	Direction     string  `json:"direction"`
	Price         float64 `json:"price"`
	Amount        float64 `json:"amount"`
	InstrumentName string `json:"instrument_name"`
}

func NewDeribitClient(baseURL string, instruments []string) *DeribitClient {
	return &DeribitClient{
		url:            baseURL,
		instruments:    instruments,
		logger:         zap.NewNop(),
		done:           make(chan struct{}),
		ticks:          make(chan models.MarketTick, 1000),
		reconnectDelay: 5 * time.Second,
	}
}

func (c *DeribitClient) SetLogger(logger *zap.Logger) {
	c.logger = logger
}

func (c *DeribitClient) Connect(ctx context.Context) error {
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
		return fmt.Errorf("failed to connect to Deribit: %w", err)
	}

	c.conn = conn
	c.done = make(chan struct{})

	// Subscribe to trades
	channels := make([]string, len(c.instruments))
	for i, inst := range c.instruments {
		channels[i] = "trades." + inst + ".raw"
	}

	subMsg := map[string]interface{}{
		"jsonrpc": "2.0",
		"id":      c.nextRequestID(),
		"method":  "public/subscribe",
		"params": map[string]interface{}{
			"channels": channels,
		},
	}
	if err := conn.WriteJSON(subMsg); err != nil {
		conn.Close()
		return fmt.Errorf("failed to subscribe to Deribit: %w", err)
	}

	go c.readLoop(ctx)

	c.logger.Info("Connected to Deribit", zap.String("url", c.url), zap.Strings("instruments", c.instruments))
	return nil
}

func (c *DeribitClient) nextRequestID() int64 {
	c.requestID++
	return c.requestID
}

func (c *DeribitClient) readLoop(ctx context.Context) {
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
				c.logger.Error("Deribit read error", zap.Error(err))
				go c.reconnect(ctx)
				return
			}

			c.processMessage(message)
		}
	}
}

func (c *DeribitClient) processMessage(data []byte) {
	var msg DeribitMessage
	if err := json.Unmarshal(data, &msg); err != nil {
		c.logger.Debug("Failed to unmarshal Deribit message", zap.Error(err))
		return
	}

	// Handle subscription response
	if msg.ID > 0 && msg.Result != nil {
		c.logger.Debug("Deribit subscription confirmed")
		return
	}

	// Handle error responses
	if msg.Error != nil {
		c.logger.Error("Deribit error", zap.Int("code", msg.Error.Code), zap.String("message", msg.Error.Message))
		return
	}

	// Handle subscription data
	if msg.Method == "subscription" {
		var params DeribitSubscriptionParams
		if err := json.Unmarshal(msg.Params, &params); err != nil {
			c.logger.Debug("Failed to unmarshal Deribit subscription params", zap.Error(err))
			return
		}

		for _, trade := range params.Data {
			ts := time.UnixMilli(trade.Timestamp)
			tick := models.MarketTick{
				Timestamp: ts.UnixMilli(),
				Symbol:    trade.InstrumentName,
				Exchange:  models.ExchangeDeribit,
				Last:      trade.Price,
				Volume:    trade.Amount,
				Bid:       trade.Price,
				Ask:       trade.Price,
				BidSize:   0,
				AskSize:   0,
			}

			select {
			case c.ticks <- tick:
			default:
				c.logger.Warn("Deribit tick channel full, dropping tick")
			}
		}
	}
}

func (c *DeribitClient) reconnect(ctx context.Context) {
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

	c.logger.Info("Reconnecting to Deribit...")
	if err := c.Connect(ctx); err != nil {
		c.logger.Error("Deribit reconnect failed", zap.Error(err))
		c.reconnectDelay = min(c.reconnectDelay*2, 60*time.Second)
		go c.reconnect(ctx)
	} else {
		c.reconnectDelay = 5 * time.Second
	}
}

func (c *DeribitClient) Ticks() <-chan models.MarketTick {
	return c.ticks
}

func (c *DeribitClient) Close() error {
	c.mu.Lock()
	defer c.mu.Unlock()

	close(c.done)
	if c.conn != nil {
		return c.conn.Close()
	}
	return nil
}

func (c *DeribitClient) ConnectAndCollect(ctx context.Context, count int) ([]models.MarketTick, error) {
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