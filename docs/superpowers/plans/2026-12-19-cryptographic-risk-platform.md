# Cryptographic Risk Investment Platform Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a 10-service polyglot microservices platform that monitors cryptanalytic preprints, quantifies ECC break risk, generates trading signals, provides hedging/derivative tools, and exposes a research API for quant researchers.

**Architecture:** Polyglot microservices (Rust, Go, Python, TypeScript) on Kubernetes with Kafka event bus, TimescaleDB for time-series data, Redis for caching/queues. Services communicate via gRPC/GraphQL. GitOps deployment with ArgoCD.

**Tech Stack:** Rust (ingestion, derivative pricing), Go (market data, alerting), Python (signal engine, backtest, portfolio optimizer, research API), TypeScript/Node (API gateway), Kafka, TimescaleDB, Redis, MinIO, Kubernetes, Istio, Prometheus/Grafana/Tempo/Loki.

**Spec:** `docs/superpowers/specs/2026-12-19-cryptographic-risk-platform-design.md`

## Global Constraints

- **Latency:** Preprint-to-alert < 5 minutes; signal-to-API < 100ms
- **Data Sources:** arXiv API, IACR ePrint RSS, NIST PQC mailing list, GitHub security advisories, crypto Twitter/X, exchange WebSockets
- **Regulatory:** No investment advice; signals are research only
- **Scalability:** 10k events/day ingestion; 1k concurrent API clients; 100 parallel backtests
- **Auditability:** All signals, model versions, data snapshots immutable and queryable
- **Cost:** < $5k/mo infrastructure at MVP scale
- **Python Version:** 3.11+
- **Rust Version:** 1.75+
- **Go Version:** 1.22+
- **Node Version:** 20 LTS
- **Kubernetes:** 1.28+

## Review Focus

1. **Ingestion Deduplication:** Same preprint appearing on arXiv + ePrint + Twitter must not generate duplicate signals — test with identical title/abstract from multiple sources
2. **Point-in-Time Backtesting:** Backtest engine must not use future market data or future signals — test with lookahead bias detection
3. **Signal Credibility Weighting:** Low-credibility sources (Twitter) must not dominate high-credibility (IACR) — test with mixed-source event batch
4. **API Rate Limiting:** Burst traffic from webhook retries must not exhaust rate limits — test with 1000 req/s burst
5. **Model Version Immutability:** Once a signal is stored with model_version, it must never be overwritten — test with concurrent signal writes

---

### Task 1: Infrastructure Foundation (M0)

**Files:**
- Create: `infra/kubernetes/base/namespace.yaml`
- Create: `infra/kubernetes/base/network-policy.yaml`
- Create: `infra/kubernetes/kafka/kafka-cluster.yaml`
- Create: `infra/kubernetes/kafka/kafka-topics.yaml`
- Create: `infra/kubernetes/timescaledb/timescaledb-statefulset.yaml`
- Create: `infra/kubernetes/timescaledb/timescaledb-service.yaml`
- Create: `infra/kubernetes/redis/redis-cluster.yaml`
- Create: `infra/kubernetes/minio/minio-statefulset.yaml`
- Create: `infra/kubernetes/istio/gateway.yaml`
- Create: `infra/kubernetes/istio/virtual-services.yaml`
- Create: `infra/kubernetes/monitoring/prometheus.yaml`
- Create: `infra/kubernetes/monitoring/grafana.yaml`
- Create: `infra/kubernetes/monitoring/tempo.yaml`
- Create: `infra/kubernetes/monitoring/loki.yaml`
- Create: `infra/argo/applications.yaml`
- Create: `infra/docker/docker-compose.dev.yml` (local dev stack)
- Create: `infra/scripts/bootstrap.sh`
- Create: `infra/scripts/verify-infra.sh`
- Test: `tests/infra/test_bootstrap.py`

**Interfaces:**
- Consumes: None (foundation)
- Produces: Running Kubernetes cluster with Kafka, TimescaleDB, Redis, MinIO, Istio, monitoring stack

- [ ] **Step 1: Write failing infrastructure test**

```python
# tests/infra/test_bootstrap.py
def test_kubernetes_cluster_ready(k8s_client):
    nodes = k8s_client.list_node()
    assert len(nodes.items) >= 3
    for node in nodes.items:
        assert any(c.status == "True" for c in node.status.conditions if c.type == "Ready")

def test_kafka_topics_exist(kafka_admin):
    topics = kafka_admin.list_topics()
    required = ["cryptanalytic.events.v1", "signals.v1", "market.ticks.v1", "alerts.v1"]
    for topic in required:
        assert topic in topics

def test_timescaledb_hypertables_exist(db_conn):
    tables = db_conn.execute("SELECT hypertable_name FROM timescaledb_information.hypertables").fetchall()
    assert ("cryptanalytic_events",) in tables
    assert ("signals",) in tables
    assert ("market_ticks",) in tables

def test_prometheus_scrapes_targets(prometheus_client):
    targets = prometheus_client.get_targets()
    active = [t for t in targets if t["health"] == "up"]
    assert len(active) >= 10  # all services + infra
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/infra/test_bootstrap.py -v`
Expected: FAIL — cluster not yet provisioned

- [ ] **Step 3: Implement infrastructure manifests**

Create all Kubernetes manifests per `infra/kubernetes/` structure above. Key configurations:

**Kafka Topics** (`kafka-topics.yaml`):
```yaml
apiVersion: kafka.strimzi.io/v1beta2
kind: KafkaTopic
metadata:
  name: cryptanalytic.events.v1
  labels:
    strimzi.io/cluster: crypto-risk-kafka
spec:
  partitions: 12
  replicas: 3
  config:
    retention.ms: 604800000  # 7 days
    cleanup.policy: delete
---
# Repeat for signals.v1, market.ticks.v1, alerts.v1
```

**TimescaleDB Init** (init container SQL):
```sql
CREATE EXTENSION IF NOT EXISTS timescaledb;
CREATE TABLE cryptanalytic_events (...);
SELECT create_hypertable('cryptanalytic_events', 'published_at');
CREATE TABLE signals (...);
SELECT create_hypertable('signals', 'timestamp');
CREATE TABLE market_ticks (...);
SELECT create_hypertable('market_ticks', 'timestamp');
```

**Prometheus ServiceMonitors** for each service (port 9090/metrics)

- [ ] **Step 4: Run bootstrap and verify**

Run: `infra/scripts/bootstrap.sh && infra/scripts/verify-infra.sh`
Expected: All pods Running, Kafka topics created, TimescaleDB hypertables exist, Prometheus targets up

- [ ] **Step 5: Commit**

```bash
git add infra/ tests/infra/test_bootstrap.py
git commit -m "infra: provision k8s cluster with kafka, timescaledb, redis, minio, monitoring"
```

---

### Task 2: Ingestion Service - Rust (M1)

**Files:**
- Create: `services/ingestion-service/Cargo.toml`
- Create: `services/ingestion-service/src/main.rs`
- Create: `services/ingestion-service/src/arxiv.rs`
- Create: `services/ingestion-service/src/eprint.rs`
- Create: `services/ingestion-service/src/nist.rs`
- Create: `services/ingestion-service/src/github.rs`
- Create: `services/ingestion-service/src/twitter.rs`
- Create: `services/ingestion-service/src/kafka_producer.rs`
- Create: `services/ingestion-service/src/models.rs`
- Create: `services/ingestion-service/src/dedup.rs`
- Create: `services/ingestion-service/src/config.rs`
- Create: `services/ingestion-service/Dockerfile`
- Create: `services/ingestion-service/k8s/deployment.yaml`
- Create: `services/ingestion-service/k8s/service.yaml`
- Create: `services/ingestion-service/k8s/servicemonitor.yaml`
- Test: `services/ingestion-service/tests/integration_test.rs`
- Test: `tests/ingestion/test_dedup.py`

**Interfaces:**
- Consumes: Kafka cluster (from Task 1), external APIs (arXiv, ePrint, NIST, GitHub, Twitter)
- Produces: `CryptanalyticEvent` messages to Kafka topic `cryptanalytic.events.v1`

- [ ] **Step 1: Write failing tests**

```rust
// services/ingestion-service/tests/integration_test.rs
#[tokio::test]
async fn test_arxiv_fetch_parses_correctly() {
    let client = ArxivClient::new();
    let events = client.fetch_recent("cryptography").await.unwrap();
    assert!(!events.is_empty());
    for event in events {
        assert!(!event.event_id.is_nil());
        assert!(!event.title.is_empty());
        assert!(event.published_at > 0);
    }
}

#[tokio::test]
async fn test_deduplication_removes_duplicates() {
    let dedup = DedupEngine::new(DedupConfig::default());
    let event1 = create_test_event("Same Title", "Same abstract");
    let event2 = create_test_event("Same Title", "Same abstract");
    dedup.process(event1).await.unwrap();
    let result = dedup.process(event2).await.unwrap();
    assert!(result.is_none()); // duplicate returns None
}
```

```python
# tests/ingestion/test_dedup.py
def test_cross_source_deduplication(kafka_consumer, kafka_producer):
    """Same preprint on arXiv + ePrint + Twitter produces single event"""
    event = CryptanalyticEvent(
        title="Elliptic Curve Discrete Logarithms in L[1/2, 2] Time",
        abstract="We present an algorithm...",
        source="arxiv",
        url="https://arxiv.org/abs/2612.03048v1",
    )
    # Publish from 3 sources
    for source in ["arxiv", "eprint", "twitter"]:
        event.source = source
        kafka_producer.send("cryptanalytic.events.v1", event)
    
    # Consume - should get exactly 1 after dedup window
    time.sleep(10)
    events = kafka_consumer.consume(timeout=5)
    assert len(events) == 1
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cargo test -p ingestion-service` and `pytest tests/ingestion/test_dedup.py -v`
Expected: FAIL — service not implemented

- [ ] **Step 3: Implement ingestion service**

**Key Implementation Points:**

`models.rs` — Protobuf-compatible structs:
```rust
#[derive(Serialize, Deserialize, Clone, Debug)]
pub struct CryptanalyticEvent {
    pub event_id: Uuid,
    pub source: Source,
    pub title: String,
    pub abstract_text: String,
    pub authors: Vec<String>,
    pub url: String,
    pub published_at: i64,
    pub curves: Vec<String>,
    pub claim_type: ClaimType,
    pub claimed_constant: Option<f64>,
    pub previous_constant: Option<f64>,
    pub metadata: HashMap<String, String>,
}
```

`dedup.rs` — Content-based deduplication using SimHash + title/abstract similarity:
```rust
pub struct DedupEngine {
    recent: LruCache<SimHash, i64>,  // hash -> timestamp
    config: DedupConfig,
}

impl DedupEngine {
    pub async fn process(&mut self, event: CryptanalyticEvent) -> Option<CryptanalyticEvent> {
        let hash = self.compute_simhash(&event);
        if let Some(&ts) = self.recent.get(&hash) {
            if Utc::now().timestamp_millis() - ts < self.config.window_ms {
                return None; // duplicate
            }
        }
        self.recent.put(hash, Utc::now().timestamp_millis());
        Some(event)
    }
}
```

`arxiv.rs` — ArXiv API client with rate limiting (1 req/3s):
```rust
pub struct ArxivClient {
    client: reqwest::Client,
    rate_limiter: RateLimiter,
}

impl ArxivClient {
    pub async fn fetch_recent(&self, category: &str) -> Result<Vec<CryptanalyticEvent>> {
        let url = format!("http://export.arxiv.org/api/query?search_query=cat:{}+AND+submittedDate:[{}]&max_results=100", 
            category, (Utc::now() - Duration::days(1)).format("%Y%m%d"));
        // parse Atom XML, map to CryptanalyticEvent
    }
}
```

Similar for `eprint.rs` (RSS), `nist.rs` (mailing list archive), `github.rs` (Security Advisories API), `twitter.rs` (X API v2 filtered stream).

`kafka_producer.rs` — Async producer with exactly-once semantics:
```rust
let producer = FutureProducer::new(
    ClientConfig::new()
        .set("bootstrap.servers", &config.kafka_brokers)
        .set("transactional.id", &format!("ingestion-{}", Uuid::new_v4()))
        .set("enable.idempotence", "true")
        .set("acks", "all")
        .create()?;
producer.init_transactions(Duration::from_secs(10))?;
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cargo test -p ingestion-service -- --nocapture` and `pytest tests/ingestion/test_dedup.py -v`
Expected: PASS

- [ ] **Step 5: Build Docker image and deploy**

Run: `docker build -t crypto-risk/ingestion-service:latest services/ingestion-service && kubectl apply -f services/ingestion-service/k8s/`

- [ ] **Step 6: Commit**

```bash
git add services/ingestion-service/ tests/ingestion/
git commit -m "ingestion-service: implement multi-source preprint ingestion with deduplication"
```

---

### Task 3: Signal Engine - Python (M1)

**Files:**
- Create: `services/signal-engine/pyproject.toml`
- Create: `services/signal-engine/src/signal_engine/__init__.py`
- Create: `services/signal-engine/src/signal_engine/consumer.py`
- Create: `services/signal-engine/src/signal_engine/scoring.py`
- Create: `services/signal-engine/src/signal_engine/models.py`
- Create: `services/signal-engine/src/signal_engine/kafka_producer.py`
- Create: `services/signal-engine/src/signal_engine/config.py`
- Create: `services/signal-engine/src/signal_engine/database.py`
- Create: `services/signal-engine/Dockerfile`
- Create: `services/signal-engine/k8s/deployment.yaml`
- Create: `services/signal-engine/k8s/servicemonitor.yaml`
- Test: `services/signal-engine/tests/test_scoring.py`
- Test: `tests/signal/test_bayesian_update.py`

**Interfaces:**
- Consumes: `CryptanalyticEvent` from Kafka `cryptanalytic.events.v1`
- Produces: `Signal` messages to Kafka `signals.v1`, writes to TimescaleDB `signals` table

- [ ] **Step 1: Write failing tests**

```python
# services/signal-engine/tests/test_scoring.py
import pytest
from signal_engine.scoring import HeuristicScorer, SourceCredibility

def test_source_credibility_weights():
    scorer = HeuristicScorer()
    assert scorer.credibility(SourceCredibility.IACR) == 0.9
    assert scorer.credibility(SourceCredibility.ARXIV) == 0.8
    assert scorer.credibility(SourceCredibility.NIST) == 0.95
    assert scorer.credibility(SourceCredibility.GITHUB) == 0.6
    assert scorer.credibility(SourceCredibility.TWITTER) == 0.3

def test_constant_delta_scoring():
    scorer = HeuristicScorer()
    # Kiltz: 3.46 -> 2.0 = 42% drop
    score = scorer.score_constant_delta(3.46, 2.0)
    assert 0.7 < score < 0.9  # significant drop
    
    # Minor improvement: 3.46 -> 3.2 = 7% drop
    score = scorer.score_constant_delta(3.46, 3.2)
    assert 0.2 < score < 0.4

def test_composite_signal_generation():
    scorer = HeuristicScorer()
    event = CryptanalyticEvent(
        source="eprint",
        claim_type="bound_improvement",
        claimed_constant=2.0,
        previous_constant=3.46,
        curves=["secp256k1", "P-256"],
    )
    signal = scorer.generate_signal(event)
    assert signal.break_prob_1y > 0.1  # non-trivial
    assert signal.break_prob_5y > signal.break_prob_1y
    assert signal.confidence > 0.5
```

```python
# tests/signal/test_bayesian_update.py
def test_bayesian_updating_increases_probability_on_repeated_evidence():
    """Multiple independent bound improvements should increase break probability"""
    prior = BetaPrior(alpha=1, beta=99)  # 1% prior
    updater = BayesianUpdater(prior)
    
    # First event: Zhang sqrt(12) -> 3.46
    event1 = CryptanalyticEvent(claimed_constant=3.46, previous_constant=None, source="eprint")
    post1 = updater.update(event1)
    
    # Second event: Kiltz 3.46 -> 2.0 (independent)
    event2 = CryptanalyticEvent(claimed_constant=2.0, previous_constant=3.46, source="eprint")
    post2 = updater.update(event2)
    
    assert post2.mean() > post1.mean()  # probability increased
    assert post2.variance() < prior.variance()  # uncertainty decreased
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest services/signal-engine/tests/test_scoring.py -v` and `pytest tests/signal/test_bayesian_update.py -v`
Expected: FAIL — module not found

- [ ] **Step 3: Implement signal engine**

**Key Implementation Points:**

`scoring.py` — Heuristic + Bayesian scoring:
```python
class SourceCredibility(Enum):
    IACR = 0.9
    ARXIV = 0.8
    NIST = 0.95
    GITHUB = 0.6
    TWITTER = 0.3

class HeuristicScorer:
    CLAIM_TYPE_WEIGHTS = {
        "bound_improvement": 0.7,
        "practical_attack": 0.9,
        "implementation": 0.8,
    }
    
    def score_constant_delta(self, prev: float, claimed: float) -> float:
        if prev is None or prev == 0:
            return 0.5
        delta_pct = (prev - claimed) / prev
        return min(0.95, 0.3 + delta_pct * 1.5)  # saturates at 95%
    
    def generate_signal(self, event: CryptanalyticEvent) -> Signal:
        source_weight = SourceCredibility[event.source.upper()].value
        claim_weight = self.CLAIM_TYPE_WEIGHTS.get(event.claim_type, 0.5)
        delta_score = self.score_constant_delta(event.previous_constant, event.claimed_constant)
        
        composite = (source_weight * 0.4 + claim_weight * 0.3 + delta_score * 0.3)
        
        # Map to break probability (calibrated heuristically)
        break_prob_1y = min(0.8, composite * 0.4)
        break_prob_5y = min(0.95, composite * 0.7)
        
        return Signal(
            signal_id=uuid4(),
            timestamp=datetime.utcnow(),
            curve=event.curves[0] if event.curves else "secp256k1",
            break_prob_1y=break_prob_1y,
            break_prob_5y=break_prob_5y,
            expected_constant=event.claimed_constant,
            confidence=composite,
            evidence_ids=[event.event_id],
            model_version="heuristic-v1",
        )
```

`consumer.py` — Kafka consumer with exactly-once:
```python
class SignalEngineConsumer:
    def __init__(self, config: Config):
        self.consumer = AIOKafkaConsumer(
            "cryptanalytic.events.v1",
            bootstrap_servers=config.kafka_brokers,
            group_id="signal-engine",
            enable_auto_commit=False,
            isolation_level="read_committed",
        )
        self.scorer = HeuristicScorer()
        self.producer = SignalProducer(config)
        self.db = Database(config)
    
    async def process(self):
        async for msg in self.consumer:
            event = CryptanalyticEvent.parse_raw(msg.value)
            signal = self.scorer.generate_signal(event)
            await self.producer.send(signal)
            await self.db.upsert_signal(signal)
            await self.consumer.commit()
```

`database.py` — TimescaleDB upsert with model version:
```python
UPSERT_SIGNAL = """
INSERT INTO signals (signal_id, timestamp, curve, break_prob_1y, break_prob_5y, 
                     expected_constant, confidence, evidence_ids, model_version)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
ON CONFLICT (signal_id) DO NOTHING  -- immutable once written
"""
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest services/signal-engine/tests/ -v` and `pytest tests/signal/ -v`
Expected: PASS

- [ ] **Step 5: Build and deploy**

Run: `docker build -t crypto-risk/signal-engine:latest services/signal-engine && kubectl apply -f services/signal-engine/k8s/`

- [ ] **Step 6: Commit**

```bash
git add services/signal-engine/ tests/signal/
git commit -m "signal-engine: implement heuristic + Bayesian scoring for cryptanalytic events"
```

---

### Task 4: Alerting Service - Go (M1)

**Files:**
- Create: `services/alerting-service/go.mod`
- Create: `services/alerting-service/main.go`
- Create: `services/alerting-service/internal/config/config.go`
- Create: `services/alerting-service/internal/kafka/consumer.go`
- Create: `services/alerting-service/internal/rules/engine.go`
- Create: `services/alerting-service/internal/notifiers/slack.go`
- Create: `services/alerting-service/internal/notifiers/email.go`
- Create: `services/alerting-service/internal/notifiers/pagerduty.go`
- Create: `services/alerting-service/internal/notifiers/telegram.go`
- Create: `services/alerting-service/internal/models.go`
- Create: `services/alerting-service/Dockerfile`
- Create: `services/alerting-service/k8s/deployment.yaml`
- Create: `services/alerting-service/k8s/servicemonitor.yaml`
- Test: `services/alerting-service/internal/rules/engine_test.go`

**Interfaces:**
- Consumes: `Signal` from Kafka `signals.v1`
- Produces: Alert notifications via Slack, Email, PagerDuty, Telegram

- [ ] **Step 1: Write failing tests**

```go
// services/alerting-service/internal/rules/engine_test.go
func TestRuleEngine_EvaluatesThresholds(t *testing.T) {
    engine := NewRuleEngine([]Rule{
        {Name: "high_break_prob_1y", Condition: `signal.break_prob_1y > 0.5`, Severity: "critical"},
        {Name: "constant_drop", Condition: `signal.expected_constant < 2.5`, Severity: "warning"},
    })
    
    signal := Signal{BreakProb1Y: 0.6, ExpectedConstant: 2.0}
    alerts := engine.Evaluate(signal)
    
    assert.Len(t, alerts, 2)
    assert.Equal(t, "critical", alerts[0].Severity)
}

func TestRuleEngine_DeduplicatesAlerts(t *testing.T) {
    engine := NewRuleEngine([]Rule{
        {Name: "test", Condition: `signal.break_prob_1y > 0.5`, Severity: "critical", Cooldown: 1 * time.Hour},
    })
    
    signal := Signal{BreakProb1Y: 0.6}
    engine.Evaluate(signal)
    alerts := engine.Evaluate(signal) // same signal within cooldown
    
    assert.Len(t, alerts, 0) // deduplicated
}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `go test ./services/alerting-service/... -v`
Expected: FAIL — not implemented

- [ ] **Step 3: Implement alerting service**

**Key Implementation Points:**

`models.go`:
```go
type Signal struct {
    SignalID        string    `json:"signal_id"`
    Timestamp       time.Time `json:"timestamp"`
    Curve           string    `json:"curve"`
    BreakProb1Y     float64   `json:"break_prob_1y"`
    BreakProb5Y     float64   `json:"break_prob_5y"`
    ExpectedConstant float64  `json:"expected_constant"`
    Confidence      float64   `json:"confidence"`
    EvidenceIDs     []string  `json:"evidence_ids"`
    ModelVersion    string    `json:"model_version"`
}

type Rule struct {
    Name       string
    Condition  string  // CEL expression
    Severity   string  // "info", "warning", "critical"
    Cooldown   time.Duration
}
```

`engine.go` — CEL-based rule evaluation:
```go
import "github.com/google/cel-go/cel"

type RuleEngine struct {
    rules    []Rule
    env      *cel.Env
    lastFire map[string]time.Time
}

func NewRuleEngine(rules []Rule) *RuleEngine {
    env, _ := cel.NewEnv(
        cel.Variable("signal", cel.ObjectType("github.com/crypto-risk/alerting-service.Signal")),
    )
    return &RuleEngine{rules: rules, env: env, lastFire: make(map[string]time.Time)}
}

func (e *RuleEngine) Evaluate(signal Signal) []Alert {
    var alerts []Alert
    for _, rule := range e.rules {
        if e.inCooldown(rule.Name) {
            continue
        }
        prog, _ := e.env.Program(e.env.MustCompile(rule.Condition))
        out, _, _ := prog.Eval(map[string]interface{}{"signal": signal})
        if out.Value().(bool) {
            alerts = append(alerts, Alert{Rule: rule.Name, Signal: signal, Severity: rule.Severity})
            e.lastFire[rule.Name] = time.Now()
        }
    }
    return alerts
}
```

Notifiers implement a common interface:
```go
type Notifier interface {
    Send(ctx context.Context, alert Alert) error
}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `go test ./services/alerting-service/... -v`
Expected: PASS

- [ ] **Step 5: Build and deploy**

Run: `docker build -t crypto-risk/alerting-service:latest services/alerting-service && kubectl apply -f services/alerting-service/k8s/`

- [ ] **Step 6: Commit**

```bash
git add services/alerting-service/
git commit -m "alerting-service: implement CEL-based rule engine with multi-channel notifications"
```

---

### Task 5: Market Data Service - Go (M2)

**Files:**
- Create: `services/market-data-service/go.mod`
- Create: `services/market-data-service/main.go`
- Create: `services/market-data-service/internal/config/config.go`
- Create: `services/market-data-service/internal/exchanges/binance.go`
- Create: `services/market-data-service/internal/exchanges/coinbase.go`
- Create: `services/market-data-service/internal/exchanges/deribit.go`
- Create: `services/market-data-service/internal/kafka/producer.go`
- Create: `services/market-data-service/internal/grpc/server.go`
- Create: `services/market-data-service/internal/storage/timescaledb.go`
- Create: `services/market-data-service/internal/models.go`
- Create: `services/market-data-service/Dockerfile`
- Create: `services/market-data-service/k8s/deployment.yaml`
- Create: `services/market-data-service/k8s/service.yaml`
- Create: `services/market-data-service/k8s/servicemonitor.yaml`
- Test: `services/market-data-service/internal/exchanges/binance_test.go`

**Interfaces:**
- Consumes: Exchange WebSocket feeds (Binance, Coinbase, Deribit)
- Produces: `MarketTick` to Kafka `market.ticks.v1`, serves via gRPC for backtest engine

- [ ] **Step 1: Write failing tests**

```go
// services/market-data-service/internal/exchanges/binance_test.go
func TestBinanceWebsocket_ParsesTradeEvents(t *testing.T) {
    server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
        // Simulate Binance trade stream
        w.Header().Set("Content-Type", "application/json")
        fmt.Fprintf(w, `{"e":"trade","E":123456789,"s":"BTCUSDT","t":12345,"p":"50000.00","q":"0.1","T":123456789}`)
    }))
    defer server.Close()
    
    client := NewBinanceClient(server.URL)
    ticks := client.ConnectAndCollect(context.Background(), 5)
    
    assert.Len(t, ticks, 5)
    assert.Equal(t, "BTCUSDT", ticks[0].Symbol)
    assert.Equal(t, 50000.0, ticks[0].Last)
}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `go test ./services/market-data-service/... -v`
Expected: FAIL

- [ ] **Step 3: Implement market data service**

**Key Implementation Points:**

WebSocket clients with auto-reconnect, exponential backoff:
```go
type BinanceClient struct {
    url      string
    symbols  []string
    reconnect backoff.BackOff
    ticks    chan MarketTick
}

func (c *BinanceClient) ConnectAndCollect(ctx context.Context, maxTicks int) []MarketTick {
    // Dial WebSocket, subscribe to @trade streams, parse JSON, emit MarketTick
}
```

gRPC service for historical queries:
```protobuf
service MarketData {
  rpc GetTicks(GetTicksRequest) returns (stream MarketTick);
  rpc GetLatestTick(GetLatestTickRequest) returns (MarketTick);
}
```

TimescaleDB continuous aggregates for OHLCV:
```sql
CREATE MATERIALIZED VIEW ohlcv_1m
WITH (timescaledb.continuous) AS
SELECT time_bucket('1 minute', timestamp) AS bucket,
       symbol,
       first(last, timestamp) AS open,
       max(last) AS high,
       min(last) AS low,
       last(last, timestamp) AS close,
       sum(volume) AS volume
FROM market_ticks
GROUP BY bucket, symbol;
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `go test ./services/market-data-service/... -v`
Expected: PASS

- [ ] **Step 5: Build and deploy**

Run: `docker build -t crypto-risk/market-data-service:latest services/market-data-service && kubectl apply -f services/market-data-service/k8s/`

- [ ] **Step 6: Commit**

```bash
git add services/market-data-service/
git commit -m "market-data-service: implement multi-exchange WebSocket ingestion with gRPC query API"
```

---

### Task 6: Backtest Engine - Python + Ray (M2)

**Files:**
- Create: `services/backtest-engine/pyproject.toml`
- Create: `services/backtest-engine/src/backtest_engine/__init__.py`
- Create: `services/backtest-engine/src/backtest_engine/engine.py`
- Create: `services/backtest-engine/src/backtest_engine/strategies.py`
- Create: `services/backtest-engine/src/backtest_engine/data.py`
- Create: `services/backtest-engine/src/backtest_engine/metrics.py`
- Create: `services/backtest-engine/src/backtest_engine/ray_runner.py`
- Create: `services/backtest-engine/src/backtest_engine/config.py`
- Create: `services/backtest-engine/Dockerfile`
- Create: `services/backtest-engine/k8s/deployment.yaml`
- Create: `services/backtest-engine/k8s/servicemonitor.yaml`
- Test: `services/backtest-engine/tests/test_engine.py`
- Test: `services/backtest-engine/tests/test_strategies.py`
- Test: `tests/backtest/test_lookahead_bias.py`

**Interfaces:**
- Consumes: Historical signals (from TimescaleDB `signals`), historical market data (from TimescaleDB `market_ticks` / market-data-service gRPC)
- Produces: Backtest results (metrics, equity curves, trades) to MinIO + TimescaleDB `backtest_results`

- [ ] **Step 1: Write failing tests**

```python
# services/backtest-engine/tests/test_engine.py
def test_backtest_rejects_lookahead_bias():
    """Engine must fail if strategy accesses future data"""
    engine = BacktestEngine()
    
    class LookaheadStrategy(Strategy):
        def on_signal(self, signal, data):
            # This accesses future market data - should be caught
            future_price = data.loc[signal.timestamp + timedelta(days=1), 'close']
            return Order(side='buy' if future_price > data.loc[signal.timestamp, 'close'] else 'sell')
    
    with pytest.raises(LookaheadBiasError):
        engine.run(LookaheadStrategy(), start_date, end_date)

def test_event_driven_momentum_strategy():
    engine = BacktestEngine()
    strategy = EventDrivenMomentumStrategy(
        entry_threshold=0.3,  # break_prob_1y > 0.3
        exit_threshold=0.1,
        position_size=0.1,
    )
    results = engine.run(strategy, "2026-01-01", "2026-12-31")
    
    assert results.sharpe > 0  # baseline
    assert results.max_drawdown < 0.5
    assert len(results.trades) > 0
```

```python
# tests/backtest/test_lookahead_bias.py
def test_point_in_time_data_access(backtest_engine, sample_signals, sample_market_data):
    """Verify backtest only uses data available at signal timestamp"""
    class SpyStrategy(Strategy):
        accessed_timestamps = []
        
        def on_signal(self, signal, data):
            self.accessed_timestamps.append(data.index.max())
            return Order(side='hold')
    
    strategy = SpyStrategy()
    backtest_engine.run(strategy, start, end)
    
    # All accessed data timestamps must be <= signal timestamp
    for accessed_ts, signal_ts in zip(strategy.accessed_timestamps, signal_timestamps):
        assert accessed_ts <= signal_ts + timedelta(minutes=1)  # small tolerance for same-bar
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest services/backtest-engine/tests/ -v` and `pytest tests/backtest/ -v`
Expected: FAIL

- [ ] **Step 3: Implement backtest engine**

**Key Implementation Points:**

`engine.py` — Point-in-time enforcement:
```python
class BacktestEngine:
    def __init__(self, config: Config):
        self.config = config
        self.market_data = MarketDataProvider(config)
        self.signals = SignalProvider(config)
    
    def run(self, strategy: Strategy, start: datetime, end: datetime) -> BacktestResult:
        # Load all signals in date range
        signals = self.signals.get_range(start, end)
        
        # For each signal, provide market data UP TO signal timestamp only
        portfolio = Portfolio(initial_cash=self.config.initial_cash)
        
        for signal in signals:
            # Point-in-time market data: only data with timestamp <= signal.timestamp
            market_snapshot = self.market_data.get_as_of(signal.timestamp, lookback_days=252)
            
            # Strategy sees only historical data
            order = strategy.on_signal(signal, market_snapshot)
            
            if order:
                fill = self.execute_order(order, signal.timestamp)
                portfolio.update(fill)
        
        return self.compute_metrics(portfolio)
```

`strategies.py` — Three core strategies:
```python
class EventDrivenMomentumStrategy(Strategy):
    """Long vol / short BTC on high-credibility bound improvements"""
    def __init__(self, entry_threshold: float, exit_threshold: float, position_size: float):
        self.entry_threshold = entry_threshold
        self.exit_threshold = exit_threshold
        self.position_size = position_size
        self.position = 0
    
    def on_signal(self, signal: Signal, data: MarketData) -> Optional[Order]:
        if signal.break_prob_1y > self.entry_threshold and self.position <= 0:
            self.position = -self.position_size  # short BTC / long vol
            return Order(side='sell', symbol='BTC-USD', size=self.position_size)
        elif signal.break_prob_1y < self.exit_threshold and self.position < 0:
            self.position = 0
            return Order(side='buy', symbol='BTC-USD', size=abs(self.position))

class MigrationArbitrageStrategy(Strategy):
    """Long PQC tokens / short ECC assets on NIST milestones"""
    def __init__(self, nist_milestone_weight: float):
        self.nist_weight = nist_milestone_weight
    
    def on_signal(self, signal: Signal, data: MarketData) -> Optional[Order]:
        if signal.claim_type == "nist_milestone" and signal.confidence > 0.7:
            return Order(side='buy', symbol='QRL-USD', size=self.nist_weight)

class TailHedgingStrategy(Strategy):
    """Permanent put spread funded by call premium"""
    def __init__(self, hedge_ratio: float):
        self.hedge_ratio = hedge_ratio
    
    def on_signal(self, signal: Signal, data: MarketData) -> Optional[Order]:
        # Dynamic hedge sizing based on break probability
        target_hedge = self.hedge_ratio * signal.break_prob_1y
        current_hedge = self.get_current_hedge_ratio()
        delta = target_hedge - current_hedge
        if abs(delta) > 0.01:
            return Order(side='buy' if delta > 0 else 'sell', 
                        symbol='BTC-USD-put', size=abs(delta))
```

`ray_runner.py` — Distributed backtesting:
```python
@ray.remote
def run_backtest_shard(strategy_config, start, end, shard_id):
    engine = BacktestEngine(config)
    strategy = instantiate_strategy(strategy_config)
    return engine.run(strategy, start, end)

def run_distributed_backtest(strategy_configs, start, end, n_shards=10):
    futures = [run_backtest_shard.remote(cfg, start, end, i) 
               for i, cfg in enumerate(strategy_configs)]
    return ray.get(futures)
```

`metrics.py` — Standard metrics:
```python
def compute_metrics(equity_curve: pd.Series, trades: List[Trade]) -> BacktestMetrics:
    returns = equity_curve.pct_change().dropna()
    sharpe = returns.mean() / returns.std() * np.sqrt(252)
    sortino = returns.mean() / returns[returns < 0].std() * np.sqrt(252)
    max_dd = (equity_curve / equity_curve.cummax() - 1).min()
    calmar = (equity_curve.iloc[-1] / equity_curve.iloc[0] - 1) / abs(max_dd)
    return BacktestMetrics(sharpe, sortino, max_dd, calmar, ...)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest services/backtest-engine/tests/ -v` and `pytest tests/backtest/ -v`
Expected: PASS

- [ ] **Step 5: Build and deploy**

Run: `docker build -t crypto-risk/backtest-engine:latest services/backtest-engine && kubectl apply -f services/backtest-engine/k8s/`

- [ ] **Step 6: Commit**

```bash
git add services/backtest-engine/ tests/backtest/
git commit -m "backtest-engine: implement point-in-time backtesting with 3 core strategies + Ray distribution"
```

---

### Task 7: Portfolio Optimizer - Python (M3)

**Files:**
- Create: `services/portfolio-optimizer/pyproject.toml`
- Create: `services/portfolio-optimizer/src/portfolio_optimizer/__init__.py`
- Create: `services/portfolio-optimizer/src/portfolio_optimizer/optimizer.py`
- Create: `services/portfolio-optimizer/src/portfolio_optimizer/risk_model.py`
- Create: `services/portfolio-optimizer/src/portfolio_optimizer/hedge.py`
- Create: `services/portfolio-optimizer/src/portfolio_optimizer/config.py`
- Create: `services/portfolio-optimizer/Dockerfile`
- Create: `services/portfolio-optimizer/k8s/deployment.yaml`
- Create: `services/portfolio-optimizer/k8s/servicemonitor.yaml`
- Test: `services/portfolio-optimizer/tests/test_optimizer.py`
- Test: `tests/portfolio/test_cryptographic_beta.py`

**Interfaces:**
- Consumes: Current signals (from TimescaleDB `signals`), current positions (via API), market covariance (from market-data-service)
- Produces: Optimal weights, hedge ratios, recommended trades

- [ ] **Step 1: Write failing tests**

```python
# services/portfolio-optimizer/tests/test_optimizer.py
def test_cvar_optimization_with_cryptographic_beta():
    optimizer = CVaROptimizer(confidence_level=0.95)
    
    # Assets: BTC, ETH, QRL, USD
    returns = generate_correlated_returns(n_assets=4, n_periods=1000)
    cryptographic_betas = np.array([1.2, 0.8, -0.5, 0.0])  # BTC high beta, QRL negative
    
    weights = optimizer.optimize(
        expected_returns=returns.mean(),
        covariance=returns.cov(),
        cryptographic_betas=cryptographic_betas,
        max_crypto_beta=0.3,
        max_weight=0.5,
    )
    
    # Portfolio cryptographic beta should be constrained
    portfolio_beta = np.dot(weights, cryptographic_betas)
    assert portfolio_beta <= 0.3 + 1e-6
    assert np.isclose(weights.sum(), 1.0)

def test_hedge_ratio_computation():
    optimizer = HedgeOptimizer()
    hedge = optimizer.compute_hedge(
        portfolio_value=10_000_000,
        portfolio_beta=1.2,
        break_prob_1y=0.15,
        max_hedge_cost_bps=200,
    )
    
    assert hedge.notional > 0
    assert hedge.cost_bps <= 200
    assert hedge.instrument in ["put_spread", "variance_swap", "digital_option"]
```

```python
# tests/portfolio/test_cryptographic_beta.py
def test_cryptographic_beta_estimation(historical_signals, historical_returns):
    """Cryptographic beta = covariance(asset_return, break_prob_change) / var(break_prob_change)"""
    estimator = CryptographicBetaEstimator(window_days=90)
    betas = estimator.estimate(historical_returns, historical_signals)
    
    # BTC should have positive beta (falls when break prob rises)
    assert betas['BTC'] > 0.5
    # Stablecoins should have near-zero beta
    assert abs(betas['USDC']) < 0.1
    # PQC tokens should have negative beta (rise when break prob rises)
    assert betas['QRL'] < 0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest services/portfolio-optimizer/tests/ -v` and `pytest tests/portfolio/ -v`
Expected: FAIL

- [ ] **Step 3: Implement portfolio optimizer**

**Key Implementation Points:**

`risk_model.py` — Cryptographic risk factor model:
```python
class CryptographicRiskModel:
    def __init__(self, lookback_days: int = 90):
        self.lookback_days = lookback_days
    
    def estimate_factor_loadings(self, returns: pd.DataFrame, signals: pd.DataFrame) -> pd.Series:
        """Regress asset returns on break probability changes"""
        # Align signals to return timestamps
        break_prob = signals.set_index('timestamp')['break_prob_1y'].resample('1D').last().ffill()
        break_prob_changes = break_prob.diff().dropna()
        
        betas = {}
        for asset in returns.columns:
            aligned = returns[asset].reindex(break_prob_changes.index).dropna()
            if len(aligned) > 30:
                model = sm.OLS(aligned, sm.add_constant(break_prob_changes.loc[aligned.index])).fit()
                betas[asset] = model.params[1]  # beta on break_prob_change
        return pd.Series(betas)
    
    def get_factor_covariance(self, returns: pd.DataFrame, betas: pd.Series) -> pd.DataFrame:
        """Factor covariance matrix: B * Var(f) * B' + D"""
        factor_var = returns.index.to_series().diff().dt.days.mean()  # placeholder
        B = betas.values.reshape(-1, 1)
        factor_cov = B @ B.T * factor_var
        idio_var = np.diag((returns - returns.mean()).var().values)
        return pd.DataFrame(factor_cov + idio_var, index=returns.columns, columns=returns.columns)
```

`optimizer.py` — CVaR optimization with cryptographic constraint:
```python
class CVaROptimizer:
    def __init__(self, confidence_level: float = 0.95):
        self.alpha = confidence_level
    
    def optimize(self, expected_returns, covariance, cryptographic_betas, 
                 max_crypto_beta: float, max_weight: float = 1.0) -> np.ndarray:
        n = len(expected_returns)
        w = cp.Variable(n)
        
        # CVaR formulation (Rockafellar & Uryasev)
        z = cp.Variable(n)
        var = cp.Variable()
        
        objective = cp.Minimize(var + 1/(1-self.alpha) * cp.sum(z) / n)
        
        constraints = [
            w @ expected_returns >= 0.05,  # min expected return
            cp.sum(w) == 1,
            w >= 0,
            w <= max_weight,
            w @ cryptographic_betas <= max_crypto_beta,  # KEY CONSTRAINT
            z >= -returns @ w - var,
            z >= 0,
        ]
        
        # Sample returns for CVaR (Monte Carlo)
        samples = np.random.multivariate_normal(expected_returns, covariance, 10000)
        
        prob = cp.Problem(objective, constraints)
        prob.solve(solver=cp.ECOS)
        
        return w.value
```

`hedge.py` — Hedge instrument selection:
```python
class HedgeOptimizer:
    def compute_hedge(self, portfolio_value: float, portfolio_beta: float,
                      break_prob_1y: float, max_hedge_cost_bps: float) -> HedgeRecommendation:
        # Required hedge notional = portfolio_value * portfolio_beta * break_prob_1y
        target_notional = portfolio_value * portfolio_beta * break_prob_1y
        
        # Select cheapest instrument meeting cost constraint
        instruments = {
            "put_spread": self.price_put_spread(target_notional),
            "variance_swap": self.price_variance_swap(target_notional),
            "digital_option": self.price_digital_option(target_notional),
        }
        
        viable = {k: v for k, v in instruments.items() if v.cost_bps <= max_hedge_cost_bps}
        best = min(viable.values(), key=lambda x: x.cost_bps)
        
        return HedgeRecommendation(
            instrument=best.instrument,
            notional=best.notional,
            cost_bps=best.cost_bps,
            expiry=best.expiry,
            strikes=best.strikes,
        )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest services/portfolio-optimizer/tests/ -v` and `pytest tests/portfolio/ -v`
Expected: PASS

- [ ] **Step 5: Build and deploy**

Run: `docker build -t crypto-risk/portfolio-optimizer:latest services/portfolio-optimizer && kubectl apply -f services/portfolio-optimizer/k8s/`

- [ ] **Step 6: Commit**

```bash
git add services/portfolio-optimizer/ tests/portfolio/
git commit -m "portfolio-optimizer: implement CVaR optimization with cryptographic beta constraint + hedge ratios"
```

---

### Task 8: Derivative Pricer - Rust + Python (M3)

**Files:**
- Create: `services/derivative-pricer/Cargo.toml`
- Create: `services/derivative-pricer/src/lib.rs`
- Create: `services/derivative-pricer/src/monte_carlo.rs`
- Create: `services/derivative-pricer/src/analytical.rs`
- Create: `services/derivative-pricer/src/models.rs`
- Create: `services/derivative-pricer/python/pricer.py`
- Create: `services/derivative-pricer/python/pyproject.toml`
- Create: `services/derivative-pricer/Dockerfile`
- Create: `services/derivative-pricer/k8s/deployment.yaml`
- Create: `services/derivative-pricer/k8s/servicemonitor.yaml`
- Test: `services/derivative-pricer/tests/integration_test.rs`
- Test: `services/derivative-pricer/python/tests/test_pricer.py`

**Interfaces:**
- Consumes: Current signals (break probabilities), market data (vol surfaces, rates), model parameters
- Produces: Derivative prices, greeks, scenario analyses

- [ ] **Step 1: Write failing tests**

```rust
// services/derivative-pricer/tests/integration_test.rs
#[test]
fn test_digital_break_option_pricing() {
    let params = DigitalOptionParams {
        notional: 1_000_000.0,
        expiry: 365.0,  // 1 year
        break_prob_1y: 0.15,
        risk_free_rate: 0.05,
    };
    
    let price = monte_carlo::price_digital_break_option(&params, 1_000_000);
    
    // Price should be approximately notional * break_prob * exp(-r*T)
    let expected = params.notional * params.break_prob_1y * (-params.risk_free_rate).exp();
    assert!((price - expected).abs() / expected < 0.05); // within 5% MC error
}

#[test]
fn test_catastrophe_bond_pricing() {
    let params = CatBondParams {
        principal: 10_000_000.0,
        coupon: 0.08,  // 8% coupon
        maturity: 3.0,
        break_prob_1y: 0.10,
        recovery_rate: 0.0,  // total loss on break
        risk_free_rate: 0.05,
    };
    
    let price = analytical::price_cat_bond(&params);
    
    // Price = PV(coupons) + PV(principal * survival_prob)
    let survival = (1.0 - params.break_prob_1y).powf(params.maturity);
    let expected_pv_coupons = params.coupon * params.principal * (1.0 - (-params.risk_free_rate * params.maturity).exp()) / params.risk_free_rate;
    let expected_pv_principal = params.principal * survival * (-params.risk_free_rate * params.maturity).exp();
    let expected = expected_pv_coupons + expected_pv_principal;
    
    assert!((price - expected).abs() / expected < 0.01);
}
```

```python
# services/derivative-pricer/python/tests/test_pricer.py
def test_variance_swap_on_break_prob():
    from derivative_pricer import price_variance_swap
    
    # Variance swap on break probability process
    strike = 0.04  # 20% annualized vol
    notional = 1_000_000
    maturity = 1.0
    
    price = price_variance_swap(strike, notional, maturity, break_prob_process="CIR")
    
    assert isinstance(price, float)
    assert price > -notional * 0.1  # bounded loss
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cargo test -p derivative-pricer` and `pytest services/derivative-pricer/python/tests/ -v`
Expected: FAIL

- [ ] **Step 3: Implement derivative pricer**

**Key Implementation Points:**

`models.rs` — Shared types:
```rust
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DigitalOptionParams {
    pub notional: f64,
    pub expiry: f64,  // years
    pub break_prob_1y: f64,
    pub risk_free_rate: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CatBondParams {
    pub principal: f64,
    pub coupon: f64,
    pub maturity: f64,
    pub break_prob_1y: f64,
    pub recovery_rate: f64,
    pub risk_free_rate: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct VarianceSwapParams {
    pub strike: f64,
    pub notional: f64,
    pub maturity: f64,
    pub break_prob_process: BreakProbProcess,  // CIR, OU, GBM
    pub kappa: f64,    // mean reversion speed
    pub theta: f64,    // long-term mean
    pub sigma: f64,    // vol of vol
}
```

`monte_carlo.rs` — High-performance MC with Sobol sequences:
```rust
use rand::distributions::{Distribution, Standard};
use rand::seq::SliceRandom;
use sobol::SobolSequence;

pub fn price_digital_break_option(params: &DigitalOptionParams, n_paths: usize) -> f64 {
    let dt = 1.0 / 252.0;  // daily steps
    let n_steps = (params.expiry / dt) as usize;
    
    let mut payoffs = Vec::with_capacity(n_paths);
    let mut sobol = SobolSequence::new(1);  // 1D for break intensity
    
    for _ in 0..n_paths {
        let mut lambda = -params.break_prob_1y.ln();  // initial intensity
        let mut broken = false;
        
        for _ in 0..n_steps {
            // CIR process for break intensity
            let z: f64 = Standard.sample(&mut rand::thread_rng());
            lambda = lambda.max(0.0) + params.kappa * (params.theta - lambda.max(0.0)) * dt 
                     + params.sigma * lambda.sqrt() * dt.sqrt() * z;
            
            // Break probability over dt
            let p_break = 1.0 - (-lambda * dt).exp();
            if rand::random::<f64>() < p_break {
                broken = true;
                break;
            }
        }
        
        let payoff = if broken { params.notional } else { 0.0 };
        payoffs.push(payoff * (-params.risk_free_rate * params.expiry).exp());
    }
    
    payoffs.iter().sum::<f64>() / n_paths as f64
}
```

`analytical.rs` — Closed-form where available:
```rust
pub fn price_cat_bond(params: &CatBondParams) -> f64 {
    let survival_prob = (1.0 - params.break_prob_1y).powf(params.maturity);
    let discount = (-params.risk_free_rate * params.maturity).exp();
    
    // PV of coupons (paid annually, only if not broken)
    let pv_coupons = params.coupon * params.principal 
        * (1.0 - discount) / params.risk_free_rate 
        * survival_prob;  // simplified: assumes coupon only if survival
    
    // PV of principal
    let pv_principal = params.principal * survival_prob * discount
        + params.principal * params.recovery_rate * (1.0 - survival_prob) * discount;
    
    pv_coupons + pv_principal
}
```

Python wrapper (`python/pricer.py`):
```python
from derivative_pricer_monte_carlo import (
    price_digital_break_option,
    price_variance_swap,
    price_cat_bond,
)

# Re-export with Pythonic API
__all__ = ["price_digital_break_option", "price_variance_swap", "price_cat_bond"]
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cargo test -p derivative-pricer` and `pytest services/derivative-pricer/python/tests/ -v`
Expected: PASS

- [ ] **Step 5: Build and deploy**

Run: `docker build -t crypto-risk/derivative-pricer:latest services/derivative-pricer && kubectl apply -f services/derivative-pricer/k8s/`

- [ ] **Step 6: Commit**

```bash
git add services/derivative-pricer/
git commit -m "derivative-pricer: implement Monte Carlo + analytical pricing for crypto-break derivatives"
```

---

### Task 9: API Gateway - TypeScript/Node (M3)

**Files:**
- Create: `services/api-gateway/package.json`
- Create: `services/api-gateway/tsconfig.json`
- Create: `services/api-gateway/src/index.ts`
- Create: `services/api-gateway/src/schema.graphql`
- Create: `services/api-gateway/src/resolvers/query.ts`
- Create: `services/api-gateway/src/resolvers/mutation.ts`
- Create: `services/api-gateway/src/resolvers/subscription.ts`
- Create: `services/api-gateway/src/kafka/consumer.ts`
- Create: `services/api-gateway/src/auth/jwt.ts`
- Create: `services/api-gateway/src/auth/rate-limiter.ts`
- Create: `services/api-gateway/src/grpc/clients.ts`
- Create: `services/api-gateway/Dockerfile`
- Create: `services/api-gateway/k8s/deployment.yaml`
- Create: `services/api-gateway/k8s/service.yaml`
- Create: `services/api-gateway/k8s/servicemonitor.yaml`
- Test: `services/api-gateway/src/__tests__/resolvers.test.ts`

**Interfaces:**
- Consumes: All backend services via gRPC, real-time signals via Kafka `signals.v1`
- Produces: GraphQL/REST API for clients, WebSocket subscriptions for real-time alerts

- [ ] **Step 1: Write failing tests**

```typescript
// services/api-gateway/src/__tests__/resolvers.test.ts
import { createTestServer } from '../test-utils';

describe('Signal Queries', () => {
  let server: ApolloServer;
  
  beforeAll(async () => {
    server = await createTestServer();
  });
  
  test('latestSignal returns most recent signal for curve', async () => {
    const query = `
      query LatestSignal($curve: String!) {
        latestSignal(curve: $curve) {
          signalId
          breakProb1y
          breakProb5y
          confidence
          timestamp
        }
      }
    `;
    
    const result = await server.executeOperation({
      query,
      variables: { curve: "secp256k1" },
    });
    
    expect(result.data?.latestSignal).toBeDefined();
    expect(result.data!.latestSignal.breakProb1y).toBeGreaterThan(0);
  });
  
  test('signalHistory returns paginated signals', async () => {
    const query = `
      query SignalHistory($curve: String!, $limit: Int, $before: DateTime) {
        signalHistory(curve: $curve, limit: $limit, before: $before) {
          edges { node { signalId breakProb1y timestamp } }
          pageInfo { hasPreviousPage startCursor }
        }
      }
    `;
    
    const result = await server.executeOperation({
      query,
      variables: { curve: "secp256k1", limit: 10 },
    });
    
    expect(result.data?.signalHistory.edges.length).toBeLessThanOrEqual(10);
  });
});

describe('WebSocket Subscriptions', () => {
  test('signalUpdates streams new signals in real-time', async () => {
    const subscription = `
      subscription SignalUpdates($curve: String!) {
        signalUpdates(curve: $curve) {
          signalId
          breakProb1y
          timestamp
        }
      }
    `;
    
    // Test via graphql-ws client
    const messages = await subscribeAndCollect(server, subscription, { curve: "secp256k1" }, 3);
    expect(messages.length).toBe(3);
  });
});

describe('Rate Limiting', () => {
  test('exceeding rate limit returns 429', async () => {
    for (let i = 0; i < 101; i++) {
      const result = await server.executeOperation({ query: '{ health }' });
      if (i === 100) {
        expect(result.errors?.[0]?.extensions?.code).toBe('RATE_LIMITED');
      }
    }
  });
});
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `npm test --prefix services/api-gateway`
Expected: FAIL

- [ ] **Step 3: Implement API gateway**

**Key Implementation Points:**

`schema.graphql`:
```graphql
type Signal {
  signalId: ID!
  curve: String!
  breakProb1y: Float!
  breakProb5y: Float!
  expectedConstant: Float
  confidence: Float!
  evidenceIds: [ID!]!
  modelVersion: String!
  timestamp: DateTime!
}

type Query {
  latestSignal(curve: String!): Signal
  signalHistory(curve: String!, limit: Int, before: DateTime): SignalConnection!
  backtestResults(strategyId: ID!): BacktestResult
  portfolioOptimization(input: PortfolioInput!): PortfolioOutput!
  derivativePrice(input: DerivativeInput!): DerivativePrice!
}

type Subscription {
  signalUpdates(curve: String!): Signal!
  alertUpdates: Alert!
}

type Mutation {
  createAlertRule(input: AlertRuleInput!): AlertRule!
  runBacktest(input: BacktestInput!): JobId!
  optimizePortfolio(input: PortfolioInput!): PortfolioOutput!
}
```

`resolvers/subscription.ts` — Kafka-backed subscriptions:
```typescript
import { PubSub } from 'graphql-subscriptions';
import { Kafka } from 'kafkajs';

const pubsub = new PubSub();
const kafka = new Kafka({ brokers: process.env.KAFKA_BROKERS!.split(',') });
const consumer = kafka.consumer({ groupId: 'api-gateway-subscriptions' });

await consumer.subscribe({ topic: 'signals.v1', fromBeginning: false });
await consumer.run({
  eachMessage: async ({ message }) => {
    const signal = JSON.parse(message.value!.toString());
    pubsub.publish('SIGNAL_UPDATE', { signalUpdates: signal });
  },
});

export const subscriptionResolvers = {
  Subscription: {
    signalUpdates: {
      subscribe: (_: any, { curve }: { curve: string }) => 
        pubsub.asyncIterator(['SIGNAL_UPDATE']).pipe(
          filter(({ signalUpdates }) => signalUpdates.curve === curve)
        ),
    },
  },
};
```

`auth/rate-limiter.ts` — Redis-backed sliding window:
```typescript
import { Redis } from 'ioredis';

export class RateLimiter {
  constructor(private redis: Redis, private limit: number, private windowMs: number) {}
  
  async check(key: string): Promise<{ allowed: boolean; remaining: number; resetMs: number }> {
    const now = Date.now();
    const windowStart = now - this.windowMs;
    
    const multi = this.redis.multi();
    multi.zremrangebyscore(key, 0, windowStart);
    multi.zcard(key);
    multi.zadd(key, now, `${now}-${Math.random()}`);
    multi.expire(key, Math.ceil(this.windowMs / 1000));
    const results = await multi.exec();
    
    const current = results?.[1]?.[1] as number || 0;
    return {
      allowed: current < this.limit,
      remaining: Math.max(0, this.limit - current),
      resetMs: now + this.windowMs,
    };
  }
}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `npm test --prefix services/api-gateway`
Expected: PASS

- [ ] **Step 5: Build and deploy**

Run: `docker build -t crypto-risk/api-gateway:latest services/api-gateway && kubectl apply -f services/api-gateway/k8s/`

- [ ] **Step 6: Commit**

```bash
git add services/api-gateway/
git commit -m "api-gateway: implement GraphQL/REST/WebSocket API with auth, rate limiting, real-time subscriptions"
```

---

### Task 10: Research API - Python (M4)

**Files:**
- Create: `services/research-api/pyproject.toml`
- Create: `services/research-api/src/research_api/__init__.py`
- Create: `services/research-api/src/research_api/kernel_gateway.py`
- Create: `services/research-api/src/research_api/factors/__init__.py`
- Create: `services/research-api/src/research_api/factors/cryptanalytic.py`
- Create: `services/research-api/src/research_api/factors/market.py`
- Create: `services/research-api/src/research_api/factors/risk.py`
- Create: `services/research-api/src/research_api/model_registry.py`
- Create: `services/research-api/src/research_api/data_access.py`
- Create: `services/research-api/Dockerfile`
- Create: `services/research-api/k8s/deployment.yaml`
- Create: `services/research-api/k8s/service.yaml`
- Test: `services/research-api/tests/test_factors.py`
- Test: `tests/research/test_notebook_execution.py`

**Interfaces:**
- Consumes: TimescaleDB (signals, market_ticks), MinIO (model artifacts), MLflow tracking server
- Produces: Jupyter kernel gateway, factor library, model registry API

- [ ] **Step 1: Write failing tests**

```python
# services/research-api/tests/test_factors.py
def test_cryptanalytic_factor_library():
    from research_api.factors.cryptanalytic import CryptanalyticFactorLibrary
    
    lib = CryptanalyticFactorLibrary(db_url="postgresql://...")
    
    # Test factor: break_prob_1y for secp256k1
    factor = lib.get_factor("break_prob_1y", curve="secp256k1", start="2026-01-01", end="2026-12-31")
    assert isinstance(factor, pd.Series)
    assert factor.index.name == "timestamp"
    assert (factor >= 0).all() and (factor <= 1).all()
    
    # Test factor: constant_trajectory
    factor = lib.get_factor("constant_trajectory", curve="P-256")
    assert "expected_constant" in factor.columns
    assert "confidence" in factor.columns

def test_factor_composition():
    """Factors should be composable for custom models"""
    lib = FactorLibrary()
    
    break_prob = lib.get_factor("break_prob_1y", "secp256k1")
    btc_returns = lib.get_factor("returns", "BTC-USD")
    
    # Rolling correlation
    corr = break_prob.rolling(30).corr(btc_returns)
    assert not corr.isna().all()
```

```python
# tests/research/test_notebook_execution.py
def test_notebook_execution_kernel_gateway(jupyter_kernel):
    """Jupyter kernel should execute factor library code"""
    code = """
from research_api.factors import CryptanalyticFactorLibrary
lib = CryptanalyticFactorLibrary()
factor = lib.get_factor("break_prob_1y", "secp256k1")
print(factor.tail())
"""
    result = jupyter_kernel.execute(code)
    assert result.status == "ok"
    assert "break_prob_1y" in result.output
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest services/research-api/tests/ -v` and `pytest tests/research/ -v`
Expected: FAIL

- [ ] **Step 3: Implement research API**

**Key Implementation Points:**

`factors/cryptanalytic.py`:
```python
class CryptanalyticFactorLibrary:
    def __init__(self, db_url: str):
        self.engine = create_engine(db_url)
    
    def get_factor(self, name: str, curve: str, start: str, end: str, **kwargs) -> pd.DataFrame:
        factors = {
            "break_prob_1y": self._break_prob_1y,
            "break_prob_5y": self._break_prob_5y,
            "expected_constant": self._expected_constant,
            "confidence": self._confidence,
            "signal_count": self._signal_count,
            "constant_trajectory": self._constant_trajectory,
            "hidden_constant_estimate": self._hidden_constant_estimate,
        }
        
        if name not in factors:
            raise ValueError(f"Unknown factor: {name}")
        
        return factors[name](curve, start, end, **kwargs)
    
    def _break_prob_1y(self, curve: str, start: str, end: str) -> pd.Series:
        sql = """
        SELECT timestamp, break_prob_1y 
        FROM signals 
        WHERE curve = $1 AND timestamp BETWEEN $2 AND $3
        ORDER BY timestamp
        """
        return pd.read_sql(sql, self.engine, params=[curve, start, end], 
                          index_col="timestamp")["break_prob_1y"]
    
    def _hidden_constant_estimate(self, curve: str, start: str, end: str) -> pd.DataFrame:
        """Estimate hidden constant from observed vs theoretical crossover"""
        # This is a research factor - methodology documented in docstring
        sql = """
        SELECT s.timestamp, s.expected_constant, s.confidence,
               m.last as btc_price
        FROM signals s
        LEFT JOIN market_ticks m ON m.symbol = 'BTC-USD' 
            AND m.timestamp = (SELECT max(timestamp) FROM market_ticks 
                              WHERE symbol = 'BTC-USD' AND timestamp <= s.timestamp)
        WHERE s.curve = $1 AND s.timestamp BETWEEN $2 AND $3
        ORDER BY s.timestamp
        """
        df = pd.read_sql(sql, self.engine, params=[curve, start, end])
        # Estimate hidden constant from market-implied break probability
        df['hidden_constant_est'] = self._estimate_hidden_constant(df)
        return df
```

`kernel_gateway.py` — Jupyter Kernel Gateway config:
```python
# jupyter_kernel_gateway_config.py
c.KernelGatewayApp.api = 'kernel_gateway.jupyter_websocket'
c.KernelGatewayApp.seed_uri = 'services/research-api/notebooks/welcome.ipynb'
c.KernelGatewayApp.prespawn_count = 2
c.KernelManager.kernel_cmd = ['python', '-m', 'ipykernel_launcher', '-f', '{connection_file}']
```

`model_registry.py` — MLflow integration:
```python
class ModelRegistry:
    def __init__(self, tracking_uri: str):
        mlflow.set_tracking_uri(tracking_uri)
        self.client = mlflow.tracking.MlflowClient()
    
    def log_signal_model(self, model, params: dict, metrics: dict, artifacts: list[str]) -> str:
        with mlflow.start_run() as run:
            mlflow.log_params(params)
            mlflow.log_metrics(metrics)
            for artifact in artifacts:
                mlflow.log_artifact(artifact)
            mlflow.sklearn.log_model(model, "model")
            return run.info.run_id
    
    def get_best_model(self, experiment_name: str, metric: str = "sharpe") -> tuple:
        experiment = self.client.get_experiment_by_name(experiment_name)
        runs = self.client.search_runs(experiment.experiment_id, order_by=[f"metrics.{metric} DESC"])
        best_run = runs[0]
        model = mlflow.sklearn.load_model(f"runs:/{best_run.info.run_id}/model")
        return model, best_run.data.params, best_run.data.metrics
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest services/research-api/tests/ -v` and `pytest tests/research/ -v`
Expected: PASS

- [ ] **Step 5: Build and deploy**

Run: `docker build -t crypto-risk/research-api:latest services/research-api && kubectl apply -f services/research-api/k8s/`

- [ ] **Step 6: Commit**

```bash
git add services/research-api/ tests/research/
git commit -m "research-api: implement Jupyter kernel gateway with factor library and MLflow model registry"
```

---

### Task 11: End-to-End Integration Tests (M5)

**Files:**
- Create: `tests/e2e/test_full_pipeline.py`
- Create: `tests/e2e/test_signal_to_alert.py`
- Create: `tests/e2e/test_backtest_to_portfolio.py`
- Create: `tests/e2e/conftest.py`

**Interfaces:**
- Consumes: All deployed services
- Produces: Integration test results

- [ ] **Step 1: Write failing integration tests**

```python
# tests/e2e/test_full_pipeline.py
@pytest.mark.integration
def test_preprint_to_signal_to_api(k8s_cluster, kafka_producer, api_client):
    """Full pipeline: inject preprint event → signal generated → queryable via API"""
    # 1. Publish test event to Kafka (simulating ingestion-service output)
    event = CryptanalyticEvent(
        event_id=uuid4(),
        source="eprint",
        title="Test: New ECDLP bound L[1/2, 1.5]",
        abstract="We improve Kiltz's bound...",
        url="https://eprint.iacr.org/2026/test",
        published_at=int(datetime.utcnow().timestamp() * 1000),
        curves=["secp256k1"],
        claim_type="bound_improvement",
        claimed_constant=1.5,
        previous_constant=2.0,
    )
    kafka_producer.send("cryptanalytic.events.v1", event.model_dump())
    kafka_producer.flush()
    
    # 2. Wait for signal-engine to process
    time.sleep(10)
    
    # 3. Query API for latest signal
    result = api_client.query("""
        query { latestSignal(curve: "secp256k1") { 
            breakProb1y confidence modelVersion 
        } }
    """)
    
    assert result.data.latestSignal.breakProb1y > 0.2  # significant signal
    assert result.data.latestSignal.confidence > 0.5
    assert result.data.latestSignal.modelVersion == "heuristic-v1"
```

```python
# tests/e2e/test_backtest_to_portfolio.py
@pytest.mark.integration
def test_backtest_informs_portfolio_optimization(k8s_cluster, api_client):
    """Backtest results should feed portfolio optimizer constraints"""
    # Run backtest via API
    job_id = api_client.mutate("""
        mutation { runBacktest(input: {
            strategy: "EventDrivenMomentum",
            startDate: "2026-01-01",
            endDate: "2026-12-31"
        }) { jobId } }
    """).data.runBacktest.jobId
    
    # Wait for completion
    result = wait_for_job(api_client, job_id)
    assert result.sharpe > 0.5
    
    # Use backtest to inform portfolio optimization
    opt_result = api_client.mutate("""
        mutation { optimizePortfolio(input: {
            assets: ["BTC-USD", "ETH-USD", "QRL-USD", "USDC-USD"],
            maxCryptoBeta: 0.3,
            backtestJobId: $jobId
        }) { weights hedgeRecommendations } }
    """, variables={"jobId": job_id})
    
    weights = opt_result.data.optimizePortfolio.weights
    assert sum(weights.values()) == pytest.approx(1.0)
    # BTC weight should be reduced due to crypto beta constraint
    assert weights["BTC-USD"] < 0.4
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/e2e/ -v -m integration`
Expected: FAIL — services not fully integrated

- [ ] **Step 3: Run full pipeline and verify**

Deploy all services, run integration tests:
```bash
kubectl apply -f services/*/k8s/
pytest tests/e2e/ -v -m integration --timeout=300
```

- [ ] **Step 4: Commit**

```bash
git add tests/e2e/
git commit -m "e2e: add full pipeline integration tests from preprint ingestion to portfolio optimization"
```

---

### Task 12: Documentation, Load Testing, Security Audit (M5)

**Files:**
- Create: `docs/api/openapi.yaml`
- Create: `docs/architecture/ADR-001-polyglot-microservices.md`
- Create: `docs/architecture/ADR-002-event-sourcing.md`
- Create: `docs/user-guide/getting-started.md`
- Create: `docs/user-guide/signal-interpretation.md`
- Create: `docs/user-guide/backtest-methodology.md`
- Create: `docs/deployment/production-checklist.md`
- Create: `tests/load/k6-script.js`
- Create: `tests/security/bandit-config.yaml`
- Create: `tests/security/trivy-scan.sh`

- [ ] **Step 1: Write documentation**

Generate OpenAPI from GraphQL schema, write ADRs, user guides.

- [ ] **Step 2: Load test**

Run k6 script against API gateway:
```bash
k6 run tests/load/k6-script.js -e BASE_URL=https://api.crypto-risk.example.com
```
Target: 1000 RPS sustained, p99 < 200ms

- [ ] **Step 3: Security scan**

```bash
bandit -r services/ -c tests/security/bandit-config.yaml
trivy image crypto-risk/*:latest
```

- [ ] **Step 4: Commit**

```bash
git add docs/ tests/load/ tests/security/
git commit -m "docs/load/security: add API docs, architecture decisions, load tests, security scans"
```

---

## Execution Order & Dependencies

```
Task 1 (Infra) ──────────────────────────────────────────────────▶
    │
    ├─▶ Task 2 (Ingestion-Rust) ───▶ Task 3 (Signal-Python) ───▶ Task 4 (Alerting-Go)
    │                                    │
    │                                    └─▶ Task 6 (Backtest-Python) ◀── Task 5 (MarketData-Go)
    │                                                                     │
    ├─▶ Task 7 (Portfolio-Python) ◀───────────────────────────────────────┘
    │
    ├─▶ Task 8 (Derivatives-Rust+Python)
    │
    ├─▶ Task 9 (APIGateway-TypeScript) ◀──────────────────────────────────┐
    │                                                                       │
    └─▶ Task 10 (Research-Python) ◀───────────────────────────────────────┘
                                    │
                                    ▼
                         Task 11 (E2E Tests) ──▶ Task 12 (Docs/Load/Security)
```

**Parallelizable Groups:**
- Tasks 2, 5 can run in parallel after Task 1
- Tasks 3, 4 run after Task 2
- Tasks 6, 7, 8 run after Tasks 3, 5
- Tasks 9, 10 run after Tasks 6, 7, 8
- Task 11 runs after all services deployed
- Task 12 runs after Task 11 passes

---

## Self-Review Checklist

- [x] **Spec Coverage:** Every spec section (Services, Data Models, Signal Methodology, Strategies, Hedging, Derivatives, Research API, Infrastructure, Security) maps to at least one task
- [x] **Step Granularity:** Each task has test → implement → verify → commit steps; no step does more than one thing
- [x] **Type Consistency:** `CryptanalyticEvent`, `Signal`, `MarketTick` types defined in Task 2 and used consistently in Tasks 3-11
- [x] **Review Focus Coverage:** 
  - Ingestion deduplication → Task 2 test `test_cross_source_deduplication`
  - Point-in-time backtesting → Task 6 test `test_backtest_rejects_lookahead_bias`
  - Signal credibility weighting → Task 3 test `test_source_credibility_weights`
  - API rate limiting → Task 9 test `test_exceeding_rate_limit_returns_429`
  - Model version immutability → Task 3 `UPSERT_SIGNAL` with `ON CONFLICT DO NOTHING`
- [x] **Proportion:** Plan is detailed but not a code transcript; bodies only for algorithms tests don't determine

---

**Plan saved to:** `docs/superpowers/plans/2026-12-19-cryptographic-risk-platform.md`

**Recommended execution approach:** **Subagent-driven** — This plan has 12 tasks with complex cross-service interfaces (Kafka topics, gRPC, GraphQL, shared TypescaleDB schemas). Independent subagent implementation with per-task review catches interface mismatches early. A whole-branch review at the end validates E2E flow. The polyglot nature (4 languages) also benefits from fresh contexts per task.