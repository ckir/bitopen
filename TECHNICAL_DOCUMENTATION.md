# Cryptographic Risk Platform - Technical Documentation

## Overview

The Cryptographic Risk Platform is a polyglot microservices architecture that monitors ECDLP (Elliptic Curve Discrete Logarithm Problem) cryptanalytic progress, quantifies break risk for secp256k1 and P-256 curves, and provides institutional-grade trading signals, hedging tools, derivative pricing, and a Jupyter-native research workspace.

**Core Problem**: Elliptic curve cryptography protects TLS, SSH, software signing, and Bitcoin. Recent preprints (Zhang 2026, Kiltz 2026) improved theoretical ECDLP bounds from L[1/2, √12] to L[1/2, 2]. While large hidden constants keep attacks impractical today, the trajectory warrants continuous monitoring and risk quantification.

---

## Architecture

### Polyglot Microservices (ADR-001)

| Service | Language | Purpose | Key Libraries |
|---------|----------|---------|---------------|
| **Ingestion Service** | Rust | High-throughput event ingestion from arXiv, ePrint, NIST, GitHub, Twitter | tokio, reqwest, rdkafka, simhash |
| **Signal Engine** | Python | Heuristic scoring + Bayesian updating of break probabilities | NumPy, SciPy, pandas, aiokafka, asyncpg |
| **Alerting Service** | Go | CEL rule engine with multi-channel notifications | cel-go, sarama, prometheus |
| **Market Data Service** | Go | WebSocket connections to Binance, Coinbase, Deribit | gorilla/websocket, gRPC, TimescaleDB |
| **Backtest Engine** | Python + Ray | Walk-forward backtesting with lookahead bias prevention | Ray, pandas, NumPy, cvxpy |
| **Portfolio Optimizer** | Python | CVaR optimization with cryptographic beta constraints | CVXPY, statsmodels, SciPy |
| **Derivative Pricer** | Rust + Python | Monte Carlo & analytical pricing for digital options, cat bonds, variance swaps | pyo3, rand, SciPy |
| **API Gateway** | TypeScript/Node | GraphQL/REST/WebSocket, JWT auth, rate limiting | Apollo Server 4, graphql-ws, Redis |
| **Research API** | Python | Jupyter kernel gateway, factor libraries, MLflow integration | Jupyter, MLflow, SQLAlchemy |

### Event Sourcing & CQRS (ADR-002)

**Kafka Topics**:
- `cryptanalytic.events.v1` - Raw ingested events (partitioned by curve, 7yr retention)
- `signals.v1` - Generated signals (compacted by curve, dual-written to TimescaleDB)
- `signal_engine.commands.v1` - Reprocess/UPDATE_MODEL commands
- `market.ticks.v1` - Market data ticks
- `portfolio.orders.v1` - Portfolio orders
- `alerts.v1` - Triggered alerts

**Data Storage**:
- **TimescaleDB**: Time-series data (signals, market ticks, backtest results, portfolio weights)
- **MinIO/S3**: Model artifacts, datasets, backtest outputs (Parquet/CSV/JSON)
- **Redis**: Rate limiting, caching, session state
- **MLflow**: Model registry, experiment tracking

---

## Service Documentation

### 1. Ingestion Service (Rust)

**Location**: `services/ingestion-service/`

**Purpose**: Fetches, parses, normalizes, and deduplicates cryptanalytic events from 5 sources.

**Sources**:
- **arXiv**: RSS/Atom feeds for categories `cs.CR`, `math.NT`, `cs.AI`
- **ePrint**: IACR ePrint RSS feed
- **NIST**: NIST PQC mailing list / announcements
- **GitHub**: Repository commits/PRs for crypto libraries
- **Twitter/X**: Verified accounts (cryptographers, researchers)

**Key Components**:

```rust
// models.rs - Core event structure
pub struct CryptanalyticEvent {
    pub event_id: Uuid,
    pub source: Source,           // Arxiv, Eprint, Nist, Github, Twitter
    pub title: String,
    pub abstract_text: String,
    pub authors: Vec<String>,
    pub url: String,
    pub published_at: i64,        // Unix timestamp ms
    pub curves: Vec<String>,      // secp256k1, P-256, etc.
    pub claim_type: ClaimType,    // BoundImprovement, PracticalAttack, etc.
    pub claimed_constant: Option<f64>,
    pub previous_constant: Option<f64>,
    pub metadata: HashMap<String, String>,
}
```

**Deduplication** (`dedup.rs`): SimHash-based near-duplicate detection with 1-hour sliding window and 10k entry LRU cache.

**Kafka Producer** (`kafka_producer.rs`): Transactional producer with exactly-once semantics, using `event_id` as idempotency key.

**Configuration** (`config.rs`): All sources configurable with rate limits, categories, and credentials via environment variables.

---

### 2. Signal Engine (Python)

**Location**: `services/signal-engine/src/signal_engine/`

**Purpose**: Consumes cryptanalytic events, generates probabilistic break signals using heuristic scoring and Bayesian updating.

**Core Models** (`models.py`):

```python
class CryptanalyticEvent(BaseModel):
    event_id: UUID
    source: SourceCredibility  # IACR, EPRINT, ARXIV, NIST, GITHUB, TWITTER
    title: str
    abstract_text: str
    authors: list[str]
    url: str
    published_at: int  # Unix ms
    curves: list[Curve]  # SECP256K1, P256, P384, P521, ED25519, ED448
    claim_type: ClaimType  # BOUND_IMPROVEMENT, PRACTICAL_ATTACK, etc.
    claimed_constant: float | None
    previous_constant: float | None
    metadata: dict

class Signal(BaseModel):
    signal_id: UUID
    timestamp: int
    curve: Curve
    break_prob_1y: float  # [0,1]
    break_prob_5y: float  # [0,1]
    expected_constant: float | None
    confidence: float  # [0,1]
    evidence_ids: list[UUID]
    model_version: str

class BetaPrior(BaseModel):
    alpha: float  # > 0
    beta: float   # > 0
    # mean() = alpha/(alpha+beta)
    # update(success, weight) -> new BetaPrior
```

**Heuristic Scoring** (`scoring.py`):

```python
# Source credibility weights
SOURCE_WEIGHTS = {
    IACR: 0.9, EPRINT: 0.9, ARXIV: 0.8, 
    NIST: 0.95, GITHUB: 0.6, TWITTER: 0.3
}

# Claim type weights  
CLAIM_WEIGHTS = {
    BOUND_IMPROVEMENT: 1.0, PRACTICAL_ATTACK: 2.0,
    THEORETICAL_BREAK: 1.5, SIDE_CHANNEL: 0.7,
    IMPLEMENTATION_FLAW: 0.8, QUANTUM_ALGORITHM: 1.2, OTHER: 0.5
}

# Scoring formula:
constant_score = sigmoid(5 * (prev - claimed) / prev)  # 0-1
confidence = 0.5*constant_score + 0.3*source_cred + 0.2*claim_weight
break_prob_1y = min(0.5, 0.01 * (prev/claimed)^2 * (1 + 5*confidence))
break_prob_5y = min(0.8, 0.05 * (prev/claimed)^2 * (1 + 10*confidence))
```

**Bayesian Updating** (`scoring.py`):

```python
class BayesianUpdater:
    def __init__(self, prior: BetaPrior):  # Default Beta(1, 99) = 1% prior
        self._posteriors: dict[Curve, BetaPrior] = {}
    
    def update(self, event: CryptanalyticEvent) -> BetaPrior:
        curve = event.curves[0]
        prior = self._posteriors.get(curve, self.prior)
        
        evidence_strength = constant_score * source_cred * claim_weight
        posterior = prior.update(success=True, weight=evidence_strength * 10)
        self._posteriors[curve] = posterior
        return posterior
```

**Kafka Consumer/Producer** (`consumer.py`, `kafka_producer.py`): aiokafka with transactional producer, manual offset commit, idempotent consumption.

**Database** (`database.py`): TimescaleDB with hypertable on `signals` table, continuous aggregates for 1h/1d rollups.

---

### 3. Alerting Service (Go)

**Location**: `services/alerting-service/`

**Purpose**: Evaluates CEL rules against incoming signals, triggers multi-channel notifications with cooldown.

**Rule Engine** (`internal/rules/engine.go`):

```go
// CEL expressions evaluated against Signal
condition = "breakProb1y > 0.2 && confidence > 0.7"
```

**Notifiers** (`internal/notifiers/`):
- **Slack**: Webhook + Bot token
- **Email**: SMTP
- **PagerDuty**: Events API v2
- **Telegram**: Bot API
- **Webhook**: Generic POST with HMAC signature

**Metrics**: Prometheus counters for alerts triggered, notifications sent, processing latency.

---

### 4. Market Data Service (Go)

**Location**: `services/market-data-service/`

**Purpose**: WebSocket connections to exchanges, produces normalized ticks to Kafka and TimescaleDB.

**Exchanges** (`internal/exchanges/`):
- **Binance**: Spot + Futures WebSocket (`btcusdt@trade`, `ethusdt@trade`, etc.)
- **Coinbase**: Advanced Trade WebSocket
- **Deribit**: Options/volatility data

**gRPC Server** (`internal/grpc/server.go`): Point-in-time queries for backtesting.

**Storage** (`internal/storage/timescaledb.go`): Batched writes with configurable batch size/timeout.

---

### 5. Backtest Engine (Python + Ray)

**Location**: `services/backtest-engine/src/backtest_engine/`

**Purpose**: Point-in-time backtesting with strict lookahead bias prevention, distributed execution via Ray.

**Core Data Models** (`data.py`):

```python
@dataclass
class Signal:
    signal_id: str
    timestamp: datetime
    curve: str
    break_prob_1y: float
    break_prob_5y: float
    expected_constant: float
    confidence: float
    evidence_ids: List[str]
    model_version: str
    claim_type: ClaimType  # PRACTICAL_ATTACK, NIST_MILESTONE, etc.

@dataclass 
class Order:
    side: OrderSide  # BUY/SELL
    symbol: str
    size: float
    order_type: OrderType  # MARKET/LIMIT/STOP
    price: float | None
    timestamp: datetime | None

@dataclass
class Portfolio:
    initial_cash: float
    cash: float
    positions: dict[str, Position]
    equity_curve: list[tuple[datetime, float]]
    trades: list[Fill]
```

**Execution Engine** (`engine.py`):

```python
class ExecutionEngine:
    def execute(self, order: Order, market_data: MarketData) -> Fill:
        slippage = config.slippage_bps / 10000
        if order.side == BUY:
            fill_price = market_data.close * (1 + slippage)
        else:
            fill_price = market_data.close * (1 - slippage)
        
        commission = fill_price * order.size * (config.commission_bps / 10000)
        return Fill(order, fill_price, order.size, timestamp, commission, slippage)
```

**Point-in-Time Enforcement**:
```python
# CRITICAL: Strategy only sees data <= signal.timestamp
market_snapshot = data_provider.market_data.get_as_of(
    signal.timestamp, lookback_days=252
)

# Validation
if market_data.timestamp > signal.timestamp + timedelta(minutes=1):
    raise LookaheadBiasError(...)
```

**Strategies** (`strategies.py`):

| Strategy | Logic |
|----------|-------|
| **EventDrivenMomentum** | Short BTC when break_prob_1y > entry_threshold, cover when < exit_threshold |
| **MigrationArbitrage** | Long PQC tokens (QRL), short ECC assets (BTC) on NIST milestones with high confidence |
| **TailHedging** | Dynamic put spread on BTC options, sized by break_prob_1y |
| **CombinedStrategy** | Weighted combination of multiple strategies |

**Ray Distributed Runner** (`ray_runner.py`):
```python
@ray.remote
def run_backtest_shard(shard_config: BacktestShardConfig) -> BacktestResult:
    # Walk-forward: splits date range into n_shards
    # Each shard runs independently on Ray worker
```

---

### 6. Portfolio Optimizer (Python)

**Location**: `services/portfolio-optimizer/src/portfolio_optimizer/`

**Purpose**: CVaR optimization with cryptographic beta constraints, hedge instrument selection.

**CVaR Optimizer** (`optimizer.py`):

```python
class CVaROptimizer:
    # Rockafellar & Uryasev formulation:
    # CVaR_α = min_η { η + 1/(1-α) * E[max(-r^T w - η, 0)] }
    
    def optimize(self, expected_returns, covariance, cryptographic_betas,
                 max_crypto_beta, max_weight=1.0, min_expected_return=0.05):
        
        # Generate scenarios from multivariate normal
        scenarios = np.random.multivariate_normal(
            expected_returns/252, covariance/252, n_scenarios
        )
        
        # Variables
        w = cp.Variable(n)           # weights
        z = cp.Variable(n_scenarios) # auxiliary
        var = cp.Variable()          # VaR (η)
        
        # Objective: min η + 1/(1-α) * mean(z)
        objective = cp.Minimize(var + 1/(1-self.alpha) * cp.sum(z) / n_scenarios)
        
        # Constraints
        constraints = [
            cp.sum(w) == 1,                          # Budget
            w @ expected_returns >= min_expected_return,  # Min return
            w @ cryptographic_betas <= max_crypto_beta,   # Crypto beta
            z >= -(scenarios @ w) - var,             # CVaR def
            z >= 0, w >= 0, w <= max_weight          # Long-only, max weight
        ]
        
        prob = cp.Problem(objective, constraints)
        prob.solve(solver="ECOS")
        return w.value
```

**Cryptographic Risk Model** (`risk_model.py`):

```python
class CryptographicBetaEstimator:
    # β = Cov(r_asset, Δbreak_prob) / Var(Δbreak_prob)
    
    def estimate(self, returns: pd.DataFrame, signals: pd.DataFrame):
        break_prob_changes = signals['break_prob_1y'].diff().dropna()
        # Rolling OLS per asset
        for asset in returns.columns:
            aligned = pd.concat([returns[asset], break_prob_changes], axis=1).dropna()
            beta = cov / var(break_prob_changes)
```

**Hedge Optimizer** (`hedge.py`):

```python
class HedgeOptimizer:
    # Target notional = portfolio_value * portfolio_beta * break_prob_1y
    
    def compute_hedge(self, portfolio_value, portfolio_beta, break_prob_1y, max_cost_bps):
        target_notional = portfolio_value * portfolio_beta * break_prob_1y
        
        # Price instruments:
        # 1. Put Spread: long 95% put, short 85% put
        # 2. Variance Swap: on break probability process
        # 3. Digital Option: pays if break_prob > 0.20
        
        # Select cheapest within budget
```

---

### 7. Derivative Pricer (Rust + Python)

**Location**: `services/derivative-pricer/src/`

**Purpose**: High-performance Monte Carlo and analytical pricing for cryptographic risk derivatives.

**Models** (`models.rs`):

```rust
pub enum BreakProbProcess {
    CIR,  // Cox-Ingersoll-Ross: mean-reverting square-root
    OU,   // Ornstein-Uhlenbeck: mean-reverting Gaussian  
    GBM,  // Geometric Brownian Motion
}

pub struct DigitalOptionParams {
    notional: f64,
    expiry: f64,           // years
    break_prob_1y: f64,    // [0,1]
    risk_free_rate: f64,
}

pub struct CatBondParams {
    principal: f64,
    coupon: f64,
    maturity: f64,
    break_prob_1y: f64,
    recovery_rate: f64,
    risk_free_rate: f64,
}

pub struct VarianceSwapParams {
    strike: f64,
    notional: f64,
    maturity: f64,
    break_prob_process: BreakProbProcess,
    kappa: f64,    // mean reversion speed
    theta: f64,    // long-term mean
    sigma: f64,    // vol of vol
}
```

**Monte Carlo** (`monte_carlo.rs`):

```rust
// Digital Break Option: pays notional if break occurs before expiry
// Break modeled as Poisson process with intensity λ = -ln(1 - break_prob_1y)
pub fn price_digital_break_option(params: &DigitalOptionParams, n_paths: usize) -> f64 {
    let lambda = -(1.0 - params.break_prob_1y).ln();
    let mut payoffs = Vec::with_capacity(n_paths);
    
    for _ in 0..n_paths {
        let u: f64 = rng.gen();
        let time_to_break = -u.ln() / lambda;  // Exponential(λ)
        let broken = time_to_break < params.expiry;
        let payoff = if broken { params.notional } else { 0.0 };
        payoffs.push(payoff * (-params.risk_free_rate * params.expiry).exp());
    }
    payoffs.iter().sum::<f64>() / n_paths as f64
}

// Variance Swap with CIR/OU/GBM processes for break probability
pub fn price_variance_swap(params: &VarianceSwapParams, n_paths: usize) -> f64 {
    // Simulate process, compute realized variance, payoff = notional * (RV - strike)
}
```

**Analytical** (`analytical.rs`):

```rust
// Cat Bond: continuous coupon + principal at maturity with survival probability
pub fn price_cat_bond(params: &CatBondParams) -> f64 {
    let lambda = -(1.0 - params.break_prob_1y).ln();
    let survival = (-lambda * params.maturity).exp();
    let discount = (-params.risk_free_rate * params.maturity).exp();
    
    // PV coupons = C*P * ∫₀ᵀ exp(-(r+λ)t) dt
    // PV principal = P*survival*discount + P*recovery*(1-survival)*discount
}
```

**Python Bindings** (`lib.rs`):

```python
# Exported via pyo3/maturin
price_digital_break_option(notional, expiry, break_prob_1y, risk_free_rate, n_paths=100_000)
price_cat_bond(principal, coupon, maturity, break_prob_1y, recovery_rate, risk_free_rate)
price_variance_swap(strike, notional, maturity, process="CIR", kappa=2.0, theta=0.1, sigma=0.3, n_paths=50_000)
greeks_digital_break_option(...) -> dict[delta, theta, rho, vega]
greeks_cat_bond(...) -> dict[dv01, break_beta, duration, convexity]
```

---

### 8. Research API (Python)

**Location**: `services/research-api/src/research_api/`

**Purpose**: Jupyter-native workspace with factor libraries, MLflow model registry, data access layer.

**Factor Libraries** (`factors/`):

```python
# Unified entry point
lib = FactorLibrary(db_url)

# Cryptanalytic factors
lib.cryptanalytic.get_factor("break_prob_1y", curve="secp256k1", start="2026-01-01", end="2026-12-31")
lib.cryptanalytic.get_factor("expected_constant", curve="P-256", ...)
lib.cryptanalytic.get_factor("constant_trajectory", curve="secp256k1", ...)  # with confidence bands
lib.cryptanalytic.get_factor("hidden_constant_estimate", curve="secp256k1", market_symbol="BTC-USD", ...)

# Market factors
lib.market.get_factor("returns", symbol="BTC-USD", start="...", window="1H")
lib.market.get_factor("volatility", symbol="ETH-USD", window=24, freq="1H")
lib.market.get_factor("realized_vol", symbol="BTC-USD", freq="5min")
lib.market.get_factor("vwap", symbol="BTC-USD", window="1H")

# Risk factors
lib.risk.get_factor("crypto_beta", symbol="BTC-USD", curve="secp256k1", window=60)
lib.risk.get_factor("var_95", symbol="BTC-USD", window=252)
lib.risk.get_factor("cvar_95", symbol="BTC-USD", window=252)
lib.risk.get_factor("sharpe", symbol="BTC-USD", window=252)
```

**Model Registry** (`model_registry.py`): MLflow integration for experiment tracking, model versioning, staging/production promotion.

**Data Access** (`data_access.py`): SQLAlchemy layer for TimescaleDB and MinIO.

**Kernel Gateway** (`kernel_gateway.py`): Jupyter kernel management for remote execution.

---

### 9. API Gateway (TypeScript/Node)

**Location**: `services/api-gateway/` (referenced in OpenAPI spec)

**OpenAPI Spec**: `docs/api/openapi.yaml`

**Endpoints**:

| Category | Endpoints |
|----------|-----------|
| **Signals** | `GET /signals/latest?curve=secp256k1`, `GET /signals/history?curve=...` |
| **Portfolio** | `POST /portfolio/optimize` (CVaR + crypto beta + hedge) |
| **Derivatives** | `POST /derivatives/price` (digital option, cat bond, variance swap + Greeks) |
| **Backtests** | `POST /backtests/run`, `GET /backtests/results/{jobId}` |
| **Alerts** | CRUD on `/alerts/rules`, CEL conditions, 5 channels |
| **Research** | `GET /research/factors`, `GET /research/factors/{cat}/{name}`, `GET/POST /research/models` |
| **GraphQL** | Single endpoint `/graphql` with subscriptions for real-time signals |

**Auth**: JWT Bearer tokens, rate limiting (100 req/min/IP, 1000 req/min/user).

---

## Data Flow

```
┌─────────────┐     ┌──────────────────┐     ┌─────────────────┐
│  Sources    │────▶│  Ingestion Svc   │────▶│  Kafka          │
│ (arXiv,     │     │  (Rust)          │     │  cryptanalytic  │
│  ePrint,    │     │                  │     │  .events.v1     │
│  NIST,      │     │ - Dedup          │     │                 │
│  GitHub,    │     │ - Normalize      │     └────────┬────────┘
│  Twitter)   │     │ - Kafka txn      │              │
└─────────────┘     └──────────────────┘              ▼
                                              ┌──────────────────┐
                                              │  Signal Engine   │
                                              │  (Python)        │
                                              │                  │
                                              │ - Heuristic      │
                                              │ - Bayesian       │
                                              │ - Kafka txn      │
                                              └────────┬────────┘
                                                       │
                                                       ▼
                                              ┌──────────────────┐
                                              │  Kafka           │
                                              │  signals.v1      │
                                              │  (compacted)     │
                                              └────────┬────────┘
                                                       │
                                ┌──────────────────────┼──────────────────────┐
                                ▼                      ▼                      ▼
                       ┌─────────────────┐     ┌─────────────────┐     ┌─────────────────┐
                       │  API Gateway    │     │  TimescaleDB    │     │  Alerting Svc   │
                       │  (TypeScript)   │     │  (Historical)   │     │  (Go)           │
                       │                 │     │                 │     │                 │
                       │ - GraphQL       │     │ - signals       │     │ - CEL rules     │
                       │ - REST          │     │ - market_ticks  │     │ - 5 channels    │
                       │ - WebSocket     │     │ - backtests     │     │ - Cooldown      │
                       │ - JWT/RateLimit │     │ - portfolios    │     └─────────────────┘
                       └────────┬────────┘     └─────────────────┘
                                │
                 ┌──────────────┼──────────────┐
                 ▼              ▼              ▼
          ┌────────────┐ ┌────────────┐ ┌────────────┐
          │ Portfolio  │ │ Derivative │ │ Research   │
          │ Optimizer  │ │ Pricer     │ │ API        │
          │ (Python)   │ │ (Rust+Py)  │ │ (Jupyter)  │
          └────────────┘ └────────────┘ └────────────┘
                                ▲
                                │
                       ┌─────────────────┐
                       │  Backtest Engine│
                       │ (Python + Ray)  │
                       └─────────────────┘
                                ▲
                       ┌────────┴────────┐
                       │  Market Data    │
                       │  Service (Go)   │
                       └─────────────────┘
```

---

## Deployment

### Kubernetes (Helm)

```yaml
# services/*/k8s/deployment.yaml pattern
apiVersion: apps/v1
kind: Deployment
metadata:
  name: signal-engine
spec:
  replicas: 2
  template:
    spec:
      containers:
      - name: signal-engine
        image: crypto-risk/signal-engine:latest
        env:
        - name: KAFKA_BOOTSTRAP_SERVERS
          value: "kafka:9092"
        - name: DATABASE_URL
          valueFrom:
            secretKeyRef:
              name: crypto-risk-secrets
              key: database-url
        ports:
        - containerPort: 9090  # Prometheus metrics
        resources:
          requests:
            memory: "512Mi"
            cpu: "250m"
          limits:
            memory: "1Gi"
            cpu: "1000m"
```

### ServiceMonitors (Prometheus) & Ports

Each service exposes:
- **gRPC**: port `50051` (with gRPC reflection enabled)
- **Health & Prometheus Metrics**: port `9090` (`/health`, `/metrics`) with standardized metrics:
  - `*_requests_total` (Counter)
  - `*_latency_seconds` (Histogram)
  - `*_errors_total` (Counter)
  - Service-specific gauges (portfolio_beta, hedge_cost_bps, etc.)

### Conventions & Wire Formats
- **Downside Crypto-Beta Convention**: `beta_crypto` measures downside sensitivity to cryptographic break events; portfolio optimization constrains `beta_crypto <= max_crypto_beta` (non-negative cap on downside exposure).
- **Kafka Payloads**: Inter-service Kafka topics use binary Protobuf serialization (`application/x-protobuf`) defined in `schemas/proto/`.

### Infrastructure

| Component | Technology | Purpose |
|-----------|------------|---------|
| Message Bus | Apache Kafka (Strimzi) | Event streaming, exactly-once |
| Time-series DB | TimescaleDB | Signals, market data, backtests |
| Object Storage | MinIO (S3-compatible) | Models, datasets, results |
| Cache/Rate Limit | Redis | Sessions, rate limiting |
| Service Mesh | Istio | mTLS, traffic management |
| Observability | Prometheus/Grafana/Tempo/Loki | Metrics, traces, logs |
| Orchestration | Kubernetes + Helm | Deployment, scaling |

---

## Testing

### Unit Tests

```bash
# Python services
cd services/signal-engine && pytest python/tests/
cd services/portfolio-optimizer && pytest tests/
cd services/backtest-engine && pytest tests/
cd services/research-api && pytest tests/

# Rust services
cd services/derivative-pricer && cargo test
cd services/ingestion-service && cargo test

# Go services
cd services/alerting-service && go test ./...
cd services/market-data-service && go test ./...
```

### Integration Tests

```bash
# Rust integration tests
cd services/derivative-pricer && cargo test --test integration_test
cd services/ingestion-service && cargo test --test integration_test

# E2E tests (requires infrastructure)
cd tests/e2e && pytest test_full_pipeline.py test_signal_to_alert.py
```

### Key Test Files

| Test | Purpose |
|------|---------|
| `tests/backtest/test_lookahead_bias.py` | Validates point-in-time enforcement |
| `tests/portfolio/test_cryptographic_beta.py` | Beta estimation accuracy |
| `tests/signal/test_bayesian_update.py` | Bayesian posterior convergence |
| `tests/ingestion/test_dedup.py` | SimHash dedup correctness |
| `tests/research/test_notebook_execution.py` | Jupyter kernel integration |

---

## Configuration

### Environment Variables (per service)

```bash
# Signal Engine
KAFKA_BOOTSTRAP_SERVERS=kafka:9092
KAFKA_INPUT_TOPIC=cryptanalytic.events.v1
KAFKA_OUTPUT_TOPIC=signals.v1
DATABASE_URL=postgresql://user:pass@timescaledb:5432/cryptorisk
BASE_PRIOR_ALPHA=1.0
BASE_PRIOR_BETA=99.0
MODEL_VERSION=heuristic-v1
PROMETHEUS_PORT=9090

# Portfolio Optimizer
DATABASE_URL=postgresql://...
REDIS_URL=redis://localhost:6379/0
DEFAULT_MAX_CRYPTO_BETA=0.3
DEFAULT_MAX_WEIGHT=0.5
DEFAULT_MIN_EXPECTED_RETURN=0.05
DEFAULT_MAX_HEDGE_COST_BPS=200

# Backtest Engine
TIMESCALEDB_URL=postgresql://...
KAFKA_BROKERS=kafka:9092
MARKET_DATA_GRPC=market-data-service:9091
MINIO_ENDPOINT=minio:9000
RAY_ADDRESS=ray://ray-head:10001

# Derivative Pricer (via Python)
# Uses same DATABASE_URL, KAFKA_BROKERS as other services
```

---

## Monitoring & Observability

### Key Dashboards

1. **Signal Pipeline**: Event ingestion rate, signal generation latency, Bayesian posterior per curve
2. **Portfolio Risk**: Portfolio crypto beta, CVaR, hedge costs, optimization success rate
3. **Backtest Health**: Scheduled run completion, Sharpe/Sortino trends, lookahead bias checks
4. **Derivative Pricing**: Monte Carlo convergence, pricing latency, Greeks stability
5. **Infrastructure**: Kafka lag, TimescaleDB hypertables, Ray cluster utilization

### Critical Alerts

| Alert | Condition | Severity |
|-------|-----------|----------|
| SignalStaleness | No signal for secp256k1 in 6h | critical |
| IngestionLag | Kafka consumer lag > 1000 | high |
| OptimizationFail | Portfolio optimizer infeasible > 3x in hour | high |
| BacktestLookahead | LookaheadBiasError raised | critical |
| MarketDataGap | No ticks from Binance in 5min | high |

---

## Security

- **mTLS**: Istio mutual TLS for all service-to-service communication
- **Secrets**: External-secrets operator with HashiCorp Vault / AWS Secrets Manager
- **Network Policies**: Kubernetes NetworkPolicies restrict pod-to-pod communication
- **Rate Limiting**: Redis-backed sliding window at API Gateway
- **Audit Logging**: All GraphQL mutations logged with user ID, timestamp, input hash

---

## Development Workflow

### Local Development

```bash
# 1. Start infrastructure
docker-compose -f docker-compose.yml up -d

# 2. Run services locally (example)
cd services/signal-engine
pip install -e python/
python -m signal_engine.main

# 3. Run tests
pytest services/signal-engine/python/tests/

# 4. Build Docker images
docker build -t crypto-risk/signal-engine:dev services/signal-engine/
```

### Adding a New Factor

1. Add method to appropriate library in `services/research-api/src/research_api/factors/`
2. Register in `_factor_methods` dict
3. Add SQL query if database-backed
4. Write test in `tests/research/test_factors.py`
5. Document in `docs/user-guide/`

### Adding a New Strategy

1. Create class extending `Strategy` in `services/backtest-engine/src/backtest_engine/strategies.py`
2. Implement `on_signal(self, signal, data) -> Order | None`
3. Register in `ray_runner.py` strategy_map
4. Add to scheduled backtests in `main.py`
5. Write test in `tests/backtest/test_strategies.py`

---

## Performance Benchmarks

| Operation | Target | Implementation |
|-----------|--------|----------------|
| Event ingestion | 10k events/sec | Rust + Kafka transactions |
| Signal generation | <100ms/event | Python async + batch processing |
| Portfolio optimization | <5s (50 assets) | CVXPY + ECOS, scenario reduction |
| Monte Carlo pricing | <2s (100k paths) | Rust parallel + control variates |
| Backtest (1yr, daily) | <30s | Ray distributed, 4 shards |
| Market data throughput | 50k ticks/sec | Go goroutines + batched writes |

---

## Future Work

1. **Model Ensembling**: Combine heuristic, Bayesian, and ML-based signal models
2. **Alternative Data**: On-chain metrics, GitHub commit analysis, patent filings
3. **Real-time Hedging**: Automated execution via broker APIs
4. **Regulatory Reporting**: MiFID II transaction reporting, CFTC large trader
5. **Quantum Risk**: Post-quantum migration timeline modeling

---

## License

Proprietary - Crypto Risk Platform Team