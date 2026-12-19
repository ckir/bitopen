package rules

import (
	"fmt"
	"slices"
	"strings"
	"sync"
	"time"

	"github.com/google/cel-go/cel"
	"github.com/google/cel-go/common/types"

	"github.com/crypto-risk/alerting-service/internal/models"
)

type RuleEngine struct {
	rules    []models.Rule
	programs map[string]cel.Program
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

	e := &RuleEngine{
		rules:    make([]models.Rule, 0, len(rules)),
		programs: make(map[string]cel.Program, len(rules)),
		env:      env,
		lastFire: make(map[string]time.Time),
	}

	for _, r := range rules {
		if err := e.AddRule(r); err != nil {
			return nil, err
		}
	}

	return e, nil
}

func (e *RuleEngine) compileRule(rule models.Rule) (cel.Program, error) {
	ast, issues := e.env.Compile(rule.Condition)
	if issues != nil && issues.Err() != nil {
		return nil, fmt.Errorf("invalid CEL condition for rule %q: %w", rule.Name, issues.Err())
	}

	prg, err := e.env.Program(ast, cel.CostLimit(1000))
	if err != nil {
		return nil, fmt.Errorf("failed to create CEL program for rule %q: %w", rule.Name, err)
	}

	return prg, nil
}

func (e *RuleEngine) Evaluate(signal models.Signal) []models.Alert {
	e.mu.Lock()
	defer e.mu.Unlock()

	var alerts []models.Alert
	now := time.Now()

	// Convert signal to map with snake_case keys matching CEL expression
	signalMap := map[string]interface{}{
		"signal_id":     signal.SignalID,
		"timestamp":     signal.Timestamp.Unix(),
		"curve":         signal.Curve,
		"break_prob_1y": signal.BreakProb1Y,
		"break_prob_5y": signal.BreakProb5Y,
		"confidence":    signal.Confidence,
		"evidence_ids":  signal.EvidenceIDs,
		"model_version": signal.ModelVersion,
	}
	if signal.ExpectedConstant != 0 {
		signalMap["expected_constant"] = signal.ExpectedConstant
	}

	for _, rule := range e.rules {
		cooldownKey := rule.Name + ":" + signal.Curve
		if e.inCooldownLocked(cooldownKey, rule.Cooldown, now) {
			continue
		}

		prg, ok := e.programs[rule.Name]
		if !ok {
			continue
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
			e.lastFire[cooldownKey] = now
		}
	}

	return alerts
}

func (e *RuleEngine) inCooldownLocked(cooldownKey string, cooldown time.Duration, now time.Time) bool {
	last, ok := e.lastFire[cooldownKey]
	if !ok {
		return false
	}
	return now.Sub(last) < cooldown
}

func (e *RuleEngine) GetRules() []models.Rule {
	e.mu.RLock()
	defer e.mu.RUnlock()
	return slices.Clone(e.rules)
}

func (e *RuleEngine) AddRule(rule models.Rule) error {
	prg, err := e.compileRule(rule)
	if err != nil {
		return err
	}

	e.mu.Lock()
	defer e.mu.Unlock()
	e.rules = append(e.rules, rule)
	e.programs[rule.Name] = prg
	return nil
}

func (e *RuleEngine) RemoveRule(name string) {
	e.mu.Lock()
	defer e.mu.Unlock()
	for i, r := range e.rules {
		if r.Name == name {
			e.rules = append(e.rules[:i], e.rules[i+1:]...)
			delete(e.programs, name)
			prefix := name + ":"
			for k := range e.lastFire {
				if strings.HasPrefix(k, prefix) {
					delete(e.lastFire, k)
				}
			}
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
			Condition: `has(signal.expected_constant) && signal.expected_constant < 2.0`,
			Severity:  "critical",
			Cooldown:  1 * time.Hour,
		},
		{
			Name:      "constant_drop_warning",
			Condition: `has(signal.expected_constant) && signal.expected_constant < 2.5`,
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