package store

import (
	"context"
	"encoding/json"
	"fmt"

	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/crypto-risk/alerting-service/internal/models"
)

// AlertStore persists fired alerts to PostgreSQL/TimescaleDB.
type AlertStore struct {
	pool *pgxpool.Pool
}

// NewAlertStore creates a new AlertStore connected to databaseURL.
func NewAlertStore(ctx context.Context, databaseURL string) (*AlertStore, error) {
	pool, err := pgxpool.New(ctx, databaseURL)
	if err != nil {
		return nil, fmt.Errorf("create pgx pool: %w", err)
	}
	if err := pool.Ping(ctx); err != nil {
		pool.Close()
		return nil, fmt.Errorf("ping database: %w", err)
	}
	return &AlertStore{pool: pool}, nil
}

// SaveAlert inserts a fired alert into the alerts table.
func (s *AlertStore) SaveAlert(ctx context.Context, alert models.Alert) error {
	if s == nil || s.pool == nil {
		return nil
	}

	signalJSON, err := json.Marshal(alert.Signal)
	if err != nil {
		return fmt.Errorf("marshal signal for alert %s: %w", alert.ID, err)
	}

	const query = `
		INSERT INTO alerts (id, rule, severity, signal_id, curve, message, signal_payload, fired_at)
		VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
		ON CONFLICT (id) DO NOTHING
	`
	_, err = s.pool.Exec(ctx, query,
		alert.ID,
		alert.Rule,
		alert.Severity,
		alert.Signal.SignalID,
		alert.Signal.Curve,
		alert.Message,
		signalJSON,
		alert.Timestamp,
	)
	if err != nil {
		return fmt.Errorf("insert alert %s: %w", alert.ID, err)
	}
	return nil
}

// Close closes the underlying connection pool.
func (s *AlertStore) Close() {
	if s != nil && s.pool != nil {
		s.pool.Close()
	}
}
