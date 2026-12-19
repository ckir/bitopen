package models

import (
	"time"
)

type Signal struct {
	SignalID         string    `json:"signal_id"`
	Timestamp        time.Time `json:"timestamp"`
	Curve            string    `json:"curve"`
	BreakProb1Y      float64   `json:"break_prob_1y"`
	BreakProb5Y      float64   `json:"break_prob_5y"`
	ExpectedConstant float64   `json:"expected_constant"`
	Confidence       float64   `json:"confidence"`
	EvidenceIDs      []string  `json:"evidence_ids"`
	ModelVersion     string    `json:"model_version"`
}

type Rule struct {
	Name      string
	Condition string
	Severity  string // "info", "warning", "critical"
	Cooldown  time.Duration
}

type Alert struct {
	ID        string    `json:"id"`
	Rule      string    `json:"rule"`
	Signal    Signal    `json:"signal"`
	Severity  string    `json:"severity"`
	Timestamp time.Time `json:"timestamp"`
	Message   string    `json:"message"`
}

type NotifierConfig struct {
	Slack      SlackConfig      `mapstructure:"slack"`
	Email      EmailConfig      `mapstructure:"email"`
	PagerDuty  PagerDutyConfig  `mapstructure:"pagerduty"`
	Telegram   TelegramConfig   `mapstructure:"telegram"`
	Webhook    WebhookConfig    `mapstructure:"webhook"`
}

type SlackConfig struct {
	WebhookURL  string `mapstructure:"webhook_url"`
	Channel     string `mapstructure:"channel"`
	Username    string `mapstructure:"username"`
	IconEmoji   string `mapstructure:"icon_emoji"`
	Enabled     bool   `mapstructure:"enabled"`
}

type EmailConfig struct {
	SMTPHost     string   `mapstructure:"smtp_host"`
	SMTPPort     int      `mapstructure:"smtp_port"`
	Username     string   `mapstructure:"username"`
	Password     string   `mapstructure:"password"`
	From         string   `mapstructure:"from"`
	To           []string `mapstructure:"to"`
	UseTLS       bool     `mapstructure:"use_tls"`
	Enabled      bool     `mapstructure:"enabled"`
}

type PagerDutyConfig struct {
	IntegrationKey string `mapstructure:"integration_key"`
	Enabled        bool   `mapstructure:"enabled"`
}

type TelegramConfig struct {
	BotToken  string `mapstructure:"bot_token"`
	ChatID    string `mapstructure:"chat_id"`
	Enabled   bool   `mapstructure:"enabled"`
}

type WebhookConfig struct {
	URL     string            `mapstructure:"url"`
	Headers map[string]string `mapstructure:"headers"`
	Enabled bool              `mapstructure:"enabled"`
}