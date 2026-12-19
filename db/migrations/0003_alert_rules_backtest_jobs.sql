-- 0003_alert_rules_backtest_jobs.sql: Add alert_rules, backtest_results job columns, and least-privilege roles

CREATE TABLE IF NOT EXISTS alert_rules (
  rule_id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
  name             TEXT UNIQUE NOT NULL,
  condition        TEXT NOT NULL,
  severity         TEXT NOT NULL,
  cooldown_seconds INTEGER NOT NULL DEFAULT 3600,
  created_by       TEXT NOT NULL,
  created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE backtest_results
  ADD COLUMN IF NOT EXISTS job_id UUID UNIQUE,
  ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'SUCCEEDED',
  ADD COLUMN IF NOT EXISTS created_by TEXT;

-- Least-privilege application role (read/write on tables and sequences)
DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'crypto_risk_app') THEN
    CREATE ROLE crypto_risk_app NOLOGIN;
  END IF;
END
$$;

GRANT USAGE ON SCHEMA public TO crypto_risk_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO crypto_risk_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO crypto_risk_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO crypto_risk_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO crypto_risk_app;

-- Least-privilege research role (read-only)
DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'crypto_risk_research') THEN
    CREATE ROLE crypto_risk_research NOLOGIN;
  END IF;
END
$$;

ALTER ROLE crypto_risk_research SET default_transaction_read_only = on;
GRANT USAGE ON SCHEMA public TO crypto_risk_research;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO crypto_risk_research;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
  GRANT SELECT ON TABLES TO crypto_risk_research;
