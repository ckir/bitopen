package notifiers

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"time"

	"github.com/slack-go/slack"

	"github.com/crypto-risk/alerting-service/internal/models"
)

type SlackNotifier struct {
	BaseNotifier
	client    *slack.Client
	webhookURL string
	channel   string
	username  string
	iconEmoji string
}

func NewSlackNotifier(config models.SlackConfig) *SlackNotifier {
	base := NewBaseNotifier("slack", config.Enabled, []string{"warning", "critical"})
	
	var client *slack.Client
	if config.WebhookURL == "" {
		// Use bot token if provided via environment
		// For now, we'll use webhook only
		client = nil
	} else {
		// Webhook doesn't need a client
		client = nil
	}

	return &SlackNotifier{
		BaseNotifier: base,
		client:       client,
		webhookURL:   config.WebhookURL,
		channel:      config.Channel,
		username:     config.Username,
		iconEmoji:    config.IconEmoji,
	}
}

func (s *SlackNotifier) send(ctx context.Context, alert models.Alert) error {
	if s.webhookURL == "" {
		return fmt.Errorf("slack webhook URL not configured")
	}

	// Determine color based on severity
	color := "#36a64f" // green for info
	switch alert.Severity {
	case "warning":
		color = "#ff9900" // orange
	case "critical":
		color = "#ff0000" // red
	}

	// Build attachment
	attachment := slack.Attachment{
		Color: color,
		Title: fmt.Sprintf("[%s] %s", alert.Severity, alert.Rule),
		Text:  alert.Message,
		Fields: []slack.AttachmentField{
			{Title: "Curve", Value: alert.Signal.Curve, Short: true},
			{Title: "Break Prob (1Y)", Value: fmt.Sprintf("%.4f", alert.Signal.BreakProb1Y), Short: true},
			{Title: "Break Prob (5Y)", Value: fmt.Sprintf("%.4f", alert.Signal.BreakProb5Y), Short: true},
			{Title: "Expected Constant", Value: fmt.Sprintf("%.2f", alert.Signal.ExpectedConstant), Short: true},
			{Title: "Confidence", Value: fmt.Sprintf("%.2f", alert.Signal.Confidence), Short: true},
			{Title: "Model Version", Value: alert.Signal.ModelVersion, Short: true},
		},
		Footer: "CryptoRisk Alerting",
	}

	// Add evidence IDs if present
	if len(alert.Signal.EvidenceIDs) > 0 {
		evidenceStr := ""
		for i, id := range alert.Signal.EvidenceIDs {
			if i > 0 {
				evidenceStr += ", "
			}
			evidenceStr += id[:8] // short ID
		}
		attachment.Fields = append(attachment.Fields, slack.AttachmentField{
			Title: "Evidence IDs", Value: evidenceStr, Short: false,
		})
	}

	msg := slack.WebhookMessage{
		Channel:     s.channel,
		Username:    s.username,
		IconEmoji:   s.iconEmoji,
		Attachments: []slack.Attachment{attachment},
	}

	// Send via webhook
	payload, err := json.Marshal(msg)
	if err != nil {
		return fmt.Errorf("failed to marshal slack message: %w", err)
	}

	req, err := http.NewRequestWithContext(ctx, "POST", s.webhookURL, bytes.NewBuffer(payload))
	if err != nil {
		return fmt.Errorf("failed to create request: %w", err)
	}
	req.Header.Set("Content-Type", "application/json")

	client := &http.Client{Timeout: 10 * time.Second}
	resp, err := client.Do(req)
	if err != nil {
		return fmt.Errorf("failed to send slack webhook: %w", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("slack webhook returned status %d", resp.StatusCode)
	}

	return nil
}