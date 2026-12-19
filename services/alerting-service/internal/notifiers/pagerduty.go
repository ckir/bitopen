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

type PagerDutyNotifier struct {
	BaseNotifier
	integrationKey string
	eventsURL      string
	client         *http.Client
}

func NewPagerDutyNotifier(config models.PagerDutyConfig) *PagerDutyNotifier {
	base := NewBaseNotifier("pagerduty", config.Enabled, []string{"critical"})
	return &PagerDutyNotifier{
		BaseNotifier:   base,
		integrationKey: config.IntegrationKey,
		eventsURL:      "https://events.pagerduty.com/v2/enqueue",
		client:         &http.Client{Timeout: 10 * time.Second},
	}
}

func (p *PagerDutyNotifier) Send(ctx context.Context, alert models.Alert) error {
	if !p.ShouldDeliver(alert.Severity) {
		return nil
	}
	if p.integrationKey == "" {
		return fmt.Errorf("pagerduty integration key not configured")
	}

	// Map severity to PagerDuty severity
	severity := "info"
	switch alert.Severity {
	case "critical":
		severity = "critical"
	case "warning":
		severity = "warning"
	default:
		severity = "info"
	}

	// Build PagerDuty event
	event := map[string]interface{}{
		"routing_key": p.integrationKey,
		"event_action": "trigger",
		"payload": map[string]interface{}{
			"summary":       fmt.Sprintf("[%s] %s", alert.Severity, alert.Rule),
			"source":        "crypto-risk-alerting",
			"severity":      severity,
			"timestamp":     alert.Timestamp.Format(time.RFC3339),
			"component":     "alerting-service",
			"group":         "cryptographic-risk",
			"class":         alert.Rule,
			"custom_details": map[string]interface{}{
				"curve":               alert.Signal.Curve,
				"break_prob_1y":       alert.Signal.BreakProb1Y,
				"break_prob_5y":       alert.Signal.BreakProb5Y,
				"expected_constant":   alert.Signal.ExpectedConstant,
				"confidence":          alert.Signal.Confidence,
				"model_version":       alert.Signal.ModelVersion,
				"evidence_ids":        alert.Signal.EvidenceIDs,
				"message":             alert.Message,
			},
		},
	}

	payload, err := json.Marshal(event)
	if err != nil {
		return fmt.Errorf("failed to marshal pagerduty event: %w", err)
	}

	req, err := http.NewRequestWithContext(ctx, "POST", p.eventsURL, bytes.NewBuffer(payload))
	if err != nil {
		return fmt.Errorf("failed to create request: %w", err)
	}
	req.Header.Set("Content-Type", "application/json")

	resp, err := p.client.Do(req)
	if err != nil {
		return fmt.Errorf("failed to send pagerduty event: %w", err)
	}
	defer func() {
		_, _ = io.Copy(io.Discard, io.LimitReader(resp.Body, 4096))
		resp.Body.Close()
	}()

	if resp.StatusCode != http.StatusAccepted && resp.StatusCode != http.StatusOK {
		return fmt.Errorf("pagerduty returned status %d", resp.StatusCode)
	}

	return nil
}