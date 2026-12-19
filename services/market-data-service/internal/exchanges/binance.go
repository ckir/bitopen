package exchanges

import (
	"context"
	"encoding/json"
	"fmt"
	"strings"
	"time"

	"go.uber.org/zap"

	"github.com/crypto-risk/market-data-service/internal/models"
)

type BinanceClient struct {
	*WSClient
	url     string
	symbols []string
}

type BinanceTradeEvent struct {
	EventType    string `json:"e"`
	EventTime    int64  `json:"E"`
	Symbol       string `json:"s"`
	TradeID      int64  `json:"t"`
	Price        string `json:"p"`
	Quantity     string `json:"q"`
	TradeTime    int64  `json:"T"`
	IsBuyerMaker bool   `json:"m"`
}

func buildBinanceURL(baseURL string, symbols []string) string {
	base := strings.TrimRight(baseURL, "/")
	base = strings.TrimSuffix(base, "/ws")

	streams := make([]string, len(symbols))
	for i, sym := range symbols {
		streams[i] = strings.ToLower(sym) + "@trade"
	}
	streamPath := strings.Join(streams, "/")
	return fmt.Sprintf("%s/stream?streams=%s", base, streamPath)
}

func NewBinanceClient(baseURL string, symbols []string) *BinanceClient {
	fullURL := buildBinanceURL(baseURL, symbols)
	c := &BinanceClient{
		url:     fullURL,
		symbols: symbols,
	}
	c.WSClient = NewWSClient(fullURL, nil, c.parseMessage)
	return c
}

func (c *BinanceClient) parseMessage(data []byte) []models.MarketTick {
	// Binance combined stream wraps messages in {"stream":"...","data":{...}}
	var wrapper struct {
		Stream string          `json:"stream"`
		Data   json.RawMessage `json:"data"`
	}

	if err := json.Unmarshal(data, &wrapper); err != nil {
		c.logger.Debug("Failed to unmarshal Binance wrapper", zap.Error(err), zap.String("data", string(data)))
		return nil
	}

	var trade BinanceTradeEvent
	if err := json.Unmarshal(wrapper.Data, &trade); err != nil {
		c.logger.Debug("Failed to unmarshal Binance trade", zap.Error(err))
		return nil
	}

	if trade.EventType != "trade" {
		return nil
	}

	price, err := parseFloat(trade.Price)
	if err != nil {
		c.logger.Debug("Dropping Binance trade with malformed price", zap.String("price", trade.Price), zap.Error(err))
		return nil
	}

	qty, err := parseFloat(trade.Quantity)
	if err != nil {
		c.logger.Debug("Dropping Binance trade with malformed quantity", zap.String("quantity", trade.Quantity), zap.Error(err))
		return nil
	}

	return []models.MarketTick{{
		Timestamp: trade.TradeTime,
		Symbol:    trade.Symbol,
		Exchange:  models.ExchangeBinance,
		Last:      price,
		Volume:    qty,
		Bid:       nil,
		Ask:       nil,
		BidSize:   0,
		AskSize:   0,
	}}
}

// ConnectAndCollect is a test helper that connects and collects N ticks.
func (c *BinanceClient) ConnectAndCollect(ctx context.Context, count int) ([]models.MarketTick, error) {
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
