# Cryptographic Risk Investment Platform - Design Document

**Date:** 2026-12-19  
**Status:** Draft - Awaiting Approval  
**Approach:** Microservices, Polyglot (Best Tool Per Service)

---

## 1. Intent and Why

The December 16, 2026 preprints (Zhang: Lq[1/2, √12≈3.46], Kiltz: Lq[1/2, 2]) represent a **drastic change in trajectory** for elliptic curve discrete logarithm problem (ECDLP) cryptanalysis. While hidden constants still make attacks impractical against P-256 and secp256k1 today, the asymptotic constant dropped 42% in 24 hours. Thomas Ptacek noted: "If this holds and hidden constants come down, we'd be in 'P-256 and secp256k1 are dead' terrain."

**Investment Thesis:** Cryptographic risk is systematically mispriced. Markets react to *practical* breaks, not *theoretical* trajectory changes. A platform that monitors cryptanalytic progress in real-time, quantifies break probability, and provides tradable signals/hedges/derivatives captures alpha before migration events force repricing.

**Target Users:** Hedge funds, family offices, crypto-native funds, institutional BTC holders, post-quantum crypto investors.

---

## 2. Goals, Non-Goals, Anti-Goals

### Goals
- **Real-time cryptanalytic monitoring**: Ingest preprints (arXiv, ePrint, IACR), NIST standardization, mailing lists within minutes of publication
- **Quantified break risk**: Probabilistic "time-to-practical-break" models for secp256k1, P-256, P-384, P-521
- **Actionable trading signals**: Backtested strategies with Sharpe > 1.5 on cryptographic event catalysts
- **Hedging toolkit**: CVaR-optimized hedge ratios for BTC/ETH/altcoin portfolios against ECC break risk
- **Derivative frameworks**: Pricing models for cryptographic catastrophe bonds, variance swaps, digital options on break events
- **Research workspace**: Jupyter-native factor library for quant researchers to build custom models

### Non-Goals
- Building a consumer trading app (institutional only)
- Executing trades directly (signal generation only; execution via broker APIs)
- General-purpose crypto market data (focus on cryptographic-risk-correlated assets)
- Post-quantum cryptography implementation (monitoring only)

### Anti-Goals
- False precision: presenting break probabilities as exact when they're deeply uncertain
- Overfitting: strategies that work on 2 data points (Zhang + Kiltz)
- Single point of failure: any one service going down shouldn't halt alerting

---

## 3. Constraints

| Constraint | Detail |
|------------|--------|
| **Latency** | Preprint-to-alert < 5 minutes; signal-to-API < 100ms |
| **Data Sources** | arXiv API, IACR ePrint RSS, NIST PQC mailing list, GitHub security advisories, crypto Twitter/X, exchange WebSockets |
| **Regulatory** | No investment advice; signals are research; users execute via own brokers |
| **Scalability** | Handle 10k events/day ingestion; 1k concurrent API clients; 100 parallel backtests |
| **Auditability** | All signals, model versions, data snapshots immutable and queryable |
| **Cost** | < $5k/mo infrastructure at MVP scale |

---

## 4. Approaches Considered

| Approach | Trade-offs | Decision |
|----------|------------|----------|
| **Monorepo (Python)** | Fastest dev, simple deps, easy refactoring | ❌ Rejected: user chose microservices for independent scaling |
| **Microservices (Polyglot)** | Optimal language per domain, independent deploy/scale, team autonomy | ✅ **Chosen** |
| **JVM Ecosystem** | Financial-grade reliability, strong typing | ❌ Rejected: weaker quant/ML library ecosystem |
| **Cloud-Native Managed** | Low ops, vendor lock-in, cost at scale | ❌ Rejected: user wants polyglot control |

### Polyglot Service Language Assignments

| Service | Language | Rationale |
|---------|----------|-----------|
| ingestion-service | **Rust** | High-throughput parsing, memory safety, low latency scraping |
| signal-engine | **Python** | NLP (spaCy, transformers), ML (scikit-learn, PyTorch), quant libraries |
| market-data-service | **Go** | Concurrent WebSocket handling, low GC pause, exchange SDKs |
| backtest-engine | **Python + Ray** | Vectorized backtesting (vectorbt), distributed compute |
| portfolio-optimizer | **Python** | CVXPY, PyPortfolioOpt, SciPy optimization |
| derivative-pricer | **Rust + Python** | Monte Carlo in Rust (speed), model definition in Python |
| api-gateway | **TypeScript/Node** | GraphQL (Apollo), WebSocket, auth ecosystem |
| alerting-service | **Go** | Rule engine, low memory, fast startup for serverless |
| research-api | **Python** | Jupyter kernel gateway, IPython kernel, factor library |

---

## 5. Service Architecture (Approved)

```
┌─────────────────┐     ┌──────────────────┐     ┌─────────────────────┐
│  ingestion-svc  │────▶│    Kafka         │◀───▶│  market-data-svc    │
│     (Rust)      │     │  (event bus)     │     │      (Go)           │
└─────────────────┘     └────────┬─────────┘     └─────────────────────┘
                                 │
         ┌───────────────────────┼───────────────────────┐
         ▼                       ▼                       ▼
┌─────────────────┐     ┌─────────────────┐     ┌─────────────────┐
│  signal-engine  │     │  alerting-svc   │     │  TimescaleDB    │
│    (Python)     │     │     (Go)        │     │  (immutable log)│
└────────┬────────┘     └─────────────────┘     └─────────────────┘
         │
         ▼
┌─────────────────┐     ┌─────────────────┐     ┌─────────────────┐
│ backtest-engine │     │portfolio-opt    │     │derivative-pricer│
│  (Python+Ray)   │     │   (Python)      │     │  (Rust+Python)  │
└────────┬────────┘     └────────┬────────┘     └────────┬────────┘
         │                       │                       │
         └───────────────────────┼───────────────────────┘
                                 ▼
                    ┌─────────────────────────┐
                    │      api-gateway        │
                    │      (TypeScript)       │
                    │  GraphQL / REST / WS    │
                    └────────────┬────────────┘
                                 │
                    ┌────────────┴────────────┐
                    ▼                         ▼
           ┌───────────────┐          ┌───────────────┐
           │  research-api │          │  Client Apps  │
           │   (Python)    │          │  (Dashboards) │
           └───────────────┘          └───────────────┘
```

### Service Contracts (Key Events)

```protobuf
// ingestion-service → Kafka topic: cryptanalytic.events.v1
message CryptanalyticEvent {
  string event_id = 1;           // UUID
  string source = 2;             // "arxiv", "eprint", "nist", "github", "twitter"
  string title = 3;
  string abstract = 4;
  repeated string authors = 5;
  string url = 6;
  int64 published_at = 7;        // Unix ms
  repeated string curves = 8;    // "secp256k1", "P-256", "P-384"
  string claim_type = 9;         // "bound_improvement", "practical_attack", "implementation"
  double claimed_constant = 10;  // e.g., 2.0 for L[1/2, 2]
  double previous_constant = 11; // e.g., 3.46
  map<string, string> metadata = 12;
}

// signal-engine → Kafka topic: signals.v1
message Signal {
  string signal_id = 1;
  int64 timestamp = 2;
  string curve = 3;
  double break_probability_1y = 4;    // P(break within 1 year)
  double break_probability_5y = 5;    // P(break within 5 years)
  double expected_constant = 6;       // Model's expected c in L[1/2, c]
  double confidence = 7;              // 0-1, model confidence
  repeated string evidence_ids = 8;   // Linked CryptanalyticEvent IDs
  string model_version = 9;
}
```

---

## 6. Data Models (Core)

### Cryptanalytic Event Schema (TimescaleDB)
```sql
CREATE TABLE cryptanalytic_events (
  event_id        UUID PRIMARY KEY,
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
  metadata        JSONB,
  -- Indexes
  INDEX idx_published (published_at DESC),
  INDEX idx_curves (curves),
  INDEX idx_claim_type (claim_type)
);
SELECT create_hypertable('cryptanalytic_events', 'published_at');
```

### Signal Schema (TimescaleDB)
```sql
CREATE TABLE signals (
  signal_id           UUID PRIMARY KEY,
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
SELECT create_hypertable('signals', 'timestamp');
```

### Market Data Schema (TimescaleDB)
```sql
CREATE TABLE market_ticks (
  symbol        TEXT NOT NULL,
  timestamp     TIMESTAMPTZ NOT NULL,
  bid           DOUBLE PRECISION,
  ask           DOUBLE PRECISION,
  last          DOUBLE PRECISION,
  volume        DOUBLE PRECISION,
  open_interest DOUBLE PRECISION,  -- for options/futures
  exchange      TEXT NOT NULL
);
SELECT create_hypertable('market_ticks', 'timestamp');
CREATE INDEX ON market_ticks (symbol, timestamp DESC);
```

---

## 7. Signal Generation Methodology

### Phase 1: Heuristic Scoring (MVP)
- **Source credibility weight**: IACR ePrint (0.9), arXiv (0.8), NIST (0.95), GitHub (0.6), Twitter (0.3)
- **Claim type weight**: bound_improvement (0.7), practical_attack (0.9), implementation (0.8)
- **Author reputation**: h-index, prior ECDLP publications, affiliation
- **Constant delta**: (previous - claimed) / previous — larger drops = higher signal

### Phase 2: Bayesian Updating (v0.2)
- Prior: expert-elicited break probability distribution
- Likelihood: P(event | break imminent) vs P(event | business as usual)
- Posterior: updated break probability with credibility-weighted evidence

### Phase 3: ML Forecasting (v0.3)
- Features: constant trajectory, hidden constant estimates, author network, citation velocity, NIST standardization stage
- Target: time-to-practical-break (censored regression)
- Model: Gradient boosted trees (XGBoost) + uncertainty quantification (conformal prediction)

---

## 8. Trading Strategy Framework

### Strategy Categories
1. **Event-Driven Momentum**: Long volatility / short BTC on high-credibility bound improvements
2. **Migration Arbitrage**: Long post-quantum crypto tokens (e.g., QRL, IOTA) / short ECC assets on NIST standardization milestones
3. **Correlation Breakdown**: Pairs trading when ECC assets decouple from non-ECC crypto on cryptographic news
4. **Tail Hedging**: Permanent put spread on BTC funded by call premium, sized by break_prob_1y

### Backtest Requirements
- Point-in-time data (no lookahead bias)
- Transaction costs: 10bps spot, 50bps options
- Slippage model: square-root market impact
- Metrics: Sharpe, Sortino, MaxDD, Calmar, hit rate, avg win/loss

---

## 9. Hedging Toolkit

### Risk Factors
- **Cryptographic Beta**: Asset return sensitivity to break_probability changes
- **Migration Timeline Risk**: Uncertainty in NIST/industry migration deadlines
- **Hidden Constant Risk**: Model uncertainty in practical attack feasibility

### Optimization
```python
# CVaR minimization with cryptographic risk constraint
minimize: CVaR_α(portfolio_return)
subject to: 
  cryptographic_beta ≤ threshold
  ∑ weights = 1
  weights ≥ 0 (long-only) or ∈ [-1, 1] (long-short)
  hedge_cost ≤ budget
```

---

## 10. Derivative Pricing Framework

### Products
| Product | Payoff | Use Case |
|---------|--------|----------|
| **Digital Break Option** | $1 if practical break by expiry | Pure cryptographic risk bet |
| **Variance Swap on Break Prob** | (realized_vol - strike) × notional | Vol trading on cryptographic uncertainty |
| **Catastrophe Bond** | Principal loss if break occurs | Institutional tail hedge |
| **Migration Forward** | Forward on post-quantum token / BTC ratio | Migration timeline bet |

### Pricing
- Monte Carlo with stochastic break intensity λ(t) = f(break_probability(t))
- Calibration to option surfaces where available
- Scenario analysis: "hidden constants drop 50%", "NIST accelerates PQC"

---

## 11. Research API (Quant Workspace)

- **JupyterHub** deployment with pre-installed factor library
- **Factor Library**: `cryptanalytic_signals`, `break_probability`, `migration_timeline`, `hidden_constant_estimate`
- **Model Registry**: MLflow tracking for signal models, backtest results, hyperparameters
- **Data Access**: SQLAlchemy + Polars for fast analytics, Arrow flight for large exports

---

## 12. Infrastructure

| Component | Technology | Justification |
|-----------|------------|---------------|
| Event Bus | **Apache Kafka** (KRaft mode) | Durability, replay, exactly-once |
| Time-Series DB | **TimescaleDB** (PostgreSQL) | SQL, hypertables, continuous aggregates |
| Cache/Queue | **Redis Cluster** | Pub/sub, Celery broker, rate limiting |
| Object Storage | **MinIO** (S3-compatible) | Preprint PDFs, model artifacts, backtest results |
| Orchestration | **Kubernetes** (k3s for dev, EKS/GKE prod) | Service mesh (Istio), autoscaling, GitOps |
| Observability | **Grafana + Prometheus + Tempo + Loki** | Metrics, traces, logs unified |
| CI/CD | **GitHub Actions + ArgoCD** | GitOps deployment |

---

## 13. Security & Compliance

- **No custody**: Signals only, no private keys
- **Authentication**: OAuth2/OIDC (Auth0/Keycloak), API keys for programmatic access
- **Authorization**: RBAC (admin, researcher, viewer, api-client)
- **Audit Log**: All API access, signal queries, config changes to immutable log
- **Data Retention**: 7 years for signals/backtests (regulatory), 90 days for raw market ticks
- **Encryption**: TLS 1.3 everywhere, AES-256 at rest

---

## 14. Milestones

| Milestone | Target | Deliverable |
|-----------|--------|-------------|
| **M0: Foundation** | Week 1-2 | Kubernetes cluster, Kafka, TimescaleDB, CI/CD, observability stack |
| **M1: Ingestion + Signals** | Week 3-4 | ingestion-service (Rust), signal-engine (Python heuristic), alerting |
| **M2: Market Data + Backtest** | Week 5-6 | market-data-service (Go), backtest-engine (Python+Ray), 3 strategies |
| **M3: Portfolio + Derivatives** | Week 7-8 | portfolio-optimizer, derivative-pricer, API gateway |
| **M4: Research API + Polish** | Week 9-10 | research-api (Jupyter), docs, load testing, security audit |
| **M5: Beta Launch** | Week 11-12 | 5 pilot users, feedback iteration, production hardening |

---

## 15. Open Questions (Requiring Your Input)

1. **Data Licensing**: arXiv/ePrint allow commercial use? NIST mailing list public domain?
2. **Initial Capital**: Pilot with paper trading or live capital allocation?
3. **Broker Integration**: Which broker APIs for execution (IBKR, Coinbase Prime, Paradigm)?
4. **Pricing Model**: SaaS subscription ($X/seat/mo) or performance fee (Y% of alpha)?
5. **Team**: Solo build or hiring? Affects microservice ownership boundaries.

---

## 16. My Calls (Minor Decisions - Settled)

- **Time-series DB**: TimescaleDB over InfluxDB/ClickHouse (SQL compatibility, continuous aggregates, PostgreSQL ecosystem)
- **Event Bus**: Kafka over NATS/Redpanda (exactly-once, ecosystem, replay)
- **Orchestration**: Kubernetes over Nomad/ECS (service mesh, talent pool, cloud-agnostic)
- **API Style**: GraphQL + REST + WebSocket (flexible queries, real-time, broad client support)
- **Language per Service**: As specified in Section 4 table
- **Observability Stack**: Grafana/Prometheus/Tempo/Loki (industry standard, open source)

---

**Next Step:** Your approval of this design → I invoke `writing-plans` to create the implementation plan with task breakdown, dependencies, and acceptance criteria.