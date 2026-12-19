package config

import (
	"strings"
	"time"

	"github.com/crypto-risk/alerting-service/internal/models"
	"github.com/spf13/viper"
)

type Config struct {
	Kafka     KafkaConfig           `mapstructure:"kafka"`
	Rules     RulesConfig           `mapstructure:"rules"`
	Notifiers models.NotifierConfig `mapstructure:"notifiers"`
	Database  DatabaseConfig        `mapstructure:"database"`
	Metrics   MetricsConfig         `mapstructure:"metrics"`
	Logging   LoggingConfig         `mapstructure:"logging"`
}

type DatabaseConfig struct {
	URL string `mapstructure:"url"`
}

type KafkaConfig struct {
	Brokers       []string `mapstructure:"brokers"`
	Topic         string   `mapstructure:"topic"`
	GroupID       string   `mapstructure:"group_id"`
	CommitInterval time.Duration `mapstructure:"commit_interval"`
}

type RulesConfig struct {
	RulesFile string `mapstructure:"rules_file"`
}

type MetricsConfig struct {
	Port int    `mapstructure:"port"`
	Path string `mapstructure:"path"`
}

type LoggingConfig struct {
	Level  string `mapstructure:"level"`
	Format string `mapstructure:"format"`
}

func Load(path string) (*Config, error) {
	v := viper.New()
	if path != "" {
		v.SetConfigFile(path)
	} else {
		v.SetConfigName("config")
		v.SetConfigType("yaml")
		v.AddConfigPath(".")
		v.AddConfigPath("./config")
		v.AddConfigPath("/etc/alerting-service")
	}

	// Set defaults
	setDefaults(v)

	// Read config file
	if err := v.ReadInConfig(); err != nil {
		// Config file not required, can use env vars
		if _, ok := err.(viper.ConfigFileNotFoundError); !ok {
			return nil, err
		}
	}

	// Bind environment variables
	v.SetEnvPrefix("ALERTING")
	v.SetEnvKeyReplacer(strings.NewReplacer(".", "_"))
	v.AutomaticEnv()

	var cfg Config
	if err := v.Unmarshal(&cfg); err != nil {
		return nil, err
	}

	return &cfg, nil
}

func setDefaults(v *viper.Viper) {
	v.SetDefault("kafka.brokers", []string{"localhost:9092"})
	v.SetDefault("kafka.topic", "signals.v1")
	v.SetDefault("kafka.group_id", "alerting-service")
	v.SetDefault("kafka.commit_interval", "5s")

	v.SetDefault("database.url", "")

	v.SetDefault("metrics.port", 9090)
	v.SetDefault("metrics.path", "/metrics")

	v.SetDefault("logging.level", "info")
	v.SetDefault("logging.format", "json")
}