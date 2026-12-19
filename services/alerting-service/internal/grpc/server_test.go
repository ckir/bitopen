package grpc

import (
	"context"
	"io"
	"log/slog"
	"strconv"
	"sync"
	"testing"
	"time"

	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"

	"github.com/crypto-risk/alerting-service/internal/models"
	"github.com/crypto-risk/alerting-service/internal/rules"
	"github.com/crypto-risk/alerting-service/internal/store"
	cryptoriskv1 "github.com/crypto-risk/proto/crypto_risk/v1"
)

type memRuleStore struct {
	mu    sync.Mutex
	order []string
	rules map[string]*cryptoriskv1.AlertRule
}

func newMemRuleStore() *memRuleStore {
	return &memRuleStore{
		rules: make(map[string]*cryptoriskv1.AlertRule),
	}
}

func (m *memRuleStore) CreateRule(_ context.Context, rule *cryptoriskv1.AlertRule) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.rules[rule.RuleId] = rule
	m.order = append(m.order, rule.RuleId)
	return nil
}

func (m *memRuleStore) GetRule(_ context.Context, ruleID string) (*cryptoriskv1.AlertRule, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	r, ok := m.rules[ruleID]
	if !ok {
		return nil, store.ErrRuleNotFound
	}
	return r, nil
}

func (m *memRuleStore) ListRules(_ context.Context, curve cryptoriskv1.Curve, enabledOnly bool, pageSize int32, pageToken string) ([]*cryptoriskv1.AlertRule, string, error) {
	m.mu.Lock()
	defer m.mu.Unlock()

	if pageSize <= 0 {
		pageSize = 50
	}
	offset := 0
	if pageToken != "" {
		var err error
		offset, err = strconv.Atoi(pageToken)
		if err != nil || offset < 0 {
			return nil, "", status.Error(codes.InvalidArgument, "invalid page_token")
		}
	}

	var filtered []*cryptoriskv1.AlertRule
	for _, id := range m.order {
		r := m.rules[id]
		if curve != cryptoriskv1.Curve_CURVE_UNSPECIFIED && r.Curve != curve {
			continue
		}
		if enabledOnly && !r.Enabled {
			continue
		}
		filtered = append(filtered, r)
	}

	if offset >= len(filtered) {
		return nil, "", nil
	}
	end := offset + int(pageSize)
	var nextToken string
	if end < len(filtered) {
		nextToken = strconv.Itoa(end)
	} else {
		end = len(filtered)
	}
	return filtered[offset:end], nextToken, nil
}

func (m *memRuleStore) DeleteRule(_ context.Context, ruleID string) (string, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	r, ok := m.rules[ruleID]
	if !ok {
		return "", store.ErrRuleNotFound
	}
	delete(m.rules, ruleID)
	for i, id := range m.order {
		if id == ruleID {
			m.order = append(m.order[:i], m.order[i+1:]...)
			break
		}
	}
	return r.Name, nil
}

func newTestServer(t *testing.T) (*Server, *rules.RuleEngine) {
	t.Helper()
	engine, err := rules.NewRuleEngine(nil)
	require.NoError(t, err)
	logger := slog.New(slog.NewTextHandler(io.Discard, nil))
	srv := NewServer(engine, newMemRuleStore(), logger)
	return srv, engine
}

func TestCreateRule_ValidAndImmediateEffect(t *testing.T) {
	srv, engine := newTestServer(t)
	ctx := context.Background()

	resp, err := srv.CreateRule(ctx, &cryptoriskv1.CreateRuleRequest{
		Name:         "high_1y_risk",
		Threshold_1Y: 0.25,
		Severity:     "critical",
		Enabled:      true,
	})
	require.NoError(t, err)
	require.NotNil(t, resp.GetRule())
	assert.Equal(t, "high_1y_risk", resp.GetRule().GetName())
	assert.NotEmpty(t, resp.GetRule().GetRuleId())

	// Takes effect immediately on the next signal without restart
	alerts := engine.Evaluate(models.Signal{
		SignalID:    "sig-1",
		Timestamp:   time.Now(),
		Curve:       "secp256k1",
		BreakProb1Y: 0.30,
	})
	require.Len(t, alerts, 1)
	assert.Equal(t, "high_1y_risk", alerts[0].Rule)
}

func TestCreateRule_InvalidArgument(t *testing.T) {
	srv, _ := newTestServer(t)
	ctx := context.Background()

	_, err := srv.CreateRule(ctx, &cryptoriskv1.CreateRuleRequest{
		Name:         "",
		Threshold_1Y: 0.5,
	})
	require.Error(t, err)
	assert.Equal(t, codes.InvalidArgument, status.Code(err))
}

func TestListRules_Pagination(t *testing.T) {
	srv, _ := newTestServer(t)
	ctx := context.Background()

	for _, name := range []string{"r1", "r2", "r3"} {
		_, err := srv.CreateRule(ctx, &cryptoriskv1.CreateRuleRequest{
			Name:         name,
			Threshold_1Y: 0.2,
			Enabled:      true,
		})
		require.NoError(t, err)
	}

	page1, err := srv.ListRules(ctx, &cryptoriskv1.ListRulesRequest{
		PageSize: 2,
	})
	require.NoError(t, err)
	assert.Len(t, page1.GetRules(), 2)
	assert.NotEmpty(t, page1.GetNextPageToken())

	page2, err := srv.ListRules(ctx, &cryptoriskv1.ListRulesRequest{
		PageSize:  2,
		PageToken: page1.GetNextPageToken(),
	})
	require.NoError(t, err)
	assert.Len(t, page2.GetRules(), 1)
	assert.Empty(t, page2.GetNextPageToken())
}

func TestDeleteRule(t *testing.T) {
	srv, engine := newTestServer(t)
	ctx := context.Background()

	created, err := srv.CreateRule(ctx, &cryptoriskv1.CreateRuleRequest{
		Name:         "to_delete",
		Threshold_1Y: 0.1,
		Enabled:      true,
	})
	require.NoError(t, err)
	ruleID := created.GetRule().GetRuleId()

	_, err = srv.DeleteRule(ctx, &cryptoriskv1.DeleteRuleRequest{RuleId: ruleID})
	require.NoError(t, err)

	// Removed from engine
	alerts := engine.Evaluate(models.Signal{
		SignalID:    "sig-2",
		Timestamp:   time.Now(),
		Curve:       "secp256k1",
		BreakProb1Y: 0.9,
	})
	assert.Empty(t, alerts)

	// Removed from store
	_, err = srv.GetRule(ctx, &cryptoriskv1.GetRuleRequest{RuleId: ruleID})
	require.Error(t, err)
	assert.Equal(t, codes.NotFound, status.Code(err))
}
