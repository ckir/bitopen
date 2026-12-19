package exchanges

import (
	"context"
	"fmt"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
	"time"

	"github.com/gorilla/websocket"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"

	"github.com/crypto-risk/market-data-service/internal/models"
)

func TestWSClient_ReconnectsOnDrops(t *testing.T) {
	var connCount atomic.Int32
	var readLoops atomic.Int32

	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		upgrader := websocket.Upgrader{}
		conn, err := upgrader.Upgrade(w, r, nil)
		if err != nil {
			return
		}
		defer conn.Close()

		n := connCount.Add(1)
		msg := fmt.Sprintf(`{"stream":"btcusdt@trade","data":{"e":"trade","E":1,"s":"BTCUSDT","t":%d,"p":"%d.0","q":"0.1","T":1,"m":false}}`, n, 50000+n)
		_ = conn.WriteMessage(websocket.TextMessage, []byte(msg))

		if n <= 3 {
			// Drop the connection immediately for the first 3 connections.
			return
		}
		// Keep the 4th connection alive briefly until client closes.
		time.Sleep(100 * time.Millisecond)
	}))
	defer server.Close()

	client := NewBinanceClient(wsURL(server), []string{"BTCUSDT"})
	// Override URL to raw server URL for WSClient test, and use short backoff.
	client.WSClient.url = wsURL(server)
	client.WSClient.initialBackoff = 10 * time.Millisecond
	client.WSClient.maxBackoff = 50 * time.Millisecond
	origOnMessage := client.WSClient.onMessage
	client.WSClient.onMessage = func(data []byte) []models.MarketTick {
		readLoops.Add(1)
		return origOnMessage(data)
	}

	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()

	runDone := make(chan error, 1)
	go func() {
		runDone <- client.Run(ctx)
	}()

	var ticks []models.MarketTick
	for len(ticks) < 4 {
		select {
		case tick, ok := <-client.Ticks():
			if !ok {
				t.Fatalf("ticks channel closed prematurely after %d ticks", len(ticks))
			}
			ticks = append(ticks, tick)
		case <-ctx.Done():
			t.Fatalf("timed out waiting for 4 ticks, got %d", len(ticks))
		}
	}

	require.NoError(t, client.Close())
	<-runDone

	// Ticks channel must be closed after Run returns.
	_, ok := <-client.Ticks()
	assert.False(t, ok, "ticks channel should be closed after Run returns")

	assert.GreaterOrEqual(t, connCount.Load(), int32(4))
	assert.Equal(t, int32(4), readLoops.Load(), "bounded message processing")
	for _, tick := range ticks {
		assert.Nil(t, tick.Bid, "Bid should be nil for trade-only stream")
		assert.Nil(t, tick.Ask, "Ask should be nil for trade-only stream")
	}
}

func TestWSClient_DoubleCloseSafe(t *testing.T) {
	client := NewWSClient("ws://127.0.0.1:0", nil, nil)
	assert.NoError(t, client.Close())
	assert.NoError(t, client.Close())
}

func TestBinanceURL_Format(t *testing.T) {
	client := NewBinanceClient("wss://stream.binance.com:9443/ws", []string{"BTCUSDT", "ETHUSDT"})
	assert.Equal(t, "wss://stream.binance.com:9443/stream?streams=btcusdt@trade/ethusdt@trade", client.url)

	clientNoWS := NewBinanceClient("wss://stream.binance.com:9443", []string{"BTCUSDT", "ETHUSDT"})
	assert.Equal(t, "wss://stream.binance.com:9443/stream?streams=btcusdt@trade/ethusdt@trade", clientNoWS.url)
}

func TestWSClient_DropsMalformedPrice(t *testing.T) {
	binanceClient := NewBinanceClient("wss://stream.binance.com:9443/ws", []string{"BTCUSDT"})
	ticks := binanceClient.parseMessage([]byte(`{"stream":"btcusdt@trade","data":{"e":"trade","E":1,"s":"BTCUSDT","t":1,"p":"not-a-number","q":"0.1","T":1,"m":false}}`))
	assert.Empty(t, ticks, "malformed Binance price should be dropped")

	ticksBadQty := binanceClient.parseMessage([]byte(`{"stream":"btcusdt@trade","data":{"e":"trade","E":1,"s":"BTCUSDT","t":1,"p":"50000.0","q":"bad","T":1,"m":false}}`))
	assert.Empty(t, ticksBadQty, "malformed Binance quantity should be dropped")

	coinbaseClient := NewCoinbaseClient("wss://ws-feed.exchange.coinbase.com", []string{"BTC-USD"})
	cbTicks := coinbaseClient.parseMessage([]byte(`{"type":"match","trade_id":1,"time":"2026-01-01T00:00:00Z","product_id":"BTC-USD","size":"0.1","price":"invalid"}`))
	assert.Empty(t, cbTicks, "malformed Coinbase price should be dropped")
}
