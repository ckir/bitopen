package rules

import (
	"fmt"
	"sync"
	"time"

	"github.com/google/cel-go/cel"
	"github.com/google/cel-go/common/types"

	"github.com/crypto-risk/alerting-service/internal/models"
)

type RuleEngine struct {
	rules    []models.Rule
	env      *cel.Env
	lastFire map[string]time.Time
	mu       sync.RWMutex
}

func NewRuleEngine(rules []models.Rule) (*RuleEngine, error) {
	// Define the Signal variable as a map type
	env, err := cel.NewEnv(
		cel.Variable("signal", cel.MapType(cel.StringType, cel.DynType)),
	)
	if err != nil {
		return nil, fmt.Errorf("failed to create CEL env: %w", err)
	}

	return &RuleEngine{
		rules:    rules,
		env:      env,
		lastFire: make(map[string]time.Time),
	}, nil
}

func (e *RuleEngine) Evaluate(signal models.Signal) []models.Alert {
	e.mu.Lock()
	defer e.mu.Unlock()

	var alerts []models.Alert
	now := time.Now()

	for _, rule := range e.rules {
		if e.inCooldownLocked(rule.Name, now) {
			continue
		}

		// Compile and evaluate the condition
		ast, issues := e.env.Compile(rule.Condition)
		if issues != nil && issues.Err() != nil {
			// Skip invalid conditions silently
			continue
		}

		prg, err := e.env.Program(ast)
		if err != nil {
			continue
		}

		// Convert signal to map with snake_case keys matching CEL expression
		signalMap := map[string]interface{}{
			"signal_id":          signal.SignalID,
			"timestamp":          signal.Timestamp.Unix(),
			"curve":              signal.Curve,
			"break_prob_1y":      signal.BreakProb1Y,
			"break_prob_5y":      signal.BreakProb5Y,
			"expected_constant":  signal.ExpectedConstant,
			"confidence":         signal.Confidence,
			"evidence_ids":       signal.EvidenceIDs,
			"model_version":      signal.ModelVersion,
		}

		out, _, err := prg.Eval(map[string]interface{}{"signal": signalMap})
		if err != nil {
			continue
		}

		// Check if result is true
		if out.Value() == true || out.Value() == types.True {
			alert := models.Alert{
				ID:        fmt.Sprintf("%s-%d", rule.Name, now.UnixMilli()),
				Rule:      rule.Name,
				Signal:    signal,
				Severity:  rule.Severity,
				Timestamp: now,
				Message:   fmt.Sprintf("Rule '%s' triggered: %s", rule.Name, rule.Condition),
			}
			alerts = append(alerts, alert)
			e.lastFire[rule.Name] = now
		}
	}

	return alerts
}

func (e *RuleEngine) inCooldownLocked(ruleName string, now time.Time) bool {
	last, ok := e.lastFire[ruleName]
	if !ok {
		return false
	}

	for _, r := range e.rules {
		if r.Name == ruleName {
			return now.Sub(last) < r.Cooldown
		}
	}
	return false
}

func (e *RuleEngine) GetRules() []models.Rule {
	return e.rules
}

func (e *RuleEngine) AddRule(rule models.Rule) {
	e.mu.Lock()
	defer e.mu.Unlock()
	e.rules = append(e.rules, rule)
}

func (e *RuleEngine) RemoveRule(name string) {
	e.mu.Lock()
	defer e.mu.Unlock()
	for i, r := range e.rules {
		if r.Name == name {
			e.rules = append(e.rules[:i], e.rules[i+1:]...)
			delete(e.lastFire, name)
			break
		}
	}
}

// DefaultRules returns the default set of alerting rules
func DefaultRules() []models.Rule {
	return []models.Rule{
		{
			Name:      "critical_break_prob_1y",
			Condition: `signal.break_prob_1y > 0.5`,
			Severity:  "critical",
			Cooldown:  1 * time.Hour,
		},
		{
			Name:      "high_break_prob_1y",
			Condition: `signal.break_prob_1y > 0.1`,
			Severity:  "warning",
			Cooldown:  30 * time.Minute,
		},
		{
			Name:      "critical_break_prob_5y",
			Condition: `signal.break_prob_5y > 0.3`,
			Severity:  "critical",
			Cooldown:  1 * time.Hour,
		},
		{
			Name:      "high_break_prob_5y",
			Condition: `signal.break_prob_5y > 0.1`,
			Severity:  "warning",
			Cooldown:  30 * time.Minute,
		},
		{
			Name:      "constant_drop_critical",
			Condition: `signal.expected_constant < 2.0`,
			Severity:  "critical",
			Cooldown:  1 * time.Hour,
		},
		{
			Name:      "constant_drop_warning",
			Condition: `signal.expected_constant < 2.5`,
			Severity:  "warning",
			Cooldown:  30 * time.Minute,
		},
		{
			Name:      "low_confidence_high_risk",
			Condition: `signal.confidence < 0.3 && signal.break_prob_1y > 0.05`,
			Severity:  "warning",
			Cooldown:  1 * time.Hour,
		},
		{
			Name:      "new_model_version",
			Condition: `signal.model_version != "heuristic-v1"`,
			Severity:  "info",
			Cooldown:  24 * time.Hour,
		},
	}
}