package models

type Exchange string

const (
	ExchangeBinance Exchange = "binance"
	ExchangeCoinbase Exchange = "coinbase"
	ExchangeDeribit Exchange = "deribit"
)

type MarketTick struct {
	Timestamp int64     `json:"timestamp"`  // Unix milliseconds
	Symbol    string    `json:"symbol"`     // e.g., "BTCUSDT", "BTC-USD", "BTC-PERPETUAL"
	Exchange  Exchange  `json:"exchange"`   // binance, coinbase, deribit
	Last      float64   `json:"last"`       // Last trade price
	Volume    float64   `json:"volume"`     // Trade volume
	Bid       float64   `json:"bid"`        // Best bid price
	Ask       float64   `json:"ask"`        // Best ask price
	BidSize   float64   `json:"bid_size"`   // Bid size
	AskSize   float64   `json:"ask_size"`   // Ask size
}

type OHLCV struct {
	Bucket    int64     `json:"bucket"`     // Time bucket start (unix ms)
	Symbol    string    `json:"symbol"`
	Exchange  Exchange  `json:"exchange"`
	Open      float64   `json:"open"`
	High      float64   `json:"high"`
	Low       float64   `json:"low"`
	Close     float64   `json:"close"`
	Volume    float64   `json:"volume"`
}

type ExchangeConfig struct {
	Binance  BinanceConfig  `mapstructure:"binance"`
	Coinbase CoinbaseConfig `mapstructure:"coinbase"`
	Deribit  DeribitConfig  `mapstructure:"deribit"`
}

type BinanceConfig struct {
	Enabled  bool     `mapstructure:"enabled"`
	Symbols  []string `mapstructure:"symbols"`
	Stream   string   `mapstructure:"stream"` // "trade" or "depth"
	URL      string   `mapstructure:"url"`
}

type CoinbaseConfig struct {
	Enabled  bool     `mapstructure:"enabled"`
	Products []string `mapstructure:"products"`
	URL      string   `mapstructure:"url"`
}

type DeribitConfig struct {
	Enabled    bool     `mapstructure:"enabled"`
	Instruments []string `mapstructure:"instruments"`
	URL        string   `mapstructure:"url"`
}

type KafkaConfig struct {
	Brokers       []string `mapstructure:"brokers"`
	Topic         string   `mapstructure:"topic"`
	BatchSize     int      `mapstructure:"batch_size"`
	BatchTimeout  string   `mapstructure:"batch_timeout"`
}

type GRPCConfig struct {
	Port int `mapstructure:"port"`
}

type StorageConfig struct {
	TimescaleDB TimescaleDBConfig `mapstructure:"timescaledb"`
}

type TimescaleDBConfig struct {
	URL         string `mapstructure:"url"`
	PoolSize    int    `mapstructure:"pool_size"`
	BatchSize   int    `mapstructure:"batch_size"`
	BatchTimeout string `mapstructure:"batch_timeout"`
}

type MetricsConfig struct {
	Port int    `mapstructure:"port"`
	Path string `mapstructure:"path"`
}

type LoggingConfig struct {
	Level  string `mapstructure:"level"`
	Format string `mapstructure:"format"`
}

type Config struct {
	Exchanges ExchangeConfig `mapstructure:"exchanges"`
	Kafka     KafkaConfig    `mapstructure:"kafka"`
	GRPC      GRPCConfig     `mapstructure:"grpc"`
	Storage   StorageConfig  `mapstructure:"storage"`
	Metrics   MetricsConfig  `mapstructure:"metrics"`
	Logging   LoggingConfig  `mapstructure:"logging"`
}