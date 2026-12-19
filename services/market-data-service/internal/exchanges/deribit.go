package exchanges

import (
	"context"
	"encoding/json"
	"fmt"
	"sync/atomic"
	"time"

	"github.com/gorilla/websocket"
	"go.uber.org/zap"

	"github.com/crypto-risk/market-data-service/internal/models"
)

type DeribitClient struct {
	*WSClient
	url         string
	instruments []string
	requestID   atomic.Int64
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
	Channel string         `json:"channel"`
	Data    []DeribitTrade `json:"data"`
}

type DeribitTrade struct {
	TradeSeq       int64   `json:"trade_seq"`
	TradeID        string  `json:"trade_id"`
	Timestamp      int64   `json:"timestamp"`
	Direction      string  `json:"direction"`
	Price          float64 `json:"price"`
	Amount         float64 `json:"amount"`
	InstrumentName string  `json:"instrument_name"`
}

func NewDeribitClient(baseURL string, instruments []string) *DeribitClient {
	c := &DeribitClient{
		url:         baseURL,
		instruments: instruments,
	}
	c.WSClient = NewWSClient(baseURL, c.subscribe, c.parseMessage)
	return c
}

func (c *DeribitClient) subscribe(conn *websocket.Conn) error {
	channels := make([]string, len(c.instruments))
	for i, inst := range c.instruments {
		channels[i] = "trades." + inst + ".raw"
	}

	subMsg := map[string]interface{}{
		"jsonrpc": "2.0",
		"id":      c.requestID.Add(1),
		"method":  "public/subscribe",
		"params": map[string]interface{}{
			"channels": channels,
		},
	}
	if err := conn.WriteJSON(subMsg); err != nil {
		return fmt.Errorf("failed to subscribe to Deribit: %w", err)
	}
	return nil
}

func (c *DeribitClient) parseMessage(data []byte) []models.MarketTick {
	var msg DeribitMessage
	if err := json.Unmarshal(data, &msg); err != nil {
		c.logger.Debug("Failed to unmarshal Deribit message", zap.Error(err))
		return nil
	}

	if msg.Error != nil {
		c.logger.Error("Deribit RPC error", zap.Int("code", msg.Error.Code), zap.String("message", msg.Error.Message))
		return nil
	}

	if msg.Method != "subscription" {
		return nil
	}

	var params DeribitSubscriptionParams
	if err := json.Unmarshal(msg.Params, &params); err != nil {
		c.logger.Debug("Failed to unmarshal Deribit subscription params", zap.Error(err))
		return nil
	}

	ticks := make([]models.MarketTick, 0, len(params.Data))
	for _, trade := range params.Data {
		ticks = append(ticks, models.MarketTick{
			Timestamp: trade.Timestamp,
			Symbol:    trade.InstrumentName,
			Exchange:  models.ExchangeDeribit,
			Last:      trade.Price,
			Volume:    trade.Amount,
			Bid:       nil,
			Ask:       nil,
			BidSize:   0,
			AskSize:   0,
		})
	}
	return ticks
}

// ConnectAndCollect is a test helper that connects and collects N ticks.
func (c *DeribitClient) ConnectAndCollect(ctx context.Context, count int) ([]models.MarketTick, error) {
	runCtx, cancel := context.WithCancel(ctx)
	defer cancel()
	defer c.Close()

	go func() {
		_ = c.Run(runCtx)
	}()

	var ticks []models.MarketTick
	for len(ticks) < count {
		select {
		case tick, ok := <-c.Ticks():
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
