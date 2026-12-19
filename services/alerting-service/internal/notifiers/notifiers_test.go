package notifiers

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
	"time"

	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"

	"github.com/crypto-risk/alerting-service/internal/models"
)

func sampleAlert(severity string) models.Alert {
	return models.Alert{
		ID:        "alert-1",
		Rule:      "critical_break_prob_1y",
		Severity:  severity,
		Timestamp: time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC),
		Message:   "Break probability exceeded <threshold> & 0.5",
		Signal: models.Signal{
			SignalID:         "sig-123",
			Curve:            "secp256k1",
			BreakProb1Y:      0.75,
			BreakProb5Y:      0.90,
			ExpectedConstant: 1.5,
			Confidence:       0.95,
			EvidenceIDs:      []string{"short", "1234567890abcdef"},
			ModelVersion:     "v1.0",
		},
	}
}

func TestSlackNotifier_Send(t *testing.T) {
	var called atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		called.Add(1)
		body, err := io.ReadAll(r.Body)
		require.NoError(t, err)
		assert.Contains(t, string(body), "secp256k1")
		assert.Contains(t, string(body), "short, 12345678")
		w.WriteHeader(http.StatusOK)
	}))
	defer srv.Close()

	n := NewSlackNotifier(models.SlackConfig{
		Enabled:    true,
		WebhookURL: srv.URL,
		Channel:    "#alerts",
	})
	n.client = srv.Client()

	// Info severity should be filtered out by ShouldDeliver
	err := n.Send(context.Background(), sampleAlert("info"))
	require.NoError(t, err)
	assert.Equal(t, int32(0), called.Load())

	// Critical severity should be delivered
	err = n.Send(context.Background(), sampleAlert("critical"))
	require.NoError(t, err)
	assert.Equal(t, int32(1), called.Load())
}

func TestWebhookNotifier_Send(t *testing.T) {
	var called atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		called.Add(1)
		assert.Equal(t, "Bearer secret", r.Header.Get("Authorization"))
		var payload map[string]interface{}
		require.NoError(t, json.NewDecoder(r.Body).Decode(&payload))
		assert.Equal(t, "critical_break_prob_1y", payload["rule"])
		w.WriteHeader(http.StatusOK)
	}))
	defer srv.Close()

	n := NewWebhookNotifier(models.WebhookConfig{
		Enabled: true,
		URL:     srv.URL,
		Headers: map[string]string{"Authorization": "Bearer secret"},
	})
	n.client = srv.Client()

	err := n.Send(context.Background(), sampleAlert("info"))
	require.NoError(t, err)
	assert.Equal(t, int32(1), called.Load())
}

func TestTelegramNotifier_Send_HTML(t *testing.T) {
	var called atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		called.Add(1)
		var payload map[string]interface{}
		require.NoError(t, json.NewDecoder(r.Body).Decode(&payload))
		assert.Equal(t, "HTML", payload["parse_mode"])
		text, _ := payload["text"].(string)
		assert.Contains(t, text, "&lt;threshold&gt; &amp; 0.5")
		assert.Contains(t, text, "<code>short</code>")
		assert.Contains(t, text, "<code>12345678</code>")
		w.WriteHeader(http.StatusOK)
	}))
	defer srv.Close()

	n := NewTelegramNotifier(models.TelegramConfig{
		Enabled:  true,
		BotToken: "test-token",
		ChatID:   "12345",
	})
	n.baseURL = srv.URL
	n.client = srv.Client()

	err := n.Send(context.Background(), sampleAlert("warning"))
	require.NoError(t, err)
	assert.Equal(t, int32(1), called.Load())
}

func TestPagerDutyNotifier_Send(t *testing.T) {
	var called atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		called.Add(1)
		var payload map[string]interface{}
		require.NoError(t, json.NewDecoder(r.Body).Decode(&payload))
		assert.Equal(t, "trigger", payload["event_action"])
		w.WriteHeader(http.StatusAccepted)
	}))
	defer srv.Close()

	n := NewPagerDutyNotifier(models.PagerDutyConfig{
		Enabled:        true,
		IntegrationKey: "pd-key",
	})
	n.eventsURL = srv.URL
	n.client = srv.Client()

	// Warning should be filtered out (PagerDuty is critical-only)
	err := n.Send(context.Background(), sampleAlert("warning"))
	require.NoError(t, err)
	assert.Equal(t, int32(0), called.Load())

	// Critical should be delivered
	err = n.Send(context.Background(), sampleAlert("critical"))
	require.NoError(t, err)
	assert.Equal(t, int32(1), called.Load())
}

func TestNotifiers_SSRFBlocked(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		t.Fatal("SSRF request should have been blocked before reaching server")
	}))
	defer srv.Close()

	webhook := NewWebhookNotifier(models.WebhookConfig{
		Enabled: true,
		URL:     srv.URL, // 127.0.0.1
	})
	err := webhook.Send(context.Background(), sampleAlert("critical"))
	require.Error(t, err)
	assert.Contains(t, err.Error(), "blocked connection to private/link-local IP")

	slack := NewSlackNotifier(models.SlackConfig{
		Enabled:    true,
		WebhookURL: "http://169.254.169.254/latest/meta-data/",
	})
	err = slack.Send(context.Background(), sampleAlert("critical"))
	require.Error(t, err)
	assert.Contains(t, err.Error(), "blocked connection to private/link-local IP")
}
