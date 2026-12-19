#!/usr/bin/env bash
# verify-infra.sh - Verify the crypto-risk platform infrastructure
# Usage: ./verify-infra.sh [local|k8s]

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
MODE="${1:-local}"

log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"
}

error() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] ERROR: $*" >&2
}

success() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] ✓ $*"
}

verify_local() {
    log "Verifying local development environment..."
    
    local failed=0
    
    # Check docker-compose services
    log "Checking docker-compose services..."
    cd "${PROJECT_ROOT}/infra/docker"
    
    local services=("kafka" "timescaledb" "redis" "minio" "prometheus" "grafana" "tempo" "loki")
    for svc in "${services[@]}"; do
        local status=$(docker-compose -f docker-compose.dev.yml ps -q "${svc}" | xargs docker inspect --format='{{.State.Health.Status}}' 2>/dev/null || echo "missing")
        if [[ "${status}" == "healthy" ]]; then
            success "${svc} is healthy"
        else
            error "${svc} is not healthy (status: ${status})"
            failed=1
        fi
    done
    
    # Check Kafka topics
    log "Checking Kafka topics..."
    local topics=$(docker exec crypto-risk-kafka /opt/bitnami/kafka/bin/kafka-topics.sh --list --bootstrap-server localhost:9092 2>/dev/null)
    local required_topics=("cryptanalytic.events.v1" "signals.v1" "market.ticks.v1" "alerts.v1")
    for topic in "${required_topics[@]}"; do
        if echo "${topics}" | grep -q "^${topic}$"; then
            success "Kafka topic '${topic}' exists"
        else
            error "Kafka topic '${topic}' missing"
            failed=1
        fi
    done
    
    # Check TimescaleDB hypertables
    log "Checking TimescaleDB hypertables..."
    local hypertables=$(docker exec crypto-risk-timescaledb psql -U crypto_risk -d crypto_risk -t -c "SELECT hypertable_name FROM timescaledb_information.hypertables" 2>/dev/null | tr -d ' ')
    local required_tables=("cryptanalytic_events" "signals" "market_ticks")
    for table in "${required_tables[@]}"; do
        if echo "${hypertables}" | grep -q "^${table}$"; then
            success "Hypertable '${table}' exists"
        else
            error "Hypertable '${table}' missing"
            failed=1
        fi
    done
    
    # Check MinIO buckets
    log "Checking MinIO buckets..."
    local buckets=$(docker exec crypto-risk-minio mc ls local/ 2>/dev/null | awk '{print $NF}' | tr -d '/')
    local required_buckets=("cryptanalytic-preprints" "signals" "market-data" "backtest-results" "model-artifacts" "derivative-pricing" "portfolio-data")
    for bucket in "${required_buckets[@]}"; do
        if echo "${buckets}" | grep -q "^${bucket}$"; then
            success "MinIO bucket '${bucket}' exists"
        else
            error "MinIO bucket '${bucket}' missing"
            failed=1
        fi
    done
    
    # Check Prometheus targets
    log "Checking Prometheus targets..."
    local targets=$(curl -s "http://localhost:9090/api/v1/targets" | jq -r '.data.activeTargets[] | select(.health=="up") | .labels.job' 2>/dev/null | sort -u)
    local expected_jobs=("prometheus" "kafka" "timescaledb" "redis" "minio" "tempo" "loki" "grafana")
    for job in "${expected_jobs[@]}"; do
        if echo "${targets}" | grep -q "^${job}$"; then
            success "Prometheus scraping '${job}'"
        else
            error "Prometheus not scraping '${job}'"
            failed=1
        fi
    done
    
    # Check Grafana
    log "Checking Grafana..."
    local grafana_health=$(curl -s "http://localhost:3000/api/health" | jq -r '.database' 2>/dev/null)
    if [[ "${grafana_health}" == "ok" ]]; then
        success "Grafana is healthy"
    else
        error "Grafana health check failed"
        failed=1
    fi
    
    # Check Tempo
    log "Checking Tempo..."
    if curl -s -f "http://localhost:3200/ready" >/dev/null 2>&1; then
        success "Tempo is ready"
    else
        error "Tempo not ready"
        failed=1
    fi
    
    # Check Loki
    log "Checking Loki..."
    if curl -s -f "http://localhost:3100/ready" >/dev/null 2>&1; then
        success "Loki is ready"
    else
        error "Loki not ready"
        failed=1
    fi
    
    if [[ ${failed} -eq 0 ]]; then
        log "All verification checks passed!"
        return 0
    else
        error "Some verification checks failed"
        return 1
    fi
}

verify_k8s() {
    log "Verifying Kubernetes infrastructure..."
    
    local failed=0
    
    # Check namespaces
    log "Checking namespaces..."
    for ns in crypto-risk monitoring kafka data; do
        if kubectl get namespace "${ns}" >/dev/null 2>&1; then
            success "Namespace '${ns}' exists"
        else
            error "Namespace '${ns}' missing"
            failed=1
        fi
    done
    
    # Check Kafka
    log "Checking Kafka cluster..."
    if kubectl get kafka crypto-risk-kafka -n kafka >/dev/null 2>&1; then
        local kafka_ready=$(kubectl get kafka crypto-risk-kafka -n kafka -o jsonpath='{.status.conditions[?(@.type=="Ready")].status}' 2>/dev/null)
        if [[ "${kafka_ready}" == "True" ]]; then
            success "Kafka cluster is ready"
        else
            error "Kafka cluster not ready"
            failed=1
        fi
    else
        error "Kafka cluster not found"
        failed=1
    fi
    
    # Check Kafka topics
    log "Checking Kafka topics..."
    local topics=$(kubectl get kafkatopics -n kafka -o jsonpath='{.items[*].metadata.name}' 2>/dev/null)
    local required_topics=("cryptanalytic.events.v1" "signals.v1" "market.ticks.v1" "alerts.v1")
    for topic in "${required_topics[@]}"; do
        if echo "${topics}" | grep -q "${topic}"; then
            success "KafkaTopic '${topic}' exists"
        else
            error "KafkaTopic '${topic}' missing"
            failed=1
        fi
    done
    
    # Check TimescaleDB
    log "Checking TimescaleDB..."
    if kubectl get statefulset timescaledb -n data >/dev/null 2>&1; then
        local replicas=$(kubectl get statefulset timescaledb -n data -o jsonpath='{.status.readyReplicas}' 2>/dev/null)
        if [[ "${replicas}" -ge 1 ]]; then
            success "TimescaleDB is ready (${replicas} replicas)"
        else
            error "TimescaleDB not ready (${replicas} replicas)"
            failed=1
        fi
    else
        error "TimescaleDB StatefulSet not found"
        failed=1
    fi
    
    # Check Redis
    log "Checking Redis cluster..."
    if kubectl get statefulset redis-cluster -n data >/dev/null 2>&1; then
        local replicas=$(kubectl get statefulset redis-cluster -n data -o jsonpath='{.status.readyReplicas}' 2>/dev/null)
        if [[ "${replicas}" -ge 6 ]]; then
            success "Redis cluster is ready (${replicas} replicas)"
        else
            error "Redis cluster not ready (${replicas}/6 replicas)"
            failed=1
        fi
    else
        error "Redis StatefulSet not found"
        failed=1
    fi
    
    # Check MinIO
    log "Checking MinIO..."
    if kubectl get statefulset minio -n data >/dev/null 2>&1; then
        local replicas=$(kubectl get statefulset minio -n data -o jsonpath='{.status.readyReplicas}' 2>/dev/null)
        if [[ "${replicas}" -ge 4 ]]; then
            success "MinIO is ready (${replicas} replicas)"
        else
            error "MinIO not ready (${replicas}/4 replicas)"
            failed=1
        fi
    else
        error "MinIO StatefulSet not found"
        failed=1
    fi
    
    # Check Istio
    log "Checking Istio..."
    if kubectl get gateway crypto-risk-gateway -n crypto-risk >/dev/null 2>&1; then
        success "Istio gateway exists"
    else
        error "Istio gateway not found"
        failed=1
    fi
    
    # Check monitoring
    log "Checking Prometheus..."
    if kubectl get deployment prometheus -n monitoring >/dev/null 2>&1; then
        local replicas=$(kubectl get deployment prometheus -n monitoring -o jsonpath='{.status.readyReplicas}' 2>/dev/null)
        if [[ "${replicas}" -ge 1 ]]; then
            success "Prometheus is ready (${replicas} replicas)"
        else
            error "Prometheus not ready"
            failed=1
        fi
    else
        error "Prometheus deployment not found"
        failed=1
    fi
    
    log "Checking Grafana..."
    if kubectl get deployment grafana -n monitoring >/dev/null 2>&1; then
        local replicas=$(kubectl get deployment grafana -n monitoring -o jsonpath='{.status.readyReplicas}' 2>/dev/null)
        if [[ "${replicas}" -ge 1 ]]; then
            success "Grafana is ready (${replicas} replicas)"
        else
            error "Grafana not ready"
            failed=1
        fi
    else
        error "Grafana deployment not found"
        failed=1
    fi
    
    log "Checking Tempo..."
    if kubectl get deployment tempo -n monitoring >/dev/null 2>&1; then
        local replicas=$(kubectl get deployment tempo -n monitoring -o jsonpath='{.status.readyReplicas}' 2>/dev/null)
        if [[ "${replicas}" -ge 1 ]]; then
            success "Tempo is ready (${replicas} replicas)"
        else
            error "Tempo not ready"
            failed=1
        fi
    else
        error "Tempo deployment not found"
        failed=1
    fi
    
    log "Checking Loki..."
    if kubectl get deployment loki -n monitoring >/dev/null 2>&1; then
        local replicas=$(kubectl get deployment loki -n monitoring -o jsonpath='{.status.readyReplicas}' 2>/dev/null)
        if [[ "${replicas}" -ge 1 ]]; then
            success "Loki is ready (${replicas} replicas)"
        else
            error "Loki not ready"
            failed=1
        fi
    else
        error "Loki deployment not found"
        failed=1
    fi
    
    # Check ArgoCD
    log "Checking ArgoCD..."
    if kubectl get deployment argocd-server -n argocd >/dev/null 2>&1; then
        local replicas=$(kubectl get deployment argocd-server -n argocd -o jsonpath='{.status.readyReplicas}' 2>/dev/null)
        if [[ "${replicas}" -ge 1 ]]; then
            success "ArgoCD is ready (${replicas} replicas)"
        else
            error "ArgoCD not ready"
            failed=1
        fi
    else
        error "ArgoCD deployment not found"
        failed=1
    fi
    
    # Check ArgoCD applications
    log "Checking ArgoCD applications..."
    local apps=$(kubectl get applications -n argocd -o jsonpath='{.items[*].metadata.name}' 2>/dev/null)
    local required_apps=("crypto-risk-infrastructure" "crypto-risk-base" "crypto-risk-kafka" "crypto-risk-data" "crypto-risk-istio" "crypto-risk-monitoring" "crypto-risk-services")
    for app in "${required_apps[@]}"; do
        if echo "${apps}" | grep -q "${app}"; then
            local sync_status=$(kubectl get application "${app}" -n argocd -o jsonpath='{.status.sync.status}' 2>/dev/null)
            local health_status=$(kubectl get application "${app}" -n argocd -o jsonpath='{.status.health.status}' 2>/dev/null)
            if [[ "${sync_status}" == "Synced" && "${health_status}" == "Healthy" ]]; then
                success "ArgoCD application '${app}' is Synced and Healthy"
            else
                error "ArgoCD application '${app}' status: Sync=${sync_status}, Health=${health_status}"
                failed=1
            fi
        else
            error "ArgoCD application '${app}' not found"
            failed=1
        fi
    done
    
    if [[ ${failed} -eq 0 ]]; then
        log "All Kubernetes verification checks passed!"
        return 0
    else
        error "Some Kubernetes verification checks failed"
        return 1
    fi
}

main() {
    log "Starting infrastructure verification (mode: ${MODE})"
    
    case "${MODE}" in
        local)
            verify_local
            ;;
        k8s)
            verify_k8s
            ;;
        *)
            error "Invalid mode: ${MODE}. Use 'local' or 'k8s'"
            exit 1
            ;;
    esac
}

main "$@"