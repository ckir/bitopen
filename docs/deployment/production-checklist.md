# Production Deployment Checklist

## Pre-Deployment

### Infrastructure
- [ ] Kubernetes cluster v1.28+ with 3+ worker nodes (min 16 vCPU, 64 GiB each)
- [ ] CNI plugin installed (Calico/Cilium) with network policies support
- [ ] CSI driver for persistent volumes (EBS, PD, Azure Disk)
- [ ] Ingress controller (Istio Gateway / NGINX) with TLS termination
- [ ] cert-manager v1.13+ for automatic TLS certificates
- [ ] External DNS controller for automatic DNS management

### Storage
- [ ] TimescaleDB 2.11+ (primary: 3 nodes, 500 GiB each, replication factor 3)
- [ ] MinIO cluster (4+ nodes, 1 TiB each, erasure coding)
- [ ] Redis Cluster (6 nodes: 3 master + 3 replica, 16 GiB each)
- [ ] Kafka cluster (3+ brokers, 500 GiB each, replication factor 3)

### Security
- [ ] Vault/Sealed Secrets for secret management
- [ ] Network policies default-deny with explicit allows
- [ ] Pod Security Standards (restricted) enforced
- [ ] Image signing with cosign/sigstore
- [ ] Admission controllers: Kyverno/OPA for policy enforcement
- [ ] Runtime security: Falco/Tetragon deployed

### Observability
- [ ] Prometheus Operator with ServiceMonitors
- [ ] Grafana with pre-built dashboards
- [ ] Tempo for distributed tracing (OTel collector)
- [ ] Loki for log aggregation
- [ ] Alertmanager with PagerDuty/Slack/Email receivers
- [ ] SLO/SLI definitions and error budgets

## Service Deployment

### Ingestion Service (Rust)
- [ ] Docker image built and scanned: `crypto-risk/ingestion-service:latest`
- [ ] ConfigMap: source endpoints, Kafka bootstrap, deduplication window
- [ ] Secret: API keys for arXiv, ePrint, NIST, GitHub, Twitter/X
- [ ] Deployment: 3 replicas, 2 CPU / 4 GiB, HPA (CPU > 70%)
- [ ] Resources: requests=1 CPU/2 GiB, limits=2 CPU/4 GiB
- [ ] Liveness/readiness probes on `/health`
- [ ] Kafka producer: transactional.id, exactly-once semantics
- [ ] Metrics: ingestion rate, deduplication rate, error rate, latency p99

### Signal Engine (Python)
- [ ] Docker image built and scanned: `crypto-risk/signal-engine:latest`
- [ ] ConfigMap: model parameters, Bayesian priors, scoring weights
- [ ] Secret: None (stateless)
- [ ] Deployment: 2 replicas, 4 CPU / 16 GiB, HPA (memory > 80%)
- [ ] Resources: requests=2 CPU/8 GiB, limits=4 CPU/16 GiB
- [ ] Kafka consumer: group.id=signal-engine, isolation.level=read_committed
- [ ] Metrics: signal generation rate, scoring latency, model version

### Alerting Service (Go)
- [ ] Docker image built and scanned: `crypto-risk/alerting-service:latest`
- [ ] ConfigMap: rule evaluation interval, default cooldown
- [ ] Secret: Slack webhook, SMTP creds, PagerDuty key, Telegram bot token
- [ ] Deployment: 2 replicas, 1 CPU / 2 GiB
- [ ] Kafka consumer: group.id=alerting, signals.v1 topic
- [ ] Metrics: rules evaluated, alerts fired, channel latency, cooldown hits

### Market Data Service (Go)
- [ ] Docker image built and scanned: `crypto-risk/market-data-service:latest`
- [ ] ConfigMap: exchange endpoints, symbols, reconnect intervals
- [ ] Secret: Exchange API keys (Binance, Coinbase, Deribit)
- [ ] Deployment: 3 replicas (1 per exchange), 2 CPU / 4 GiB
- [ ] gRPC server on port 50051 with reflection (health/metrics on port 9090)
- [ ] Metrics: tick rate, WebSocket reconnects, latency p99, buffer lag

### Backtest Engine (Python + Ray)
- [ ] Docker image built and scanned: `crypto-risk/backtest-engine:latest`
- [ ] Ray cluster: 1 head + 4 workers (8 CPU / 32 GiB each)
- [ ] ConfigMap: walk-forward parameters, cost models
- [ ] Deployment: 1 replica (driver), RayJob for distributed runs
- [ ] Metrics: job duration, fold count, metric distributions

### Portfolio Optimizer (Python)
- [ ] Docker image built and scanned: `crypto-risk/portfolio-optimizer:latest`
- [ ] ConfigMap: risk-free rate, solver parameters, hedge instruments
- [ ] Deployment: 2 replicas, 2 CPU / 8 GiB
- [ ] gRPC server on port 9091
- [ ] Metrics: optimization time, solver status, constraint violations

### Derivative Pricer (Rust + Python)
- [ ] Docker image built and scanned: `crypto-risk/derivative-pricer:latest`
- [ ] ConfigMap: Monte Carlo paths, process parameters, cache TTL
- [ ] Deployment: 2 replicas, 4 CPU / 16 GiB
- [ ] gRPC server on port 9092 + Python HTTP on 8082
- [ ] Metrics: pricing latency, MC convergence, cache hit rate

### API Gateway (TypeScript/Node)
- [ ] Docker image built and scanned: `crypto-risk/api-gateway:latest`
- [ ] ConfigMap: JWT issuer, rate limits, CORS origins, cache TTL
- [ ] Secret: JWT signing key, Redis password
- [ ] Deployment: 3 replicas, 2 CPU / 4 GiB, HPA (RPS > 1000)
- [ ] Service: ClusterIP, port 8080
- [ ] Ingress: TLS, rate limiting, WAF rules
- [ ] Metrics: RPS, latency p50/p95/p99, error rate, active WS connections

### Research API (Python/Jupyter)
- [ ] Docker image built and scanned: `crypto-risk/research-api:latest`
- [ ] ConfigMap: MLflow URI, default notebook, kernel prespawn count
- [ ] Secret: MinIO creds, database password
- [ ] Deployment: 2 replicas, 2 CPU / 8 GiB
- [ ] Service: ClusterIP, port 8888
- [ ] Jupyter token auth, kernel gateway config
- [ ] Metrics: active kernels, notebook executions, factor query latency

## Networking

### Service Mesh (Istio)
- [ ] Istio 1.20+ installed with demo profile
- [ ] mTLS: STRICT mode for all namespaces
- [ ] AuthorizationPolicies: service-to-service auth
- [ ] PeerAuthentication: mtls mode STRICT
- [ ] DestinationRules: circuit breakers, load balancing
- [ ] EnvoyFilter: request/response transformation if needed

### Network Policies
```yaml
# Default deny all ingress
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: default-deny-ingress
spec:
  podSelector: {}
  policyTypes:
  - Ingress
---
# Allow ingestion -> Kafka
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: ingestion-to-kafka
spec:
  podSelector:
    matchLabels:
      app: kafka
  policyTypes:
  - Ingress
  ingress:
  - from:
    - podSelector:
        matchLabels:
          app: ingestion-service
    ports:
    - protocol: TCP
      port: 9092
```

### DNS
- [ ] External DNS configured for `api.crypto-risk.example.com`
- [ ] Internal DNS: `service.namespace.svc.cluster.local`
- [ ] Kafka bootstrap: `kafka-cluster-kafka-brokers:9092`

## Security Hardening

### Pod Security
```yaml
# Restricted PSP/PodSecurity
apiVersion: v1
kind: Namespace
metadata:
  name: crypto-risk
  labels:
    pod-security.kubernetes.io/enforce: restricted
    pod-security.kubernetes.io/audit: restricted
    pod-security.kubernetes.io/warn: restricted
```

### Container Security
- [ ] All images: non-root user, read-only rootfs
- [ ] Drop all capabilities, add only NET_BIND_SERVICE if needed
- [ ] No privileged containers
- [ ] Seccomp profile: RuntimeDefault
- [ ] AppArmor/SELinux profile

### Secrets Management
- [ ] External Secrets Operator with Vault/AWS Secrets Manager
- [ ] No secrets in ConfigMaps or git
- [ ] Rotation policy: 90 days for API keys, 30 days for JWT keys
- [ ] Audit logging for secret access

### Image Security
- [ ] Trivy scan in CI/CD: `trivy image --severity HIGH,CRITICAL crypto-risk/*:latest`
- [ ] Base image updates weekly (Dependabot/Renovate)
- [ ] SBOM generation: `syft crypto-risk/ingestion-service:latest -o spdx-json`
- [ ] Image signing: `cosign sign --key cosign.key crypto-risk/ingestion-service:latest`

## Observability Setup

### Prometheus Rules
```yaml
# Critical alerts
groups:
- name: crypto-risk-critical
  rules:
  - alert: IngestionDown
    expr: up{job="ingestion-service"} == 0
    for: 2m
    labels:
      severity: critical
    annotations:
      summary: "Ingestion service down"
      
  - alert: SignalStale
    expr: time() - crypto_risk_signal_timestamp_seconds > 300
    for: 5m
    labels:
      severity: critical
    annotations:
      summary: "No new signal for 5 minutes"
      
  - alert: HighErrorRate
    expr: rate(http_requests_total{status=~"5.."}[5m]) > 0.05
    for: 3m
    labels:
      severity: critical
    annotations:
      summary: "Error rate > 5%"
```

### Grafana Dashboards
- [ ] Overview: Cluster health, service status, key metrics
- [ ] Ingestion: Source health, event rate, deduplication, latency
- [ ] Signals: Break probability trends, model versions, evidence flow
- [ ] Market Data: Exchange connectivity, tick rates, latency
- [ ] Backtest: Job queue, fold performance, metric distributions
- [ ] Portfolio: Optimization latency, constraint satisfaction, hedge ratios
- [ ] Derivatives: Pricing latency, Greeks accuracy, cache performance
- [ ] API Gateway: RPS, latency percentiles, error rates, WS connections
- [ ] Research: Active kernels, query latency, model registry size

### Log Aggregation
- [ ] Loki: 30-day retention, structured JSON logs
- [ ] Labels: app, namespace, pod, container, level
- [ ] Parsing: timestamp, level, message, trace_id, span_id

### Distributed Tracing
- [ ] Tempo: 7-day retention, sampling 10% (100% for errors)
- [ ] OpenTelemetry SDK in all services
- [ ] Propagation: W3C tracecontext
- [ ] Attributes: service.name, span.kind, http.*, db.*, messaging.*

## Performance Tuning

### Resource Limits
| Service | CPU Request | CPU Limit | Memory Request | Memory Limit |
|---------|-------------|-----------|----------------|--------------|
| Ingestion | 1000m | 2000m | 2Gi | 4Gi |
| Signal Engine | 2000m | 4000m | 8Gi | 16Gi |
| Alerting | 500m | 1000m | 1Gi | 2Gi |
| Market Data | 1000m | 2000m | 2Gi | 4Gi |
| Backtest Driver | 2000m | 4000m | 8Gi | 16Gi |
| Backtest Worker | 4000m | 8000m | 16Gi | 32Gi |
| Portfolio Opt | 1000m | 2000m | 4Gi | 8Gi |
| Derivative Pricer | 2000m | 4000m | 8Gi | 16Gi |
| API Gateway | 1000m | 2000m | 2Gi | 4Gi |
| Research API | 1000m | 2000m | 4Gi | 8Gi |

### Kafka Tuning
- [ ] `num.partitions`: 24 for signals.v1 (by curve)
- [ ] `replication.factor`: 3
- [ ] `min.insync.replicas`: 2
- [ ] `cleanup.policy`: compact for signals.v1, delete for others
- [ ] `retention.ms`: 604800000 (7 days) for events, -1 for compacted
- [ ] `flush.messages`: 10000, `flush.ms`: 1000

### TimescaleDB Tuning
- [ ] `timescaledb.max_background_workers`: 8
- [ ] `shared_buffers`: 25% RAM
- [ ] `effective_cache_size`: 75% RAM
- [ ] `maintenance_work_mem`: 2GiB
- [ ] `work_mem`: 256MiB
- [ ] Chunk interval: 1 day for signals, 1 hour for market_ticks
- [ ] Compression: after 7 days, segmentby curve/symbol

### Redis Tuning
- [ ] `maxmemory`: 80% of node memory
- [ ] `maxmemory-policy`: allkeys-lru
- [ ] `save`: disabled (persistence not needed for rate limiting)
- [ ] Cluster mode: 3 master + 3 replica

## Disaster Recovery

### Backup
- [ ] TimescaleDB: pgBackRest to S3, daily full + hourly incremental
- [ ] MinIO: Cross-region replication to secondary bucket
- [ ] Kafka: MirrorMaker2 to DR cluster
- [ ] etcd: Velero backup daily
- [ ] Secrets: Vault backup daily

### RTO/RPO Targets
| Component | RTO | RPO |
|-----------|-----|-----|
| Ingestion | 15 min | 5 min |
| Signal Engine | 10 min | 0 (replayable) |
| Market Data | 5 min | 0 (reconnect) |
| API Gateway | 5 min | 0 (stateless) |
| TimescaleDB | 30 min | 1 hour |
| MinIO | 1 hour | 0 (replication) |

### Runbooks
- [ ] Ingestion service restart
- [ ] Signal engine model update/replay
- [ ] Kafka consumer lag recovery
- [ ] TimescaleDB failover
- [ ] MinIO node replacement
- [ ] Certificate renewal
- [ ] Security incident response

## Post-Deployment Validation

### Smoke Tests
```bash
# 1. Health checks
curl -f https://api.crypto-risk.example.com/health

# 2. Signal query
curl -X POST https://api.crypto-risk.example.com/graphql \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"query": "{ latestSignal(curve: \"secp256k1\") { signalId breakProb1y } }"}'

# 3. Market data
curl -X POST https://api.crypto-risk.example.com/graphql \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"query": "{ marketData(symbol: \"BTC-USD\") { last bid ask timestamp } }"}'

# 4. Backtest submission
curl -X POST https://api.crypto-risk.example.com/graphql \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"query": "mutation { runBacktest(input: { strategyId: \"EventDrivenMomentum\", startDate: \"2026-01-01\", endDate: \"2026-01-31\", initialCapital: 100000 }) }"}'

# 5. Portfolio optimization
curl -X POST https://api.crypto-risk.example.com/graphql \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"query": "mutation { optimizePortfolio(input: { expectedReturns: {\"BTC-USD\": 0.1}, covariance: [[0.04]], cryptographicBetas: {\"BTC-USD\": 1.0}, maxCryptoBeta: 0.5, maxWeight: 1.0 }) { weights { asset weight } } }"}'

# 6. Derivative pricing
curl -X POST https://api.crypto-risk.example.com/graphql \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"query": "query { derivativePrice(input: { type: DIGITAL_OPTION, notional: 100000, expiry: 1.0, breakProb1y: 0.1, riskFreeRate: 0.05 }) { price } }"}'

# 7. Alert rule
curl -X POST https://api.crypto-risk.example.com/graphql \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"query": "mutation { createAlertRule(input: { name: \"Test\", condition: \"signal.break_prob_1y > 0.5\", severity: \"low\", channels: [\"webhook\"], cooldownMinutes: 60 }) { ruleId } }"}'
```

### Load Test
```bash
# Run k6 load test
k6 run tests/load/k6-script.js \
  -e BASE_URL=https://api.crypto-risk.example.com \
  -e JWT_TOKEN=$TOKEN \
  --vus 100 --duration 10m
```

### Chaos Engineering
- [ ] Kill random pod: verify self-healing < 30s
- [ ] Network partition: verify circuit breakers
- [ ] Kafka broker down: verify ISR recovery
- [ ] TimescaleDB failover: verify < 60s
- [ ] Certificate expiry: verify auto-renewal

## Go-Live Checklist

- [ ] All smoke tests pass
- [ ] Load test: 1000 RPS sustained, p99 < 200ms
- [ ] Security scan: 0 CRITICAL, 0 HIGH vulnerabilities
- [ ] Chaos tests: all scenarios recover automatically
- [ ] Runbooks reviewed and accessible
- [ ] On-call rotation configured
- [ ] Stakeholder sign-off
- [ ] Rollback plan documented and tested

## Rollback Procedure

```bash
# 1. Pause deployments
kubectl rollout pause deployment -n crypto-risk -l app=crypto-risk

# 2. Revert to previous version
kubectl rollout undo deployment -n crypto-risk -l app=crypto-risk

# 3. Verify rollback
kubectl rollout status deployment -n crypto-risk -l app=crypto-risk

# 4. Run smoke tests
./smoke-tests.sh

# 5. Resume if needed
kubectl rollout resume deployment -n crypto-risk -l app=crypto-risk
```

## Maintenance Windows

- **Weekly**: Sunday 02:00-04:00 UTC (patch updates, config changes)
- **Monthly**: First Saturday 00:00-06:00 UTC (minor version upgrades)
- **Quarterly**: Major version upgrades, DR testing

## Contacts

| Role | Name | Slack | PagerDuty |
|------|------|-------|-----------|
| Platform Lead | | #platform-lead | PD-PLATFORM-LEAD |
| SRE Primary | | #sre-oncall | PD-SRE-PRIMARY |
| SRE Secondary | | #sre-oncall | PD-SRE-SECONDARY |
| Security | | #security-team | PD-SECURITY |
| Data Science | | #quant-team | PD-QUANT |