package config

import (
	"strings"
	"time"

	"github.com/crypto-risk/market-data-service/internal/models"
	"github.com/spf13/viper"
)

func Load(configPath ...string) (*models.Config, error) {
	v := viper.New()
	if len(configPath) > 0 && configPath[0] != "" {
		v.SetConfigFile(configPath[0])
	} else {
		v.SetConfigName("config")
		v.SetConfigType("yaml")
		v.AddConfigPath(".")
		v.AddConfigPath("./config")
		v.AddConfigPath("/etc/market-data-service")
	}

	// Set defaults
	setDefaults(v)

	// Read config file
	if err := v.ReadInConfig(); err != nil {
		if _, ok := err.(viper.ConfigFileNotFoundError); !ok {
			return nil, err
		}
	}

	// Bind environment variables
	v.SetEnvPrefix("MARKET_DATA")
	v.SetEnvKeyReplacer(strings.NewReplacer(".", "_"))
	v.AutomaticEnv()

	var cfg models.Config
	if err := v.Unmarshal(&cfg); err != nil {
		return nil, err
	}

	// Parse durations
	if cfg.Kafka.BatchTimeout != "" {
		d, err := time.ParseDuration(cfg.Kafka.BatchTimeout)
		if err != nil {
			return nil, err
		}
		// Store as string for now, parsed when needed
		_ = d
	}

	if cfg.Storage.TimescaleDB.BatchTimeout != "" {
		d, err := time.ParseDuration(cfg.Storage.TimescaleDB.BatchTimeout)
		if err != nil {
			return nil, err
		}
		_ = d
	}

	return &cfg, nil
}

func setDefaults(v *viper.Viper) {
	// Kafka defaults
	v.SetDefault("kafka.brokers", []string{"localhost:9092"})
	v.SetDefault("kafka.topic", "market.ticks.v1")
	v.SetDefault("kafka.batch_size", 100)
	v.SetDefault("kafka.batch_timeout", "100ms")

	// gRPC defaults
	v.SetDefault("grpc.port", 9091)

	// Storage defaults
	v.SetDefault("storage.timescaledb.url", "")
	v.SetDefault("storage.timescaledb.pool_size", 10)
	v.SetDefault("storage.timescaledb.batch_size", 500)
	v.SetDefault("storage.timescaledb.batch_timeout", "1s")

	// Metrics defaults
	v.SetDefault("metrics.port", 9090)
	v.SetDefault("metrics.path", "/metrics")

	// Logging defaults
	v.SetDefault("logging.level", "info")
	v.SetDefault("logging.format", "json")

	// Exchange defaults
	v.SetDefault("exchanges.binance.enabled", true)
	v.SetDefault("exchanges.binance.url", "wss://stream.binance.com:9443/ws")
	v.SetDefault("exchanges.binance.symbols", []string{"BTCUSDT", "ETHUSDT"})
	v.SetDefault("exchanges.binance.stream", "trade")

	v.SetDefault("exchanges.coinbase.enabled", true)
	v.SetDefault("exchanges.coinbase.url", "wss://ws-feed.exchange.coinbase.com")
	v.SetDefault("exchanges.coinbase.products", []string{"BTC-USD", "ETH-USD"})

	v.SetDefault("exchanges.deribit.enabled", true)
	v.SetDefault("exchanges.deribit.url", "wss://www.deribit.com/ws/api/v2")
	v.SetDefault("exchanges.deribit.instruments", []string{"BTC-PERPETUAL", "ETH-PERPETUAL"})
}