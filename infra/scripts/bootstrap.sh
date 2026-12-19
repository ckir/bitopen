#!/usr/bin/env bash
# bootstrap.sh - Bootstrap the Cryptographic Risk Platform infrastructure
#
# This script provisions the complete infrastructure stack:
# - Kubernetes namespaces and network policies
# - Strimzi Kafka operator and Kafka cluster
# - TimescaleDB with hypertables
# - Redis Cluster
# - MinIO object storage
# - Istio service mesh
# - Prometheus/Grafana/Tempo/Loki monitoring stack
# - ArgoCD applications for GitOps
#
# Usage: ./bootstrap.sh [--local|--cluster] [--skip-operator-install]
#
# Requirements:
# - kubectl configured with cluster access
# - helm 3.x
# - kind or k3d for local development (if using --local)

set -euo pipefail

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Configuration
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INFRA_DIR="$(dirname "$SCRIPT_DIR")"
KUBECTL="${KUBECTL:-kubectl}"
HELM="${HELM:-helm}"
MODE="${MODE:-cluster}"
SKIP_OPERATOR_INSTALL="${SKIP_OPERATOR_INSTALL:-false}"
NAMESPACE="${NAMESPACE:-crypto-risk}"

log_info() {
    echo -e "${BLUE}[INFO]${NC} $*"
}

log_success() {
    echo -e "${GREEN}[SUCCESS]${NC} $*"
}

log_warning() {
    echo -e "${YELLOW}[WARNING]${NC} $*"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $*"
}

check_prerequisites() {
    log_info "Checking prerequisites..."
    
    if ! command -v "$KUBECTL" &> /dev/null; then
        log_error "kubectl not found. Please install kubectl."
        exit 1
    fi
    
    if ! command -v "$HELM" &> /dev/null; then
        log_error "helm not found. Please install helm 3.x."
        exit 1
    fi
    
    if ! "$KUBECTL" cluster-info &> /dev/null; then
        log_error "Cannot connect to Kubernetes cluster. Please configure kubectl."
        exit 1
    fi
    
    log_success "Prerequisites check passed"
}

install_strimzi_operator() {
    if [[ "$SKIP_OPERATOR_INSTALL" == "true" ]]; then
        log_info "Skipping Strimzi operator installation (--skip-operator-install)"
        return 0
    fi
    
    log_info "Installing Strimzi Kafka operator..."
    
    # Add Strimzi helm repo
    "$HELM" repo add strimzi https://strimzi.io/charts/ 2>/dev/null || true
    "$HELM" repo update
    
    # Install Strimzi operator
    "$HELM" upgrade --install strimzi-operator strimzi/strimzi-kafka-operator \
        --namespace kafka \
        --create-namespace \
        --version 0.38.0 \
        --wait \
        --timeout 5m
    
    log_success "Strimzi operator installed"
}

install_istio() {
    log_info "Installing Istio service mesh..."
    
    # Check if istioctl is available
    if ! command -v istioctl &> /dev/null; then
        log_warning "istioctl not found. Installing Istio via helm instead..."
        install_istio_via_helm
        return
    fi
    
    # Install Istio with demo profile (suitable for development)
    istioctl install --set profile=demo -y --skip-confirmation
    
    # Enable sidecar injection for namespaces
    "$KUBECTL" label namespace "$NAMESPACE" istio-injection=enabled --overwrite 2>/dev/null || true
    "$KUBECTL" label namespace monitoring istio-injection=enabled --overwrite 2>/dev/null || true
    "$KUBECTL" label namespace data istio-injection=enabled --overwrite 2>/dev/null || true
    
    log_success "Istio installed"
}

install_istio_via_helm() {
    "$HELM" repo add istio https://istio-release.storage.googleapis.com/charts 2>/dev/null || true
    "$HELM" repo update
    
    # Install base
    "$HELM" upgrade --install istio-base istio/base \
        --namespace istio-system \
        --create-namespace \
        --wait --timeout 5m
    
    # Install istiod
    "$HELM" upgrade --install istiod istio/istiod \
        --namespace istio-system \
        --wait --timeout 5m
    
    # Install ingress gateway
    "$HELM" upgrade --install istio-ingressgateway istio/gateway \
        --namespace istio-system \
        --wait --timeout 5m
    
    # Enable sidecar injection
    "$KUBECTL" label namespace "$NAMESPACE" istio-injection=enabled --overwrite 2>/dev/null || true
    "$KUBECTL" label namespace monitoring istio-injection=enabled --overwrite 2>/dev/null || true
    "$KUBECTL" label namespace data istio-injection=enabled --overwrite 2>/dev/null || true
}

install_argocd() {
    log_info "Installing ArgoCD..."
    
    "$KUBECTL" create namespace argocd --dry-run=client -o yaml | "$KUBECTL" apply -f -
    
    "$HELM" repo add argo https://argoproj.github.io/argo-helm 2>/dev/null || true
    "$HELM" repo update
    
    "$HELM" upgrade --install argocd argo/argo-cd \
        --namespace argocd \
        --set server.service.type=LoadBalancer \
        --set configs.params."server\.insecure"=true \
        --wait --timeout 10m
    
    log_success "ArgoCD installed"
}

apply_kubernetes_manifests() {
    log_info "Applying Kubernetes manifests..."
    
    # Apply in order: namespaces first, then operators, then resources
    log_info "Applying base manifests (namespaces, network policies)..."
    "$KUBECTL" apply -f "$INFRA_DIR/kubernetes/base/"
    
    log_info "Applying Kafka manifests..."
    "$KUBECTL" apply -f "$INFRA_DIR/kubernetes/kafka/"
    
    log_info "Applying TimescaleDB manifests..."
    "$KUBECTL" apply -f "$INFRA_DIR/kubernetes/timescaledb/"
    
    log_info "Applying Redis manifests..."
    "$KUBECTL" apply -f "$INFRA_DIR/kubernetes/redis/"
    
    log_info "Applying MinIO manifests..."
    "$KUBECTL" apply -f "$INFRA_DIR/kubernetes/minio/"
    
    log_info "Applying Istio manifests..."
    "$KUBECTL" apply -f "$INFRA_DIR/kubernetes/istio/"
    
    log_info "Applying monitoring manifests..."
    "$KUBECTL" apply -f "$INFRA_DIR/kubernetes/monitoring/"
    
    log_info "Applying ArgoCD applications..."
    "$KUBECTL" apply -f "$INFRA_DIR/argo/applications.yaml"
    
    log_success "All manifests applied"
}

wait_for_resources() {
    log_info "Waiting for resources to become ready..."
    
    # Wait for namespaces
    "$KUBECTL" wait --for=condition=Ready namespace/crypto-risk --timeout=60s 2>/dev/null || true
    "$KUBECTL" wait --for=condition=Ready namespace/kafka --timeout=60s 2>/dev/null || true
    "$KUBECTL" wait --for=condition=Ready namespace/data --timeout=60s 2>/dev/null || true
    "$KUBECTL" wait --for=condition=Ready namespace/monitoring --timeout=60s 2>/dev/null || true
    
    # Wait for Kafka cluster
    log_info "Waiting for Kafka cluster (this may take several minutes)..."
    "$KUBECTL" wait --for=condition=Ready kafka/crypto-risk-kafka -n kafka --timeout=600s 2>/dev/null || log_warning "Kafka cluster not ready yet, continuing..."
    
    # Wait for TimescaleDB
    log_info "Waiting for TimescaleDB..."
    "$KUBECTL" wait --for=condition=Ready pod -l app=timescaledb -n data --timeout=300s 2>/dev/null || log_warning "TimescaleDB not ready yet, continuing..."
    
    # Wait for Redis
    log_info "Waiting for Redis cluster..."
    "$KUBECTL" wait --for=condition=Ready pod -l app=redis-cluster -n data --timeout=300s 2>/dev/null || log_warning "Redis cluster not ready yet, continuing..."
    
    # Wait for MinIO
    log_info "Waiting for MinIO..."
    "$KUBECTL" wait --for=condition=Ready pod -l app=minio -n data --timeout=300s 2>/dev/null || log_warning "MinIO not ready yet, continuing..."
    
    # Wait for Prometheus
    log_info "Waiting for Prometheus..."
    "$KUBECTL" wait --for=condition=Ready pod -l app=prometheus -n monitoring --timeout=300s 2>/dev/null || log_warning "Prometheus not ready yet, continuing..."
    
    # Wait for Grafana
    log_info "Waiting for Grafana..."
    "$KUBECTL" wait --for=condition=Ready pod -l app=grafana -n monitoring --timeout=180s 2>/dev/null || log_warning "Grafana not ready yet, continuing..."
    
    # Wait for Tempo
    log_info "Waiting for Tempo..."
    "$KUBECTL" wait --for=condition=Ready pod -l app=tempo -n monitoring --timeout=180s 2>/dev/null || log_warning "Tempo not ready yet, continuing..."
    
    # Wait for Loki
    log_info "Waiting for Loki..."
    "$KUBECTL" wait --for=condition=Ready pod -l app=loki -n monitoring --timeout=180s 2>/dev/null || log_warning "Loki not ready yet, continuing..."
    
    log_success "Resource wait completed"
}

verify_deployment() {
    log_info "Running verification checks..."
    
    if [[ -f "$SCRIPT_DIR/verify-infra.sh" ]]; then
        "$SCRIPT_DIR/verify-infra.sh"
    else
        log_warning "verify-infra.sh not found, skipping detailed verification"
        basic_verification
    fi
}

basic_verification() {
    log_info "Running basic verification..."
    
    # Check pods
    log_info "Pod status:"
    "$KUBECTL" get pods -n crypto-risk
    "$KUBECTL" get pods -n kafka
    "$KUBECTL" get pods -n data
    "$KUBECTL" get pods -n monitoring
    
    # Check Kafka topics
    log_info "Kafka topics:"
    "$KUBECTL" get kafkatopics -n kafka
    
    # Check services
    log_info "Services:"
    "$KUBECTL" get svc -n crypto-risk
    "$KUBECTL" get svc -n kafka
    "$KUBECTL" get svc -n data
    "$KUBECTL" get svc -n monitoring
    
    log_success "Basic verification complete"
}

print_access_info() {
    log_info "=========================================="
    log_info "Infrastructure Bootstrap Complete!"
    log_info "=========================================="
    log_info ""
    log_info "Access Information:"
    log_info ""
    
    # Get LoadBalancer IPs if available
    local grafana_ip=$("$KUBECTL" get svc grafana -n monitoring -o jsonpath='{.status.loadBalancer.ingress[0].ip}' 2>/dev/null || echo "pending")
    local prometheus_ip=$("$KUBECTL" get svc prometheus -n monitoring -o jsonpath='{.status.loadBalancer.ingress[0].ip}' 2>/dev/null || echo "pending")
    local kafka_ip=$("$KUBECTL" get svc crypto-risk-kafka-external-bootstrap -n kafka -o jsonpath='{.status.loadBalancer.ingress[0].ip}' 2>/dev/null || echo "pending")
    local minio_ip=$("$KUBECTL" get svc minio -n data -o jsonpath='{.status.loadBalancer.ingress[0].ip}' 2>/dev/null || echo "pending")
    
    log_info "  Grafana:      http://${grafana_ip}:3000 (admin / changeme-in-production)"
    log_info "  Prometheus:   http://${prometheus_ip}:9090"
    log_info "  Kafka:        ${kafka_ip}:9094 (SCRAM-SHA-512)"
    log_info "  MinIO:        http://${minio_ip}:9000 (minioadmin / changeme-in-production)"
    log_info "  MinIO Console: http://${minio_ip}:9001"
    log_info ""
    log_info "TimescaleDB:    Internal only (timescaledb.data.svc.cluster.local:5432)"
    log_info "Redis:          Internal only (redis-cluster.data.svc.cluster.local:6379)"
    log_info ""
    log_info "To run verification: ./infra/scripts/verify-infra.sh"
    log_info "To access locally via port-forward:"
    log_info "  kubectl port-forward -n monitoring svc/grafana 3000:3000"
    log_info "  kubectl port-forward -n monitoring svc/prometheus 9090:9090"
    log_info "  kubectl port-forward -n data svc/timescaledb 5432:5432"
    log_info "  kubectl port-forward -n data svc/redis-cluster 6379:6379"
    log_info "  kubectl port-forward -n data svc/minio 9000:9000"
    log_info ""
}

main() {
    log_info "Starting Cryptographic Risk Platform infrastructure bootstrap..."
    log_info "Mode: $MODE"
    
    check_prerequisites
    
    if [[ "$MODE" == "local" ]]; then
        log_info "Starting local development stack with docker-compose..."
        cd "$INFRA_DIR/docker"
        docker-compose -f docker-compose.dev.yml up -d
        log_success "Local development stack started"
        print_local_access_info
        return 0
    fi
    
    install_strimzi_operator
    install_istio
    install_argocd
    apply_kubernetes_manifests
    wait_for_resources
    verify_deployment
    print_access_info
    
    log_success "Bootstrap completed successfully!"
}

print_local_access_info() {
    log_info "=========================================="
    log_info "Local Development Stack Running!"
    log_info "=========================================="
    log_info ""
    log_info "Access Information (localhost):"
    log_info "  Grafana:       http://localhost:3000 (admin / changeme-in-production)"
    log_info "  Prometheus:    http://localhost:9090"
    log_info "  Kafka:         localhost:9092"
    log_info "  TimescaleDB:   localhost:5432 (crypto_risk / changeme-in-production)"
    log_info "  Redis:         localhost:6379 (password: changeme-in-production)"
    log_info "  MinIO:         http://localhost:9000 (minioadmin / changeme-in-production)"
    log_info "  MinIO Console: http://localhost:9001"
    log_info "  Tempo:         http://localhost:3200"
    log_info "  Loki:          http://localhost:3100"
    log_info ""
    log_info "To stop: docker-compose -f infra/docker/docker-compose.dev.yml down"
    log_info "To view logs: docker-compose -f infra/docker/docker-compose.dev.yml logs -f"
}

# Parse arguments
while [[ $# -gt 0 ]]; do
    case $1 in
        --local)
            MODE="local"
            shift
            ;;
        --cluster)
            MODE="cluster"
            shift
            ;;
        --skip-operator-install)
            SKIP_OPERATOR_INSTALL="true"
            shift
            ;;
        --help|-h)
            echo "Usage: $0 [--local|--cluster] [--skip-operator-install]"
            echo "  --local                 Start local development stack with docker-compose"
            echo "  --cluster               Deploy to Kubernetes cluster (default)"
            echo "  --skip-operator-install Skip Strimzi operator installation"
            exit 0
            ;;
        *)
            log_error "Unknown option: $1"
            exit 1
            ;;
    esac
done

main