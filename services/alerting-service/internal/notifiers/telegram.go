package notifiers

import (
	"context"
	"encoding/json"
	"fmt"
	"html"
	"io"
	"net/http"
	"strings"
	"time"

	"github.com/crypto-risk/alerting-service/internal/models"
)

type TelegramNotifier struct {
	BaseNotifier
	botToken string
	chatID   string
	baseURL  string
	client   *http.Client
}

func NewTelegramNotifier(config models.TelegramConfig) *TelegramNotifier {
	base := NewBaseNotifier("telegram", config.Enabled, []string{"warning", "critical"})
	return &TelegramNotifier{
		BaseNotifier: base,
		botToken:     config.BotToken,
		chatID:       config.ChatID,
		baseURL:      "https://api.telegram.org",
		client:       &http.Client{Timeout: 10 * time.Second},
	}
}

func (t *TelegramNotifier) Send(ctx context.Context, alert models.Alert) error {
	if !t.ShouldDeliver(alert.Severity) {
		return nil
	}
	if t.botToken == "" || t.chatID == "" {
		return fmt.Errorf("telegram bot token or chat ID not configured")
	}

	// Format message
	message := t.formatMessage(alert)

	// Send via Telegram Bot API
	url := fmt.Sprintf("%s/bot%s/sendMessage", strings.TrimRight(t.baseURL, "/"), t.botToken)
	payload := map[string]interface{}{
		"chat_id":    t.chatID,
		"text":       message,
		"parse_mode": "HTML",
	}

	data, err := json.Marshal(payload)
	if err != nil {
		return fmt.Errorf("failed to marshal telegram message: %w", err)
	}

	req, err := http.NewRequestWithContext(ctx, "POST", url, strings.NewReader(string(data)))
	if err != nil {
		return fmt.Errorf("failed to create request: %w", err)
	}
	req.Header.Set("Content-Type", "application/json")

	resp, err := t.client.Do(req)
	if err != nil {
		return fmt.Errorf("failed to send telegram message: %w", err)
	}
	defer func() {
		_, _ = io.Copy(io.Discard, io.LimitReader(resp.Body, 4096))
		resp.Body.Close()
	}()

	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("telegram returned status %d", resp.StatusCode)
	}

	return nil
}

func (t *TelegramNotifier) formatMessage(alert models.Alert) string {
	emoji := "ℹ️"
	switch alert.Severity {
	case "warning":
		emoji = "⚠️"
	case "critical":
		emoji = "🚨"
	}

	var sb strings.Builder
	sb.WriteString(fmt.Sprintf("%s <b>CryptoRisk Alert</b>\n\n", emoji))
	sb.WriteString(fmt.Sprintf("<b>Rule:</b> %s\n", html.EscapeString(alert.Rule)))
	sb.WriteString(fmt.Sprintf("<b>Severity:</b> %s\n", html.EscapeString(strings.ToUpper(alert.Severity))))
	sb.WriteString(fmt.Sprintf("<b>Time:</b> %s\n\n", html.EscapeString(alert.Timestamp.Format(time.RFC3339))))
	sb.WriteString(fmt.Sprintf("%s\n\n", html.EscapeString(alert.Message)))
	sb.WriteString("<b>Signal Details:</b>\n")
	sb.WriteString(fmt.Sprintf("• Curve: <code>%s</code>\n", html.EscapeString(alert.Signal.Curve)))
	sb.WriteString(fmt.Sprintf("• Break Prob (1Y): <code>%.4f</code>\n", alert.Signal.BreakProb1Y))
	sb.WriteString(fmt.Sprintf("• Break Prob (5Y): <code>%.4f</code>\n", alert.Signal.BreakProb5Y))
	sb.WriteString(fmt.Sprintf("• Expected Constant: <code>%.2f</code>\n", alert.Signal.ExpectedConstant))
	sb.WriteString(fmt.Sprintf("• Confidence: <code>%.2f</code>\n", alert.Signal.Confidence))
	sb.WriteString(fmt.Sprintf("• Model: <code>%s</code>\n", html.EscapeString(alert.Signal.ModelVersion)))

	if len(alert.Signal.EvidenceIDs) > 0 {
		sb.WriteString("• Evidence IDs:\n")
		for _, id := range alert.Signal.EvidenceIDs {
			if len(id) > 8 {
				id = id[:8]
			}
			sb.WriteString(fmt.Sprintf("  - <code>%s</code>\n", html.EscapeString(id)))
		}
	}

	return sb.String()
}