package grpc

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"strings"
	"time"

	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/types/known/timestamppb"

	"github.com/crypto-risk/alerting-service/internal/models"
	"github.com/crypto-risk/alerting-service/internal/rules"
	"github.com/crypto-risk/alerting-service/internal/store"
	cryptoriskv1 "github.com/crypto-risk/proto/crypto_risk/v1"
)

// RuleRepository defines the persistence operations required by the gRPC server.
type RuleRepository interface {
	CreateRule(ctx context.Context, rule *cryptoriskv1.AlertRule) error
	GetRule(ctx context.Context, ruleID string) (*cryptoriskv1.AlertRule, error)
	ListRules(ctx context.Context, curve cryptoriskv1.Curve, enabledOnly bool, pageSize int32, pageToken string) ([]*cryptoriskv1.AlertRule, string, error)
	DeleteRule(ctx context.Context, ruleID string) (string, error)
}

// Server implements cryptoriskv1.AlertRuleServiceServer.
type Server struct {
	cryptoriskv1.UnimplementedAlertRuleServiceServer
	ruleEngine *rules.RuleEngine
	store      RuleRepository
	logger     *slog.Logger
}

// NewServer creates a new AlertRuleServiceServer.
func NewServer(ruleEngine *rules.RuleEngine, repo RuleRepository, logger *slog.Logger) *Server {
	if logger == nil {
		logger = slog.Default()
	}
	return &Server{
		ruleEngine: ruleEngine,
		store:      repo,
		logger:     logger,
	}
}

// CreateRule validates the rule's CEL expression via RuleEngine.AddRule, persists it,
// and makes it active immediately on the next signal.
func (s *Server) CreateRule(ctx context.Context, req *cryptoriskv1.CreateRuleRequest) (*cryptoriskv1.CreateRuleResponse, error) {
	if strings.TrimSpace(req.GetName()) == "" {
		return nil, status.Error(codes.InvalidArgument, "rule name is required")
	}

	condition := buildCELCondition(req)
	severity := req.GetSeverity()
	if severity == "" {
		severity = "warning"
	}

	engineRule := models.Rule{
		Name:      req.GetName(),
		Condition: condition,
		Severity:  severity,
		Cooldown:  30 * time.Minute,
	}

	if err := s.ruleEngine.AddRule(engineRule); err != nil {
		return nil, status.Errorf(codes.InvalidArgument, "invalid CEL rule condition: %v", err)
	}

	now := time.Now().UTC()
	alertRule := &cryptoriskv1.AlertRule{
		RuleId:       fmt.Sprintf("rule-%d", now.UnixNano()),
		Name:         req.GetName(),
		Curve:        req.GetCurve(),
		Threshold_1Y: req.GetThreshold_1Y(),
		Threshold_5Y: req.GetThreshold_5Y(),
		Severity:     severity,
		Enabled:      req.GetEnabled(),
		CreatedAt:    timestamppb.New(now),
	}

	if s.store != nil {
		if err := s.store.CreateRule(ctx, alertRule); err != nil {
			s.ruleEngine.RemoveRule(req.GetName())
			return nil, status.Errorf(codes.Internal, "failed to persist rule: %v", err)
		}
	}

	s.logger.Info("Created alert rule", "rule_id", alertRule.RuleId, "name", alertRule.Name)
	return &cryptoriskv1.CreateRuleResponse{Rule: alertRule}, nil
}

// ListRules returns paginated alert rules.
func (s *Server) ListRules(ctx context.Context, req *cryptoriskv1.ListRulesRequest) (*cryptoriskv1.ListRulesResponse, error) {
	if s.store == nil {
		return &cryptoriskv1.ListRulesResponse{}, nil
	}

	rulesList, nextToken, err := s.store.ListRules(ctx, req.GetCurve(), req.GetEnabledOnly(), req.GetPageSize(), req.GetPageToken())
	if err != nil {
		return nil, status.Errorf(codes.InvalidArgument, "failed to list rules: %v", err)
	}

	return &cryptoriskv1.ListRulesResponse{
		Rules:         rulesList,
		NextPageToken: nextToken,
	}, nil
}

// GetRule retrieves a single alert rule by ID.
func (s *Server) GetRule(ctx context.Context, req *cryptoriskv1.GetRuleRequest) (*cryptoriskv1.GetRuleResponse, error) {
	if strings.TrimSpace(req.GetRuleId()) == "" {
		return nil, status.Error(codes.InvalidArgument, "rule_id is required")
	}
	if s.store == nil {
		return nil, status.Error(codes.NotFound, "rule not found")
	}

	rule, err := s.store.GetRule(ctx, req.GetRuleId())
	if err != nil {
		if errors.Is(err, store.ErrRuleNotFound) {
			return nil, status.Errorf(codes.NotFound, "rule %q not found", req.GetRuleId())
		}
		return nil, status.Errorf(codes.Internal, "failed to get rule: %v", err)
	}

	return &cryptoriskv1.GetRuleResponse{Rule: rule}, nil
}

// DeleteRule removes an alert rule from both the store and the RuleEngine.
func (s *Server) DeleteRule(ctx context.Context, req *cryptoriskv1.DeleteRuleRequest) (*cryptoriskv1.DeleteRuleResponse, error) {
	if strings.TrimSpace(req.GetRuleId()) == "" {
		return nil, status.Error(codes.InvalidArgument, "rule_id is required")
	}
	if s.store == nil {
		return nil, status.Error(codes.NotFound, "rule not found")
	}

	name, err := s.store.DeleteRule(ctx, req.GetRuleId())
	if err != nil {
		if errors.Is(err, store.ErrRuleNotFound) {
			return nil, status.Errorf(codes.NotFound, "rule %q not found", req.GetRuleId())
		}
		return nil, status.Errorf(codes.Internal, "failed to delete rule: %v", err)
	}

	s.ruleEngine.RemoveRule(name)
	s.logger.Info("Deleted alert rule", "rule_id", req.GetRuleId(), "name", name)
	return &cryptoriskv1.DeleteRuleResponse{}, nil
}

func buildCELCondition(req *cryptoriskv1.CreateRuleRequest) string {
	var parts []string
	if req.GetThreshold_1Y() > 0 {
		parts = append(parts, fmt.Sprintf("signal.break_prob_1y > %g", req.GetThreshold_1Y()))
	}
	if req.GetThreshold_5Y() > 0 {
		parts = append(parts, fmt.Sprintf("signal.break_prob_5y > %g", req.GetThreshold_5Y()))
	}
	if len(parts) == 0 {
		parts = append(parts, "signal.break_prob_1y > 0.0")
	}

	cond := strings.Join(parts, " || ")
	if req.GetCurve() != cryptoriskv1.Curve_CURVE_UNSPECIFIED {
		cond = fmt.Sprintf("signal.curve == %q && (%s)", req.GetCurve().String(), cond)
	}
	return cond
}
