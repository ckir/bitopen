#!/usr/bin/env bash
# verify-infra.sh - Verify Cryptographic Risk Platform infrastructure
#
# This script performs comprehensive verification of the deployed infrastructure:
# - Kubernetes cluster health
# - Kafka cluster and topics
# - TimescaleDB hypertables
# - Redis cluster
# - MinIO buckets
# - Istio service mesh
# - Prometheus/Grafana/Tempo/Loki monitoring stack
#
# Usage: ./verify-infra.sh [--namespace NAMESPACE] [--verbose]

set -euo pipefail

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Configuration
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
KUBECTL="${KUBECTL:-kubectl}"
NAMESPACE="${NAMESPACE:-crypto-risk}"
VERBOSE="${VERBOSE:-false}"

# Counters
PASSED=0
FAILED=0
WARNINGS=0

log_info() {
    echo -e "${BLUE}[INFO]${NC} $*"
}

log_success() {
    echo -e "${GREEN}[PASS]${NC} $*"
    ((PASSED++))
}

log_warning() {
    echo -e "${YELLOW}[WARN]${NC} $*"
    ((WARNINGS++))
}

log_error() {
    echo -e "${RED}[FAIL]${NC} $*"
    ((FAILED++))
}

log_verbose() {
    if [[ "$VERBOSE" == "true" ]]; then
        echo -e "${BLUE}[DEBUG]${NC} $*"
    fi
}

# Check if kubectl is available and cluster is accessible
check_kubectl() {
    log_info "Checking kubectl access..."
    if ! command -v "$KUBECTL" &> /dev/null; then
        log_error "kubectl not found"
        return 1
    fi
    
    if ! "$KUBECTL" cluster-info &> /dev/null; then
        log_error "Cannot connect to Kubernetes cluster"
        return 1
    fi
    
    log_success "kubectl access OK"
    return 0
}

# Verify Kubernetes cluster has minimum nodes
verify_k8s_cluster() {
    log_info "Verifying Kubernetes cluster..."
    
    local node_count=$("$KUBECTL" get nodes --no-headers 2>/dev/null | wc -l)
    if [[ $node_count -lt 3 ]]; then
        log_warning "Cluster has $node_count nodes (recommended: >=3)"
    else
        log_success "Cluster has $node_count nodes"
    fi
    
    # Check node readiness
    local not_ready=$("$KUBECTL" get nodes --no-headers 2>/dev/null | awk '$2 != "Ready" {print $1}' | wc -l)
    if [[ $not_ready -gt 0 ]]; then
        log_error "$not_ready node(s) not Ready"
    else
        log_success "All nodes are Ready"
    fi
    
    # Check system pods
    local system_pods_not_running=$("$KUBECTL" get pods -n kube-system --no-headers 2>/dev/null | awk '$3 != "Running" && $3 != "Completed" {print $1}' | wc -l)
    if [[ $system_pods_not_running -gt 0 ]]; then
        log_warning "$system_pods_not_running system pod(s) not Running"
    else
        log_success "All system pods Running"
    fi
}

# Verify namespaces exist
verify_namespaces() {
    log_info "Verifying namespaces..."
    
    for ns in crypto-risk kafka data monitoring argocd istio-system; do
        if "$KUBECTL" get namespace "$ns" &> /dev/null; then
            log_success "Namespace '$ns' exists"
        else
            log_error "Namespace '$ns' not found"
        fi
    done
}

# Verify Kafka cluster
verify_kafka() {
    log_info "Verifying Kafka cluster..."
    
    # Check Kafka custom resource
    if "$KUBECTL" get kafka crypto-risk-kafka -n kafka &> /dev/null; then
        log_success "Kafka custom resource exists"
        
        # Check Kafka condition
        local kafka_ready=$("$KUBECTL" get kafka crypto-risk-kafka -n kafka -o jsonpath='{.status.conditions[?(@.type=="Ready")].status}' 2>/dev/null)
        if [[ "$kafka_ready" == "True" ]]; then
            log_success "Kafka cluster is Ready"
        else
            log_warning "Kafka cluster not Ready yet (status: $kafka_ready)"
        fi
    else
        log_error "Kafka custom resource not found"
    fi
    
    # Check Kafka pods
    local kafka_pods=$("$KUBECTL" get pods -n kafka -l strimzi.io/name=crypto-risk-kafka-kafka --no-headers 2>/dev/null | wc -l)
    local kafka_running=$("$KUBECTL" get pods -n kafka -l strimzi.io/name=crypto-risk-kafka-kafka --no-headers 2>/dev/null | awk '$3 == "Running" {count++} END {print count+0}')
    log_info "Kafka pods: $kafka_running/$kafka_pods Running"
    if [[ $kafka_running -eq $kafka_pods && $kafka_pods -gt 0 ]]; then
        log_success "All Kafka broker pods Running"
    elif [[ $kafka_pods -eq 0 ]]; then
        log_error "No Kafka broker pods found"
    else
        log_warning "Some Kafka broker pods not Running"
    fi
    
    # Check Zookeeper pods
    local zk_pods=$("$KUBECTL" get pods -n kafka -l strimzi.io/name=crypto-risk-kafka-zookeeper --no-headers 2>/dev/null | wc -l)
    local zk_running=$("$KUBECTL" get pods -n kafka -l strimzi.io/name=crypto-risk-kafka-zookeeper --no-headers 2>/dev/null | awk '$3 == "Running" {count++} END {print count+0}')
    log_info "Zookeeper pods: $zk_running/$zk_pods Running"
    if [[ $zk_running -eq $zk_pods && $zk_pods -gt 0 ]]; then
        log_success "All Zookeeper pods Running"
    elif [[ $zk_pods -eq 0 ]]; then
        log_error "No Zookeeper pods found"
    else
        log_warning "Some Zookeeper pods not Running"
    fi
    
    # Verify Kafka topics
    log_info "Verifying Kafka topics..."
    local required_topics=("cryptanalytic.events.v1" "signals.v1" "market.ticks.v1" "alerts.v1" "backtest.jobs.v1" "portfolio.orders.v1" "derivative.pricing.v1")
    local topics_found=0
    
    for topic in "${required_topics[@]}"; do
        if "$KUBECTL" get kafkatopic "$topic" -n kafka &> /dev/null; then
            log_verbose "Topic '$topic' exists"
            ((topics_found++))
        else
            log_error "Topic '$topic' not found"
        fi
    done
    
    if [[ $topics_found -eq ${#required_topics[@]} ]]; then
        log_success "All ${#required_topics[@]} required Kafka topics exist"
    fi
    
    # Check Kafka users
    if "$KUBECTL" get kafkauser crypto-risk-producer -n kafka &> /dev/null; then
        log_success "Kafka producer user exists"
    else
        log_warning "Kafka producer user not found"
    fi
    
    if "$KUBECTL" get kafkauser crypto-risk-consumer -n kafka &> /dev/null; then
        log_success "Kafka consumer user exists"
    else
        log_warning "Kafka consumer user not found"
    fi
}

# Verify TimescaleDB
verify_timescaledb() {
    log_info "Verifying TimescaleDB..."
    
    # Check StatefulSet
    if "$KUBECTL" get statefulset timescaledb -n data &> /dev/null; then
        log_success "TimescaleDB StatefulSet exists"
        
        local replicas=$("$KUBECTL" get statefulset timescaledb -n data -o jsonpath='{.spec.replicas}')
        local ready_replicas=$("$KUBECTL" get statefulset timescaledb -n data -o jsonpath='{.status.readyReplicas}' 2>/dev/null || echo "0")
        log_info "TimescaleDB replicas: $ready_replicas/$replicas Ready"
        if [[ $ready_replicas -eq $replicas ]]; then
            log_success "All TimescaleDB replicas Ready"
        else
            log_warning "TimescaleDB not fully Ready"
        fi
    else
        log_error "TimescaleDB StatefulSet not found"
        return
    fi
    
    # Check pods
    local pods=$("$KUBECTL" get pods -n data -l app=timescaledb --no-headers 2>/dev/null | wc -l)
    local running=$("$KUBECTL" get pods -n data -l app=timescaledb --no-headers 2>/dev/null | awk '$3 == "Running" {count++} END {print count+0}')
    if [[ $running -eq $pods && $pods -gt 0 ]]; then
        log_success "TimescaleDB pod(s) Running"
    else
        log_warning "TimescaleDB pod(s) not all Running ($running/$pods)"
    fi
    
    # Check service
    if "$KUBECTL" get svc timescaledb -n data &> /dev/null; then
        log_success "TimescaleDB service exists"
    else
        log_error "TimescaleDB service not found"
    fi
    
    # Try to verify hypertables via port-forward (if we can connect)
    log_info "Checking TimescaleDB hypertables (requires port-forward or direct access)..."
    log_verbose "To verify hypertables manually: kubectl port-forward -n data svc/timescaledb 5432:5432"
    log_verbose "Then connect with: psql -h localhost -U crypto_risk -d crypto_risk -c \"SELECT hypertable_name FROM timescaledb_information.hypertables;\""
}

# Verify Redis cluster
verify_redis() {
    log_info "Verifying Redis cluster..."
    
    # Check StatefulSet
    if "$KUBECTL" get statefulset redis-cluster -n data &> /dev/null; then
        log_success "Redis cluster StatefulSet exists"
        
        local replicas=$("$KUBECTL" get statefulset redis-cluster -n data -o jsonpath='{.spec.replicas}')
        local ready_replicas=$("$KUBECTL" get statefulset redis-cluster -n data -o jsonpath='{.status.readyReplicas}' 2>/dev/null || echo "0")
        log_info "Redis replicas: $ready_replicas/$replicas Ready"
        if [[ $ready_replicas -eq $replicas ]]; then
            log_success "All Redis replicas Ready"
        else
            log_warning "Redis cluster not fully Ready"
        fi
    else
        log_error "Redis cluster StatefulSet not found"
        return
    fi
    
    # Check pods
    local pods=$("$KUBECTL" get pods -n data -l app=redis-cluster --no-headers 2>/dev/null | wc -l)
    local running=$("$KUBECTL" get pods -n data -l app=redis-cluster --no-headers 2>/dev/null | awk '$3 == "Running" {count++} END {print count+0}')
    if [[ $running -eq $pods && $pods -gt 0 ]]; then
        log_success "Redis pod(s) Running"
    else
        log_warning "Redis pod(s) not all Running ($running/$pods)"
    fi
    
    # Check init job
    if "$KUBECTL" get job redis-cluster-init -n data &> /dev/null; then
        local job_status=$("$KUBECTL" get job redis-cluster-init -n data -o jsonpath='{.status.conditions[?(@.type=="Complete")].status}' 2>/dev/null)
        if [[ "$job_status" == "True" ]]; then
            log_success "Redis cluster initialization job completed"
        else
            log_warning "Redis cluster initialization job not completed yet"
        fi
    else
        log_warning "Redis cluster initialization job not found"
    fi
    
    # Check services
    if "$KUBECTL" get svc redis-cluster -n data &> /dev/null; then
        log_success "Redis cluster service exists"
    else
        log_error "Redis cluster service not found"
    fi
}

# Verify MinIO
verify_minio() {
    log_info "Verifying MinIO..."
    
    # Check StatefulSet
    if "$KUBECTL" get statefulset minio -n data &> /dev/null; then
        log_success "MinIO StatefulSet exists"
        
        local replicas=$("$KUBECTL" get statefulset minio -n data -o jsonpath='{.spec.replicas}')
        local ready_replicas=$("$KUBECTL" get statefulset minio -n data -o jsonpath='{.status.readyReplicas}' 2>/dev/null || echo "0")
        log_info "MinIO replicas: $ready_replicas/$replicas Ready"
        if [[ $ready_replicas -eq $replicas ]]; then
            log_success "All MinIO replicas Ready"
        else
            log_warning "MinIO not fully Ready"
        fi
    else
        log_error "MinIO StatefulSet not found"
        return
    fi
    
    # Check pods
    local pods=$("$KUBECTL" get pods -n data -l app=minio --no-headers 2>/dev/null | wc -l)
    local running=$("$KUBECTL" get pods -n data -l app=minio --no-headers 2>/dev/null | awk '$3 == "Running" {count++} END {print count+0}')
    if [[ $running -eq $pods && $pods -gt 0 ]]; then
        log_success "MinIO pod(s) Running"
    else
        log_warning "MinIO pod(s) not all Running ($running/$pods)"
    fi
    
    # Check service
    if "$KUBECTL" get svc minio -n data &> /dev/null; then
        log_success "MinIO service exists"
    else
        log_error "MinIO service not found"
    fi
    
    # Note about buckets
    log_info "MinIO buckets are created via init container. Verify with:"
    log_verbose "  kubectl port-forward -n data svc/minio 9000:9000"
    log_verbose "  mc alias set local http://localhost:9000 minioadmin changeme-in-production"
    log_verbose "  mc ls local"
}

# Verify Istio
verify_istio() {
    log_info "Verifying Istio service mesh..."
    
    # Check Istio pods
    local istio_pods=$("$KUBECTL" get pods -n istio-system --no-headers 2>/dev/null | wc -l)
    local istio_running=$("$KUBECTL" get pods -n istio-system --no-headers 2>/dev/null | awk '$3 == "Running" {count++} END {print count+0}')
    log_info "Istio pods: $istio_running/$istio_pods Running"
    if [[ $istio_running -eq $istio_pods && $istio_pods -gt 0 ]]; then
        log_success "All Istio pods Running"
    elif [[ $istio_pods -eq 0 ]]; then
        log_warning "No Istio pods found (Istio may not be installed)"
    else
        log_warning "Some Istio pods not Running"
    fi
    
    # Check Gateway
    if "$KUBECTL" get gateway crypto-risk-gateway -n crypto-risk &> /dev/null; then
        log_success "Crypto-risk gateway exists"
    else
        log_warning "Crypto-risk gateway not found"
    fi
    
    if "$KUBECTL" get gateway monitoring-gateway -n monitoring &> /dev/null; then
        log_success "Monitoring gateway exists"
    else
        log_warning "Monitoring gateway not found"
    fi
    
    # Check PeerAuthentication (mTLS)
    if "$KUBECTL" get peerauthentication default -n crypto-risk &> /dev/null; then
        local mtls_mode=$("$KUBECTL" get peerauthentication default -n crypto-risk -o jsonpath='{.spec.mtls.mode}')
        if [[ "$mtls_mode" == "STRICT" ]]; then
            log_success "STRICT mTLS enabled for crypto-risk namespace"
        else
            log_warning "mTLS mode is $mtls_mode (expected STRICT)"
        fi
    else
        log_warning "PeerAuthentication not found for crypto-risk namespace"
    fi
    
    # Check VirtualServices
    local vs_count=$("$KUBECTL" get virtualservices -n crypto-risk --no-headers 2>/dev/null | wc -l)
    log_info "VirtualServices in crypto-risk: $vs_count"
    if [[ $vs_count -gt 0 ]]; then
        log_success "VirtualServices configured"
    else
        log_warning "No VirtualServices found in crypto-risk namespace"
    fi
}

# Verify Monitoring Stack
verify_monitoring() {
    log_info "Verifying monitoring stack (Prometheus/Grafana/Tempo/Loki)..."
    
    # Prometheus
    if "$KUBECTL" get deployment prometheus -n monitoring &> /dev/null; then
        local prom_replicas=$("$KUBECTL" get deployment prometheus -n monitoring -o jsonpath='{.spec.replicas}')
        local prom_ready=$("$KUBECTL" get deployment prometheus -n monitoring -o jsonpath='{.status.readyReplicas}' 2>/dev/null || echo "0")
        log_info "Prometheus replicas: $prom_ready/$prom_replicas Ready"
        if [[ $prom_ready -eq $prom_replicas ]]; then
            log_success "Prometheus Ready"
        else
            log_warning "Prometheus not fully Ready"
        fi
    else
        log_error "Prometheus deployment not found"
    fi
    
    # Check Prometheus ServiceMonitors (via ConfigMap)
    if "$KUBECTL" get configmap prometheus-config -n monitoring &> /dev/null; then
        log_success "Prometheus configuration exists"
    else
        log_warning "Prometheus configuration not found"
    fi
    
    # Check Prometheus rules
    if "$KUBECTL" get configmap prometheus-rules -n monitoring &> /dev/null; then
        log_success "Prometheus alerting rules exist"
    else
        log_warning "Prometheus alerting rules not found"
    fi
    
    # Grafana
    if "$KUBECTL" get deployment grafana -n monitoring &> /dev/null; then
        local grafana_ready=$("$KUBECTL" get deployment grafana -n monitoring -o jsonpath='{.status.readyReplicas}' 2>/dev/null || echo "0")
        if [[ $grafana_ready -gt 0 ]]; then
            log_success "Grafana Ready"
        else
            log_warning "Grafana not Ready"
        fi
    else
        log_error "Grafana deployment not found"
    fi
    
    # Check Grafana datasources
    if "$KUBECTL" get configmap grafana-datasources -n monitoring &> /dev/null; then
        log_success "Grafana datasources configured"
    else
        log_warning "Grafana datasources not found"
    fi
    
    # Check Grafana dashboards
    if "$KUBECTL" get configmap grafana-dashboards -n monitoring &> /dev/null; then
        log_success "Grafana dashboards configured"
    else
        log_warning "Grafana dashboards not found"
    fi
    
    # Tempo
    if "$KUBECTL" get deployment tempo -n monitoring &> /dev/null; then
        local tempo_ready=$("$KUBECTL" get deployment tempo -n monitoring -o jsonpath='{.status.readyReplicas}' 2>/dev/null || echo "0")
        if [[ $tempo_ready -gt 0 ]]; then
            log_success "Tempo Ready"
        else
            log_warning "Tempo not Ready"
        fi
    else
        log_error "Tempo deployment not found"
    fi
    
    # Loki
    if "$KUBECTL" get deployment loki -n monitoring &> /dev/null; then
        local loki_ready=$("$KUBECTL" get deployment loki -n monitoring -o jsonpath='{.status.readyReplicas}' 2>/dev/null || echo "0")
        if [[ $loki_ready -gt 0 ]]; then
            log_success "Loki Ready"
        else
            log_warning "Loki not Ready"
        fi
    else
        log_error "Loki deployment not found"
    fi
    
    # Check monitoring services
    for svc in prometheus grafana tempo loki; do
        if "$KUBECTL" get svc "$svc" -n monitoring &> /dev/null; then
            log_verbose "Service $svc exists"
        else
            log_warning "Service $svc not found"
        fi
    done
}

# Verify Network Policies
verify_network_policies() {
    log_info "Verifying network policies..."
    
    local np_count=$("$KUBECTL" get networkpolicies -n crypto-risk --no-headers 2>/dev/null | wc -l)
    log_info "Network policies in crypto-risk: $np_count"
    if [[ $np_count -gt 0 ]]; then
        log_success "Network policies configured"
    else
        log_warning "No network policies found in crypto-risk namespace"
    fi
    
    # List them
    if [[ "$VERBOSE" == "true" ]]; then
        "$KUBECTL" get networkpolicies -n crypto-risk --no-headers 2>/dev/null | while read name _; do
            log_verbose "  - $name"
        done
    fi
}

# Verify ArgoCD Applications
verify_argocd() {
    log_info "Verifying ArgoCD applications..."
    
    local apps=("crypto-risk-infrastructure" "crypto-risk-base" "crypto-risk-kafka" "crypto-risk-data" "crypto-risk-istio" "crypto-risk-monitoring" "crypto-risk-services")
    
    for app in "${apps[@]}"; do
        if "$KUBECTL" get application "$app" -n argocd &> /dev/null; then
            local sync_status=$("$KUBECTL" get application "$app" -n argocd -o jsonpath='{.status.sync.status}' 2>/dev/null)
            local health_status=$("$KUBECTL" get application "$app" -n argocd -o jsonpath='{.status.health.status}' 2>/dev/null)
            log_verbose "ArgoCD app '$app': sync=$sync_status, health=$health_status"
            if [[ "$sync_status" == "Synced" && "$health_status" == "Healthy" ]]; then
                log_success "ArgoCD app '$app' Synced and Healthy"
            elif [[ "$sync_status" == "Synced" ]]; then
                log_success "ArgoCD app '$app' Synced (health: $health_status)"
            else
                log_warning "ArgoCD app '$app' not Synced (sync: $sync_status, health: $health_status)"
            fi
        else
            log_warning "ArgoCD app '$app' not found"
        fi
    done
}

# Verify Secrets exist (without revealing values)
verify_secrets() {
    log_info "Verifying secrets exist..."
    
    local secrets=(
        "kafka:crypto-risk-producer"
        "kafka:crypto-risk-consumer"
        "data:timescaledb-credentials"
        "data:redis-credentials"
        "data:minio-credentials"
        "monitoring:grafana-credentials"
    )
    
    for secret in "${secrets[@]}"; do
        local ns="${secret%%:*}"
        local name="${secret##*:}"
        if "$KUBECTL" get secret "$name" -n "$ns" &> /dev/null; then
            log_verbose "Secret $name in namespace $ns exists"
        else
            log_warning "Secret $name in namespace $ns not found"
        fi
    done
    
    log_success "Secret verification complete"
}

# Print summary
print_summary() {
    echo ""
    log_info "=========================================="
    log_info "Verification Summary"
    log_info "=========================================="
    log_success "Passed: $PASSED"
    log_warning "Warnings: $WARNINGS"
    log_error "Failed: $FAILED"
    log_info "=========================================="
    
    if [[ $FAILED -eq 0 ]]; then
        log_success "All critical checks passed!"
        return 0
    else
        log_error "Some checks failed. Please review the output above."
        return 1
    fi
}

# Parse arguments
while [[ $# -gt 0 ]]; do
    case $1 in
        --namespace|-n)
            NAMESPACE="$2"
            shift 2
            ;;
        --verbose|-v)
            VERBOSE="true"
            shift
            ;;
        --help|-h)
            echo "Usage: $0 [--namespace NAMESPACE] [--verbose]"
            echo "  --namespace NAMESPACE   Kubernetes namespace (default: crypto-risk)"
            echo "  --verbose               Enable verbose output"
            exit 0
            ;;
        *)
            log_error "Unknown option: $1"
            exit 1
            ;;
    esac
done

# Main execution
main() {
    log_info "Starting infrastructure verification..."
    log_info "Namespace: $NAMESPACE"
    log_info "Verbose: $VERBOSE"
    echo ""
    
    check_kubectl || exit 1
    echo ""
    
    verify_k8s_cluster
    echo ""
    
    verify_namespaces
    echo ""
    
    verify_kafka
    echo ""
    
    verify_timescaledb
    echo ""
    
    verify_redis
    echo ""
    
    verify_minio
    echo ""
    
    verify_istio
    echo ""
    
    verify_monitoring
    echo ""
    
    verify_network_policies
    echo ""
    
    verify_argocd
    echo ""
    
    verify_secrets
    echo ""
    
    print_summary
}

main