package exchanges

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/gorilla/websocket"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"

	"github.com/crypto-risk/market-data-service/internal/models"
)

func newWSServer(handler func(*websocket.Conn)) *httptest.Server {
	return httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		upgrader := websocket.Upgrader{}
		conn, err := upgrader.Upgrade(w, r, nil)
		if err != nil {
			return
		}
		defer conn.Close()
		handler(conn)
	}))
}

func wsURL(server *httptest.Server) string {
	return "ws" + strings.TrimPrefix(server.URL, "http")
}

func TestBinanceWebsocket_ParsesTradeEvents(t *testing.T) {
	server := newWSServer(func(conn *websocket.Conn) {
		for i := 0; i < 5; i++ {
			msg := fmt.Sprintf(`{"stream":"btcusdt@trade","data":{"e":"trade","E":%d,"s":"BTCUSDT","t":%d,"p":"50000.00","q":"0.1","T":%d,"m":false}}`,
				123456789+i, 12345+i, 123456789+i)
			conn.WriteMessage(websocket.TextMessage, []byte(msg))
			time.Sleep(10 * time.Millisecond)
		}
		time.Sleep(100 * time.Millisecond)
	})
	defer server.Close()

	client := NewBinanceClient(wsURL(server), []string{"BTCUSDT"})
	ticks, err := client.ConnectAndCollect(context.Background(), 5)

	require.NoError(t, err)
	require.Len(t, ticks, 5)

	for _, tick := range ticks {
		assert.Equal(t, "BTCUSDT", tick.Symbol)
		assert.Equal(t, 50000.0, tick.Last)
		assert.Equal(t, models.ExchangeBinance, tick.Exchange)
	}
}

func TestCoinbaseWebsocket_ParsesTradeEvents(t *testing.T) {
	server := newWSServer(func(conn *websocket.Conn) {
		conn.WriteMessage(websocket.TextMessage, []byte(`{"type":"subscriptions","channels":[{"name":"matches","product_ids":["BTC-USD"]}]}`))
		time.Sleep(10 * time.Millisecond)
		for i := 0; i < 3; i++ {
			msg := fmt.Sprintf(`{"type":"match","trade_id":%d,"sequence":%d,"maker_order_id":"","taker_order_id":"","time":"2026-01-01T00:00:%02dZ","product_id":"BTC-USD","size":"0.1","price":"50000.00","side":"buy"}`,
				12345+i, 12345+i, i)
			conn.WriteMessage(websocket.TextMessage, []byte(msg))
			time.Sleep(10 * time.Millisecond)
		}
		time.Sleep(100 * time.Millisecond)
	})
	defer server.Close()

	client := NewCoinbaseClient(wsURL(server), []string{"BTC-USD"})
	ticks, err := client.ConnectAndCollect(context.Background(), 3)

	require.NoError(t, err)
	require.Len(t, ticks, 3)

	for _, tick := range ticks {
		assert.Equal(t, "BTC-USD", tick.Symbol)
		assert.Equal(t, 50000.0, tick.Last)
		assert.Equal(t, models.ExchangeCoinbase, tick.Exchange)
	}
}

func TestDeribitWebsocket_ParsesTradeEvents(t *testing.T) {
	server := newWSServer(func(conn *websocket.Conn) {
		conn.WriteMessage(websocket.TextMessage, []byte(`{"jsonrpc":"2.0","id":1,"result":["trades.BTC-PERPETUAL.raw"]}`))
		time.Sleep(10 * time.Millisecond)
		for i := 0; i < 3; i++ {
			msg := fmt.Sprintf(`{"jsonrpc":"2.0","method":"subscription","params":{"channel":"trades.BTC-PERPETUAL.raw","data":[{"trade_seq":%d,"trade_id":"%d","timestamp":%d,"direction":"buy","price":50000.0,"amount":0.1,"instrument_name":"BTC-PERPETUAL"}]}}`,
				12345+i, 12345+i, 1234567890000+i*1000)
			conn.WriteMessage(websocket.TextMessage, []byte(msg))
			time.Sleep(10 * time.Millisecond)
		}
		time.Sleep(100 * time.Millisecond)
	})
	defer server.Close()

	client := NewDeribitClient(wsURL(server), []string{"BTC-PERPETUAL"})
	ticks, err := client.ConnectAndCollect(context.Background(), 3)

	require.NoError(t, err)
	require.Len(t, ticks, 3)

	for _, tick := range ticks {
		assert.Equal(t, "BTC-PERPETUAL", tick.Symbol)
		assert.Equal(t, 50000.0, tick.Last)
		assert.Equal(t, models.ExchangeDeribit, tick.Exchange)
	}
}

func TestMarketTick_JSONSerialization(t *testing.T) {
	bid := 49999.0
	ask := 50001.0
	tick := models.MarketTick{
		Timestamp:  time.Now().UnixMilli(),
		Symbol:     "BTCUSDT",
		Exchange:   models.ExchangeBinance,
		Last:       50000.0,
		Volume:     0.1,
		Bid:        &bid,
		Ask:        &ask,
		BidSize:    1.0,
		AskSize:    2.0,
	}

	data, err := json.Marshal(tick)

	require.NoError(t, err)

	var decoded models.MarketTick

	err = json.Unmarshal(data, &decoded)
	require.NoError(t, err)

	assert.Equal(t, tick.Symbol, decoded.Symbol)
	assert.Equal(t, tick.Exchange, decoded.Exchange)
	assert.Equal(t, tick.Last, decoded.Last)
}