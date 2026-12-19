-- 0002_signals_metadata_posteriors.sql: Add metadata column to signals and curve_posteriors table

ALTER TABLE signals ADD COLUMN IF NOT EXISTS metadata JSONB DEFAULT '{}';

CREATE TABLE IF NOT EXISTS curve_posteriors (
  curve      TEXT PRIMARY KEY,
  log_odds   DOUBLE PRECISION NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
