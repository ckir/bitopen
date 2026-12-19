# Getting Started with the Cryptographic Risk Platform

## Overview

The Cryptographic Risk Platform monitors ECDLP (Elliptic Curve Discrete Logarithm Problem) cryptanalytic progress, quantifies break risk for secp256k1 and P-256 curves, and provides institutional-grade trading signals, hedging tools, derivative pricing, and a research workspace.

## Prerequisites

- Kubernetes cluster (v1.28+)
- Helm 3.x
- kubectl configured for your cluster
- Docker registry access for `crypto-risk/*` images

## Quick Start (Local Development)

### 1. Start Infrastructure

```bash
# Start all infrastructure services (Kafka, TimescaleDB, Redis, MinIO)
docker-compose -f docker-compose.yml up -d

# Verify services are healthy
docker-compose ps
```

### 2. Deploy Platform Services

```bash
# Apply all Kubernetes manifests
kubectl apply -f services/*/k8s/

# Wait for deployments to be ready
kubectl wait --for=condition=available --timeout=300s deployment -l app=crypto-risk
```

### 3. Verify Deployment

```bash
# Check all pods are running
kubectl get pods -l app=crypto-risk

# Test API gateway health
curl http://localhost:8080/health

# Test GraphQL endpoint
curl -X POST http://localhost:8080/graphql \
  -H "Content-Type: application/json" \
  -d '{"query": "{ latestSignal(curve: \"secp256k1\") { signalId breakProb1y confidence } }"}'
```

## Production Deployment

### 1. Configure Secrets

```bash
# Create namespace
kubectl create namespace crypto-risk

# Apply secrets (use sealed-secrets or external-secrets in production)
kubectl apply -f k8s/secrets.yaml -n crypto-risk
```

### 2. Configure TLS

```bash
# Install cert-manager
helm repo add jetstack https://charts.jetstack.io
helm install cert-manager jetstack/cert-manager --namespace cert-manager --create-namespace --version v1.13.0

# Apply ClusterIssuer for Let's Encrypt
kubectl apply -f k8s/cluster-issuer.yaml
```

### 3. Deploy with Helm

```bash
# Add platform Helm repo
helm repo add crypto-risk https://charts.crypto-risk.example.com

# Install platform
helm install crypto-risk crypto-risk/platform \
  --namespace crypto-risk \
  --set global.domain=api.crypto-risk.example.com \
  --set global.tls.enabled=true \
  --set ingestion.replicas=3 \
  --set signalEngine.replicas=2 \
  --set apiGateway.replicas=3
```

### 4. Configure DNS

Point `api.crypto-risk.example.com` to the Istio ingress gateway LoadBalancer IP.

## First Steps

### 1. Get Latest Signal

```bash
# Via GraphQL
curl -X POST https://api.crypto-risk.example.com/graphql \
  -H "Authorization: Bearer $JWT_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"query": "{ latestSignal(curve: \"secp256k1\") { signalId breakProb1y breakProb5y confidence evidenceIds modelVersion timestamp } }"}'
```

### 2. Run a Backtest

```bash
curl -X POST https://api.crypto-risk.example.com/graphql \
  -H "Authorization: Bearer $JWT_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "query": "mutation { runBacktest(input: { strategyId: \"EventDrivenMomentum\", startDate: \"2026-01-01T00:00:00Z\", endDate: \"2026-12-31T23:59:59Z\", initialCapital: 1000000 }) }"
  }'
```

### 3. Optimize Portfolio

```bash
curl -X POST https://api.crypto-risk.example.com/graphql \
  -H "Authorization: Bearer $JWT_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "query": "mutation { optimizePortfolio(input: { expectedReturns: { \"BTC-USD\": 0.15, \"ETH-USD\": 0.12 }, covariance: [[0.04, 0.02], [0.02, 0.05]], cryptographicBetas: { \"BTC-USD\": 1.2, \"ETH-USD\": 0.8 }, maxCryptoBeta: 0.3, maxWeight: 0.4 }) { weights { asset weight } portfolioBeta expectedReturn } }"
  }'
```

### 4. Price a Derivative

```bash
curl -X POST https://api.crypto-risk.example.com/graphql \
  -H "Authorization: Bearer $JWT_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "query": "query { derivativePrice(input: { type: DIGITAL_OPTION, notional: 1000000, expiry: 1.0, breakProb1y: 0.15, riskFreeRate: 0.05 }) { price greeks { delta theta rho } } }"
  }'
```

### 5. Create Alert Rule

```bash
curl -X POST https://api.crypto-risk.example.com/graphql \
  -H "Authorization: Bearer $JWT_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "query": "mutation { createAlertRule(input: { name: \"High Break Prob\", condition: \"signal.break_prob_1y > 0.2 && signal.confidence > 0.7\", severity: \"high\", channels: [\"slack\", \"webhook\"], cooldownMinutes: 60 }) { ruleId } }"
  }'
```

### 6. Access Research Workspace

```bash
# Port-forward Jupyter Kernel Gateway
kubectl port-forward -n crypto-risk svc/research-api 8888:8888

# Open http://localhost:8888 in browser
# Token: <from kubectl get secret research-api-jupyter-token -o jsonpath='{.data.token}' | base64 -d>
```

## Architecture Overview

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
                    ┌──────────────────────────────────┼──────────────────────────────────┐
                    ▼                                  ▼                                  ▼
           ┌─────────────────┐              ┌─────────────────┐              ┌─────────────────┐
           │  API Gateway    │              │  TimescaleDB    │              │  Alerting Svc   │
           │  (TypeScript)   │              │  (Historical)   │              │  (Go)           │
           │                 │              │                 │              │                 │
           │ - GraphQL       │              │ - signals       │              │ - CEL rules     │
           │ - REST          │              │ - market_ticks  │              │ - 5 channels    │
           │ - WebSocket     │              │ - backtests     │              │ - Cooldown      │
           │ - JWT/RateLimit │              │ - portfolios    │              └─────────────────┘
           └────────┬────────┘              └─────────────────┘
                    │
        ┌───────────┼───────────┐
        ▼           ▼           ▼
   ┌────────┐  ┌────────┐  ┌────────┐
   │Portfolio│  │Deriv.  │  │Research│
   │Optim.  │  │Pricer  │  │API     │
   │(Python)│  │(Rust+Py)│  │(Jupyter)│
   └────────┘  └────────┘  └────────┘
```

## Next Steps

- [Signal Interpretation Guide](./signal-interpretation.md)
- [Backtest Methodology](./backtest-methodology.md)
- [API Reference](../api/openapi.yaml)
- [Production Checklist](../deployment/production-checklist.md)

## Support

- Documentation: https://docs.crypto-risk.example.com
- Issues: https://github.com/crypto-risk/platform/issues
- Slack: #crypto-risk-platform