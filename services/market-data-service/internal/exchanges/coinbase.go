package exchanges

import (
	"context"
	"encoding/json"
	"fmt"
	"time"

	"github.com/gorilla/websocket"
	"go.uber.org/zap"

	"github.com/crypto-risk/market-data-service/internal/models"
)

type CoinbaseClient struct {
	*WSClient
	url      string
	products []string
}

type CoinbaseMessage struct {
	Type      string            `json:"type"`
	ProductID string            `json:"product_id"`
	TradeID   int64             `json:"trade_id"`
	Sequence  int64             `json:"sequence"`
	Time      string            `json:"time"`
	Size      string            `json:"size"`
	Price     string            `json:"price"`
	Side      string            `json:"side"`
	Channels  []CoinbaseChannel `json:"channels"`
}

type CoinbaseChannel struct {
	Name       string   `json:"name"`
	ProductIDs []string `json:"product_ids"`
}

func NewCoinbaseClient(baseURL string, products []string) *CoinbaseClient {
	c := &CoinbaseClient{
		url:      baseURL,
		products: products,
	}
	c.WSClient = NewWSClient(baseURL, c.subscribe, c.parseMessage)
	return c
}

func (c *CoinbaseClient) subscribe(conn *websocket.Conn) error {
	subMsg := map[string]interface{}{
		"type":        "subscribe",
		"product_ids": c.products,
		"channels":    []string{"matches"},
	}
	if err := conn.WriteJSON(subMsg); err != nil {
		return fmt.Errorf("failed to subscribe to Coinbase: %w", err)
	}
	return nil
}

func (c *CoinbaseClient) parseMessage(data []byte) []models.MarketTick {
	var msg CoinbaseMessage
	if err := json.Unmarshal(data, &msg); err != nil {
		c.logger.Debug("Failed to unmarshal Coinbase message", zap.Error(err))
		return nil
	}

	if msg.Type == "subscriptions" || msg.Type == "heartbeat" || msg.Type != "match" {
		return nil
	}

	price, err := parseFloat(msg.Price)
	if err != nil {
		c.logger.Debug("Dropping Coinbase match with malformed price", zap.String("price", msg.Price), zap.Error(err))
		return nil
	}

	size, err := parseFloat(msg.Size)
	if err != nil {
		c.logger.Debug("Dropping Coinbase match with malformed size", zap.String("size", msg.Size), zap.Error(err))
		return nil
	}

	ts, err := time.Parse(time.RFC3339Nano, msg.Time)
	if err != nil {
		ts = time.Now()
	}

	return []models.MarketTick{{
		Timestamp: ts.UnixMilli(),
		Symbol:    msg.ProductID,
		Exchange:  models.ExchangeCoinbase,
		Last:      price,
		Volume:    size,
		Bid:       nil,
		Ask:       nil,
		BidSize:   0,
		AskSize:   0,
	}}
}

// ConnectAndCollect is a test helper that connects and collects N ticks.
func (c *CoinbaseClient) ConnectAndCollect(ctx context.Context, count int) ([]models.MarketTick, error) {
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
