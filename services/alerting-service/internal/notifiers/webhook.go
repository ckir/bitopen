package notifiers

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"time"

	"github.com/crypto-risk/alerting-service/internal/models"
)

type WebhookNotifier struct {
	BaseNotifier
	url     string
	headers map[string]string
	client  *http.Client
}

func NewWebhookNotifier(config models.WebhookConfig) *WebhookNotifier {
	base := NewBaseNotifier("webhook", config.Enabled, []string{"info", "warning", "critical"})
	return &WebhookNotifier{
		BaseNotifier: base,
		url:          config.URL,
		headers:      config.Headers,
		client:       newSafeHTTPClient(),
	}
}

func (w *WebhookNotifier) Send(ctx context.Context, alert models.Alert) error {
	if !w.ShouldDeliver(alert.Severity) {
		return nil
	}
	if w.url == "" {
		return fmt.Errorf("webhook URL not configured")
	}

	// Build payload
	payload := map[string]interface{}{
		"id":         alert.ID,
		"rule":       alert.Rule,
		"severity":   alert.Severity,
		"timestamp":  alert.Timestamp.Format(time.RFC3339),
		"message":    alert.Message,
		"signal": map[string]interface{}{
			"signal_id":          alert.Signal.SignalID,
			"curve":              alert.Signal.Curve,
			"break_prob_1y":      alert.Signal.BreakProb1Y,
			"break_prob_5y":      alert.Signal.BreakProb5Y,
			"expected_constant":  alert.Signal.ExpectedConstant,
			"confidence":         alert.Signal.Confidence,
			"evidence_ids":       alert.Signal.EvidenceIDs,
			"model_version":      alert.Signal.ModelVersion,
		},
	}

	data, err := json.Marshal(payload)
	if err != nil {
		return fmt.Errorf("failed to marshal webhook payload: %w", err)
	}

	req, err := http.NewRequestWithContext(ctx, "POST", w.url, bytes.NewBuffer(data))
	if err != nil {
		return fmt.Errorf("failed to create request: %w", err)
	}
	req.Header.Set("Content-Type", "application/json")
	for k, v := range w.headers {
		req.Header.Set(k, v)
	}

	resp, err := w.client.Do(req)
	if err != nil {
		return fmt.Errorf("failed to send webhook: %w", err)
	}
	defer func() {
		_, _ = io.Copy(io.Discard, io.LimitReader(resp.Body, 4096))
		resp.Body.Close()
	}()

	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return fmt.Errorf("webhook returned status %d", resp.StatusCode)
	}

	return nil
}