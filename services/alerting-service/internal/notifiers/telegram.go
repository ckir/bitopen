package notifiers

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"strings"
	"time"

	"github.com/crypto-risk/alerting-service/internal/models"
)

type TelegramNotifier struct {
	BaseNotifier
	botToken string
	chatID   string
	client   *http.Client
}

func NewTelegramNotifier(config models.TelegramConfig) *TelegramNotifier {
	base := NewBaseNotifier("telegram", config.Enabled, []string{"warning", "critical"})
	return &TelegramNotifier{
		BaseNotifier: base,
		botToken:     config.BotToken,
		chatID:       config.ChatID,
		client:       &http.Client{Timeout: 10 * time.Second},
	}
}

func (t *TelegramNotifier) send(ctx context.Context, alert models.Alert) error {
	if t.botToken == "" || t.chatID == "" {
		return fmt.Errorf("telegram bot token or chat ID not configured")
	}

	// Format message
	message := t.formatMessage(alert)

	// Send via Telegram Bot API
	url := fmt.Sprintf("https://api.telegram.org/bot%s/sendMessage", t.botToken)
	payload := map[string]interface{}{
		"chat_id":    t.chatID,
		"text":       message,
		"parse_mode": "Markdown",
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
	defer resp.Body.Close()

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
	sb.WriteString(fmt.Sprintf("%s *CryptoRisk Alert*\n\n", emoji))
	sb.WriteString(fmt.Sprintf("*Rule:* %s\n", alert.Rule))
	sb.WriteString(fmt.Sprintf("*Severity:* %s\n", strings.ToUpper(alert.Severity)))
	sb.WriteString(fmt.Sprintf("*Time:* %s\n\n", alert.Timestamp.Format(time.RFC3339)))
	sb.WriteString(fmt.Sprintf("%s\n\n", alert.Message))
	sb.WriteString("*Signal Details:*\n")
	sb.WriteString(fmt.Sprintf("• Curve: `%s`\n", alert.Signal.Curve))
	sb.WriteString(fmt.Sprintf("• Break Prob (1Y): `%.4f`\n", alert.Signal.BreakProb1Y))
	sb.WriteString(fmt.Sprintf("• Break Prob (5Y): `%.4f`\n", alert.Signal.BreakProb5Y))
	sb.WriteString(fmt.Sprintf("• Expected Constant: `%.2f`\n", alert.Signal.ExpectedConstant))
	sb.WriteString(fmt.Sprintf("• Confidence: `%.2f`\n", alert.Signal.Confidence))
	sb.WriteString(fmt.Sprintf("• Model: `%s`\n", alert.Signal.ModelVersion))
	
	if len(alert.Signal.EvidenceIDs) > 0 {
		sb.WriteString("• Evidence IDs:\n")
		for _, id := range alert.Signal.EvidenceIDs {
			sb.WriteString(fmt.Sprintf("  - `%s`\n", id[:8]))
		}
	}

	return sb.String()
}