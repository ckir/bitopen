-- Enable TimescaleDB extension
CREATE EXTENSION IF NOT EXISTS timescaledb CASCADE;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;

-- Cryptanalytic Events Hypertable
CREATE TABLE IF NOT EXISTS cryptanalytic_events (
  event_id        UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
  source          TEXT NOT NULL,
  title           TEXT NOT NULL,
  abstract        TEXT,
  authors         TEXT[],
  url             TEXT UNIQUE NOT NULL,
  published_at    TIMESTAMPTZ NOT NULL,
  ingested_at     TIMESTAMPTZ DEFAULT NOW(),
  curves          TEXT[],
  claim_type      TEXT NOT NULL,
  claimed_constant DOUBLE PRECISION,
  previous_constant DOUBLE PRECISION,
  metadata        JSONB
);
SELECT create_hypertable('cryptanalytic_events', 'published_at', 
  chunk_time_interval => INTERVAL '1 day',
  if_not_exists => TRUE
);
CREATE INDEX IF NOT EXISTS idx_cryptanalytic_published ON cryptanalytic_events (published_at DESC);
CREATE INDEX IF NOT EXISTS idx_cryptanalytic_curves ON cryptanalytic_events USING GIN (curves);
CREATE INDEX IF NOT EXISTS idx_cryptanalytic_claim_type ON cryptanalytic_events (claim_type);
CREATE INDEX IF NOT EXISTS idx_cryptanalytic_source ON cryptanalytic_events (source);
CREATE INDEX IF NOT EXISTS idx_cryptanalytic_url ON cryptanalytic_events (url);

-- Signals Hypertable
CREATE TABLE IF NOT EXISTS signals (
  signal_id           UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
  timestamp           TIMESTAMPTZ NOT NULL,
  curve               TEXT NOT NULL,
  break_prob_1y       DOUBLE PRECISION NOT NULL,
  break_prob_5y       DOUBLE PRECISION NOT NULL,
  expected_constant   DOUBLE PRECISION,
  confidence          DOUBLE PRECISION NOT NULL,
  evidence_ids        UUID[],
  model_version       TEXT NOT NULL,
  created_at          TIMESTAMPTZ DEFAULT NOW()
);
SELECT create_hypertable('signals', 'timestamp',
  chunk_time_interval => INTERVAL '1 day',
  if_not_exists => TRUE
);
CREATE INDEX IF NOT EXISTS idx_signals_timestamp ON signals (timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_signals_curve ON signals (curve);
CREATE INDEX IF NOT EXISTS idx_signals_model_version ON signals (model_version);

-- Market Ticks Hypertable
CREATE TABLE IF NOT EXISTS market_ticks (
  symbol        TEXT NOT NULL,
  timestamp     TIMESTAMPTZ NOT NULL,
  bid           DOUBLE PRECISION,
  ask           DOUBLE PRECISION,
  last          DOUBLE PRECISION,
  volume        DOUBLE PRECISION,
  open_interest DOUBLE PRECISION,
  exchange      TEXT NOT NULL
);
SELECT create_hypertable('market_ticks', 'timestamp',
  chunk_time_interval => INTERVAL '1 hour',
  if_not_exists => TRUE
);
CREATE INDEX IF NOT EXISTS idx_market_ticks_symbol_time ON market_ticks (symbol, timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_market_ticks_exchange ON market_ticks (exchange);

-- Continuous Aggregates for Signals (1-hour buckets)
CREATE MATERIALIZED VIEW IF NOT EXISTS signals_1h
WITH (timescaledb.continuous) AS
SELECT
  time_bucket('1 hour', timestamp) AS bucket,
  curve,
  model_version,
  AVG(break_prob_1y) AS avg_break_prob_1y,
  AVG(break_prob_5y) AS avg_break_prob_5y,
  MAX(confidence) AS max_confidence,
  COUNT(*) AS signal_count
FROM signals
GROUP BY bucket, curve, model_version
WITH NO DATA;
SELECT add_continuous_aggregate_policy('signals_1h',
  start_offset => INTERVAL '2 hours',
  end_offset => INTERVAL '1 hour',
  schedule_interval => INTERVAL '1 hour');

-- Continuous Aggregates for Market Ticks (1-minute buckets)
CREATE MATERIALIZED VIEW IF NOT EXISTS market_ticks_1m
WITH (timescaledb.continuous) AS
SELECT
  time_bucket('1 minute', timestamp) AS bucket,
  symbol,
  exchange,
  FIRST(last, timestamp) AS open,
  MAX(last) AS high,
  MIN(last) AS low,
  LAST(last, timestamp) AS close,
  SUM(volume) AS volume,
  COUNT(*) AS tick_count
FROM market_ticks
GROUP BY bucket, symbol, exchange
WITH NO DATA;
SELECT add_continuous_aggregate_policy('market_ticks_1m',
  start_offset => INTERVAL '2 minutes',
  end_offset => INTERVAL '1 minute',
  schedule_interval => INTERVAL '1 minute');

-- Alerts table (regular table, not hypertable)
CREATE TABLE IF NOT EXISTS alerts (
  alert_id        UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
  alert_type      TEXT NOT NULL,
  severity        TEXT NOT NULL,
  title           TEXT NOT NULL,
  message         TEXT,
  source_event_id UUID REFERENCES cryptanalytic_events(event_id),
  signal_id       UUID REFERENCES signals(signal_id),
  metadata        JSONB,
  created_at      TIMESTAMPTZ DEFAULT NOW(),
  acknowledged_at TIMESTAMPTZ,
  resolved_at     TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_alerts_created ON alerts (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_alerts_type ON alerts (alert_type);
CREATE INDEX IF NOT EXISTS idx_alerts_severity ON alerts (severity);

-- Model versions table (immutable)
CREATE TABLE IF NOT EXISTS model_versions (
  model_version   TEXT PRIMARY KEY,
  model_type      TEXT NOT NULL,
  description     TEXT,
  hyperparameters JSONB,
  training_data_hash TEXT,
  created_at      TIMESTAMPTZ DEFAULT NOW(),
  deprecated_at   TIMESTAMPTZ,
  created_by      TEXT
);

-- Backtest results table
CREATE TABLE IF NOT EXISTS backtest_results (
  backtest_id     UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
  strategy_name   TEXT NOT NULL,
  model_version   TEXT REFERENCES model_versions(model_version),
  start_date      TIMESTAMPTZ NOT NULL,
  end_date        TIMESTAMPTZ NOT NULL,
  metrics         JSONB NOT NULL,
  parameters      JSONB,
  created_at      TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_backtest_strategy ON backtest_results (strategy_name);
CREATE INDEX IF NOT EXISTS idx_backtest_model ON backtest_results (model_version);

-- Portfolio positions table
CREATE TABLE IF NOT EXISTS portfolio_positions (
  position_id     UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
  portfolio_id    UUID NOT NULL,
  symbol          TEXT NOT NULL,
  quantity        DOUBLE PRECISION NOT NULL,
  entry_price     DOUBLE PRECISION NOT NULL,
  entry_date      TIMESTAMPTZ NOT NULL,
  current_price   DOUBLE PRECISION,
  unrealized_pnl  DOUBLE PRECISION,
  metadata        JSONB,
  created_at      TIMESTAMPTZ DEFAULT NOW(),
  updated_at      TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_portfolio_positions_portfolio ON portfolio_positions (portfolio_id);

-- Derivative pricing results
CREATE TABLE IF NOT EXISTS derivative_prices (
  price_id        UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
  product_type    TEXT NOT NULL,
  underlying      TEXT NOT NULL,
  strike          DOUBLE PRECISION,
  expiry          TIMESTAMPTZ NOT NULL,
  price           DOUBLE PRECISION NOT NULL,
  greeks          JSONB,
  model_version   TEXT REFERENCES model_versions(model_version),
  priced_at       TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_derivative_product ON derivative_prices (product_type, underlying);
CREATE INDEX IF NOT EXISTS idx_derivative_expiry ON derivative_prices (expiry);

-- Grant permissions
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO crypto_risk;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO crypto_risk;
GRANT USAGE ON SCHEMA public TO crypto_risk;