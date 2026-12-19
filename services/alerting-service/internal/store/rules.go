package store

import (
	"context"
	"errors"
	"fmt"
	"strconv"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"google.golang.org/protobuf/types/known/timestamppb"

	cryptoriskv1 "github.com/crypto-risk/proto/crypto_risk/v1"
)

// ErrRuleNotFound is returned when a requested alert rule does not exist.
var ErrRuleNotFound = errors.New("alert rule not found")

// RuleStore persists alert rules to PostgreSQL.
type RuleStore struct {
	pool *pgxpool.Pool
}

// NewRuleStore creates a new RuleStore connected to databaseURL.
func NewRuleStore(ctx context.Context, databaseURL string) (*RuleStore, error) {
	pool, err := pgxpool.New(ctx, databaseURL)
	if err != nil {
		return nil, fmt.Errorf("create pgx pool: %w", err)
	}
	if err := pool.Ping(ctx); err != nil {
		pool.Close()
		return nil, fmt.Errorf("ping database: %w", err)
	}
	return &RuleStore{pool: pool}, nil
}

// CreateRule inserts a new alert rule into the alert_rules table.
func (s *RuleStore) CreateRule(ctx context.Context, rule *cryptoriskv1.AlertRule) error {
	if s == nil || s.pool == nil {
		return nil
	}

	createdAt := time.Now().UTC()
	if rule.GetCreatedAt() != nil {
		createdAt = rule.GetCreatedAt().AsTime()
	}

	const query = `
		INSERT INTO alert_rules (rule_id, name, curve, threshold_1y, threshold_5y, severity, enabled, created_at)
		VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
	`
	_, err := s.pool.Exec(ctx, query,
		rule.GetRuleId(),
		rule.GetName(),
		int32(rule.GetCurve()),
		rule.GetThreshold_1Y(),
		rule.GetThreshold_5Y(),
		rule.GetSeverity(),
		rule.GetEnabled(),
		createdAt,
	)
	if err != nil {
		return fmt.Errorf("insert alert rule %s: %w", rule.GetRuleId(), err)
	}
	return nil
}

// GetRule retrieves an alert rule by its rule_id.
func (s *RuleStore) GetRule(ctx context.Context, ruleID string) (*cryptoriskv1.AlertRule, error) {
	if s == nil || s.pool == nil {
		return nil, ErrRuleNotFound
	}

	const query = `
		SELECT rule_id, name, curve, threshold_1y, threshold_5y, severity, enabled, created_at
		FROM alert_rules
		WHERE rule_id = $1
	`
	var (
		r         cryptoriskv1.AlertRule
		curveInt  int32
		createdAt time.Time
	)
	err := s.pool.QueryRow(ctx, query, ruleID).Scan(
		&r.RuleId,
		&r.Name,
		&curveInt,
		&r.Threshold_1Y,
		&r.Threshold_5Y,
		&r.Severity,
		&r.Enabled,
		&createdAt,
	)
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, ErrRuleNotFound
		}
		return nil, fmt.Errorf("query alert rule %s: %w", ruleID, err)
	}
	r.Curve = cryptoriskv1.Curve(curveInt)
	r.CreatedAt = timestamppb.New(createdAt)
	return &r, nil
}

// ListRules returns paginated alert rules filtered by curve and enabled status.
func (s *RuleStore) ListRules(ctx context.Context, curve cryptoriskv1.Curve, enabledOnly bool, pageSize int32, pageToken string) ([]*cryptoriskv1.AlertRule, string, error) {
	if s == nil || s.pool == nil {
		return nil, "", nil
	}

	if pageSize <= 0 {
		pageSize = 50
	}
	if pageSize > 100 {
		pageSize = 100
	}

	offset := 0
	if pageToken != "" {
		parsed, err := strconv.Atoi(pageToken)
		if err != nil || parsed < 0 {
			return nil, "", fmt.Errorf("invalid page_token %q", pageToken)
		}
		offset = parsed
	}

	const query = `
		SELECT rule_id, name, curve, threshold_1y, threshold_5y, severity, enabled, created_at
		FROM alert_rules
		WHERE ($1 = 0 OR curve = $1)
		  AND ($2 = false OR enabled = true)
		ORDER BY created_at DESC, rule_id ASC
		LIMIT $3 OFFSET $4
	`
	rows, err := s.pool.Query(ctx, query, int32(curve), enabledOnly, pageSize+1, offset)
	if err != nil {
		return nil, "", fmt.Errorf("list alert rules: %w", err)
	}
	defer rows.Close()

	var result []*cryptoriskv1.AlertRule
	for rows.Next() {
		var (
			r         cryptoriskv1.AlertRule
			curveInt  int32
			createdAt time.Time
		)
		if err := rows.Scan(
			&r.RuleId,
			&r.Name,
			&curveInt,
			&r.Threshold_1Y,
			&r.Threshold_5Y,
			&r.Severity,
			&r.Enabled,
			&createdAt,
		); err != nil {
			return nil, "", fmt.Errorf("scan alert rule: %w", err)
		}
		r.Curve = cryptoriskv1.Curve(curveInt)
		r.CreatedAt = timestamppb.New(createdAt)
		result = append(result, &r)
	}
	if err := rows.Err(); err != nil {
		return nil, "", fmt.Errorf("iterate alert rules: %w", err)
	}

	var nextToken string
	if int32(len(result)) > pageSize {
		result = result[:pageSize]
		nextToken = strconv.Itoa(offset + int(pageSize))
	}
	return result, nextToken, nil
}

// DeleteRule removes an alert rule by rule_id and returns its name.
func (s *RuleStore) DeleteRule(ctx context.Context, ruleID string) (string, error) {
	if s == nil || s.pool == nil {
		return "", ErrRuleNotFound
	}

	const query = `
		DELETE FROM alert_rules
		WHERE rule_id = $1
		RETURNING name
	`
	var name string
	err := s.pool.QueryRow(ctx, query, ruleID).Scan(&name)
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return "", ErrRuleNotFound
		}
		return "", fmt.Errorf("delete alert rule %s: %w", ruleID, err)
	}
	return name, nil
}

// Close closes the underlying connection pool.
func (s *RuleStore) Close() {
	if s != nil && s.pool != nil {
		s.pool.Close()
	}
}
