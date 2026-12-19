package rules

import (
	"testing"
	"time"

	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"

	"github.com/crypto-risk/alerting-service/internal/models"
)

func TestRuleEngine_EvaluatesThresholds(t *testing.T) {
	engine, err := NewRuleEngine([]models.Rule{
		{Name: "high_break_prob_1y", Condition: `signal.break_prob_1y > 0.5`, Severity: "critical"},
		{Name: "constant_drop", Condition: `signal.expected_constant < 2.5`, Severity: "warning"},
	})
	require.NoError(t, err)

	signal := models.Signal{
		BreakProb1Y:      0.6,
		ExpectedConstant: 2.0,
		Curve:            "secp256k1",
		Timestamp:        time.Now(),
	}
	alerts := engine.Evaluate(signal)

	require.Len(t, alerts, 2)
	assert.Equal(t, "critical", alerts[0].Severity)
	assert.Equal(t, "warning", alerts[1].Severity)
}

func TestRuleEngine_DeduplicatesAlerts(t *testing.T) {
	engine, err := NewRuleEngine([]models.Rule{
		{Name: "test", Condition: `signal.break_prob_1y > 0.5`, Severity: "critical", Cooldown: 1 * time.Hour},
	})
	require.NoError(t, err)

	signal := models.Signal{BreakProb1Y: 0.6, Curve: "secp256k1", Timestamp: time.Now()}
	engine.Evaluate(signal)
	alerts := engine.Evaluate(signal) // same signal within cooldown

	assert.Len(t, alerts, 0) // deduplicated
}

func TestRuleEngine_DifferentCurvesIndependent(t *testing.T) {
	engine, err := NewRuleEngine([]models.Rule{
		{Name: "high_break_prob", Condition: `signal.break_prob_1y > 0.5`, Severity: "critical"},
	})
	require.NoError(t, err)

	signal1 := models.Signal{BreakProb1Y: 0.6, Curve: "secp256k1", Timestamp: time.Now()}
	signal2 := models.Signal{BreakProb1Y: 0.6, Curve: "P-256", Timestamp: time.Now()}

	alerts1 := engine.Evaluate(signal1)
	alerts2 := engine.Evaluate(signal2)

	assert.Len(t, alerts1, 1)
	assert.Len(t, alerts2, 1)
}

func TestRuleEngine_RespectsCooldownExpiry(t *testing.T) {
	engine, err := NewRuleEngine([]models.Rule{
		{Name: "test", Condition: `signal.break_prob_1y > 0.5`, Severity: "critical", Cooldown: 100 * time.Millisecond},
	})
	require.NoError(t, err)

	signal := models.Signal{BreakProb1Y: 0.6, Curve: "secp256k1", Timestamp: time.Now()}

	// First evaluation fires
	alerts1 := engine.Evaluate(signal)
	require.Len(t, alerts1, 1)

	// Second immediately after - deduplicated
	alerts2 := engine.Evaluate(signal)
	assert.Len(t, alerts2, 0)

	// Wait for cooldown to expire
	time.Sleep(150 * time.Millisecond)

	// Third evaluation after cooldown - fires again
	alerts3 := engine.Evaluate(signal)
	assert.Len(t, alerts3, 1)
}

func TestRuleEngine_InvalidConditionGraceful(t *testing.T) {
	engine, err := NewRuleEngine([]models.Rule{
		{Name: "invalid", Condition: `signal.nonexistent_field > 0.5`, Severity: "critical"},
	})
	require.NoError(t, err)

	signal := models.Signal{BreakProb1Y: 0.6, Curve: "secp256k1", Timestamp: time.Now()}
	alerts := engine.Evaluate(signal)

	// Should not panic, just skip invalid rule
	assert.Len(t, alerts, 0)
}

func TestRuleEngine_DefaultRules(t *testing.T) {
	rules := DefaultRules()
	require.NotEmpty(t, rules)

	engine, err := NewRuleEngine(rules)
	require.NoError(t, err)

	// Test critical threshold
	signal := models.Signal{
		BreakProb1Y:      0.6,
		BreakProb5Y:      0.4,
		ExpectedConstant: 1.5,
		Confidence:       0.8,
		Curve:            "secp256k1",
		Timestamp:        time.Now(),
	}
	alerts := engine.Evaluate(signal)

	// Should trigger critical_break_prob_1y, critical_break_prob_5y, constant_drop_critical
	require.GreaterOrEqual(t, len(alerts), 3)
	
	severities := make(map[string]int)
	for _, a := range alerts {
		severities[a.Severity]++
	}
	assert.GreaterOrEqual(t, severities["critical"], 2)
	assert.GreaterOrEqual(t, severities["warning"], 1)
}