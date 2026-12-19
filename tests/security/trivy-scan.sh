#!/bin/bash
# Trivy Container Security Scanner
# Run with: ./tests/security/trivy-scan.sh

set -euo pipefail

# Configuration
IMAGES=(
    "crypto-risk/ingestion-service:latest"
    "crypto-risk/signal-engine:latest"
    "crypto-risk/alerting-service:latest"
    "crypto-risk/market-data-service:latest"
    "crypto-risk/backtest-engine:latest"
    "crypto-risk/portfolio-optimizer:latest"
    "crypto-risk/derivative-pricer:latest"
    "crypto-risk/api-gateway:latest"
    "crypto-risk/research-api:latest"
)

SEVERITY="HIGH,CRITICAL"
EXIT_CODE=0
REPORT_DIR="security-reports"
TIMESTAMP=$(date +%Y%m%d-%H%M%S)

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Create report directory
mkdir -p "${REPORT_DIR}"

echo "========================================="
echo "Trivy Security Scan"
echo "Timestamp: ${TIMESTAMP}"
echo "Severity: ${SEVERITY}"
echo "Images: ${#IMAGES[@]}"
echo "========================================="

# Check if trivy is installed
if ! command -v trivy &> /dev/null; then
    echo -e "${RED}Error: trivy not installed${NC}"
    echo "Install: https://aquasecurity.github.io/trivy/latest/getting-started/installation/"
    exit 1
fi

# Update trivy database
echo "Updating Trivy vulnerability database..."
trivy image --download-db-only

# Scan each image
for IMAGE in "${IMAGES[@]}"; do
    echo ""
    echo "-----------------------------------------"
    echo "Scanning: ${IMAGE}"
    echo "-----------------------------------------"
    
    SAFE_NAME=$(echo "${IMAGE}" | sed 's/[/:]/_/g')
    REPORT_FILE="${REPORT_DIR}/trivy-${SAFE_NAME}-${TIMESTAMP}.json"
    SARIF_FILE="${REPORT_DIR}/trivy-${SAFE_NAME}-${TIMESTAMP}.sarif"
    TABLE_FILE="${REPORT_DIR}/trivy-${SAFE_NAME}-${TIMESTAMP}.txt"
    
    # Scan with JSON output for CI/CD
    if trivy image \
        --exit-code 1 \
        --scanners vuln,secret,misconfig \
        --severity "${SEVERITY}" \
        --format json \
        --output "${REPORT_FILE}" \
        "${IMAGE}"; then
        
        echo -e "${GREEN}✓ Scan completed (no ${SEVERITY} vulnerabilities)${NC}"
    else
        SCAN_EXIT=$?
        if [ $SCAN_EXIT -eq 1 ]; then
            echo -e "${RED}✗ Vulnerabilities found!${NC}"
            EXIT_CODE=1
        else
            echo -e "${RED}✗ Scan failed with exit code ${SCAN_EXIT}${NC}"
            EXIT_CODE=1
        fi
    fi
    
    # Generate human-readable table
    trivy image \
        --exit-code 1 \
        --scanners vuln,secret,misconfig \
        --severity "${SEVERITY}" \
        --format table \
        --output "${TABLE_FILE}" \
        "${IMAGE}" 2>/dev/null || true
    
    # Generate SARIF for GitHub Security tab
    trivy image \
        --exit-code 1 \
        --scanners vuln,secret,misconfig \
        --severity "${SEVERITY}" \
        --format sarif \
        --output "${SARIF_FILE}" \
        "${IMAGE}" 2>/dev/null || true
    
    # Show summary
    if [ -f "${REPORT_FILE}" ]; then
        VULN_COUNT=$(jq -r '.Results[]?.Vulnerabilities | length // 0' "${REPORT_FILE}" 2>/dev/null | awk '{sum+=$1} END {print sum}')
        if [ -n "${VULN_COUNT}" ] && [ "${VULN_COUNT}" -gt 0 ]; then
            echo -e "${YELLOW}  Found ${VULN_COUNT} ${SEVERITY} vulnerabilities${NC}"
            # Show top 5
            jq -r '.Results[]?.Vulnerabilities[]? | "\(.VulnerabilityID) \(.Severity) \(.PkgName) \(.InstalledVersion) -> \(.FixedVersion // "no fix")"' "${REPORT_FILE}" 2>/dev/null | head -5 | while read -r line; do
                echo "    ${line}"
            done

# Scan Kubernetes / IaC manifests
echo ""
echo "========================================="
echo "Trivy Config Scan (Kubernetes manifests)"
echo "========================================="
for K8S_DIR in infra/kubernetes services/*/k8s; do
    if [ -d "${K8S_DIR}" ]; then
        echo "Scanning config: ${K8S_DIR}"
        if trivy config --exit-code 1 --severity "${SEVERITY}" "${K8S_DIR}"; then
            echo -e "${GREEN}✓ Config scan passed: ${K8S_DIR}${NC}"
        else
            echo -e "${RED}✗ Config misconfigurations found in ${K8S_DIR}${NC}"
            EXIT_CODE=1
        fi
    fi
done
        else
            echo -e "${GREEN}  No ${SEVERITY} vulnerabilities found${NC}"
        fi
    fi
done

# Scan Kubernetes / IaC manifests
echo ""
echo "========================================="
echo "Trivy Config Scan (Kubernetes manifests)"
echo "========================================="
for K8S_DIR in infra/kubernetes services/*/k8s; do
    if [ -d "${K8S_DIR}" ]; then
        echo "Scanning config: ${K8S_DIR}"
        if trivy config --exit-code 1 --severity "${SEVERITY}" "${K8S_DIR}"; then
            echo -e "${GREEN}✓ Config scan passed: ${K8S_DIR}${NC}"
        else
            echo -e "${RED}✗ Config misconfigurations found in ${K8S_DIR}${NC}"
            EXIT_CODE=1
        fi
    fi
done

# Summary
echo ""
echo "========================================="
echo "Scan Summary"
echo "========================================="

TOTAL_VULNS=0
for IMAGE in "${IMAGES[@]}"; do
    SAFE_NAME=$(echo "${IMAGE}" | sed 's/[/:]/_/g')
    REPORT_FILE="${REPORT_DIR}/trivy-${SAFE_NAME}-${TIMESTAMP}.json"
    
    if [ -f "${REPORT_FILE}" ]; then
        VULN_COUNT=$(jq -r '.Results[]?.Vulnerabilities | length // 0' "${REPORT_FILE}" 2>/dev/null | awk '{sum+=$1} END {print sum}')
        if [ -n "${VULN_COUNT}" ]; then
            TOTAL_VULNS=$((TOTAL_VULNS + VULN_COUNT))
            if [ "${VULN_COUNT}" -gt 0 ]; then
                echo -e "${RED}${IMAGE}: ${VULN_COUNT} vulnerabilities${NC}"
            else
                echo -e "${GREEN}${IMAGE}: Clean${NC}"
            fi
        fi
    fi
done

# Scan Kubernetes / IaC manifests
echo ""
echo "========================================="
echo "Trivy Config Scan (Kubernetes manifests)"
echo "========================================="
for K8S_DIR in infra/kubernetes services/*/k8s; do
    if [ -d "${K8S_DIR}" ]; then
        echo "Scanning config: ${K8S_DIR}"
        if trivy config --exit-code 1 --severity "${SEVERITY}" "${K8S_DIR}"; then
            echo -e "${GREEN}✓ Config scan passed: ${K8S_DIR}${NC}"
        else
            echo -e "${RED}✗ Config misconfigurations found in ${K8S_DIR}${NC}"
            EXIT_CODE=1
        fi
    fi
done

echo ""
echo "Total ${SEVERITY} vulnerabilities: ${TOTAL_VULNS}"
echo "Reports saved to: ${REPORT_DIR}/"

# Generate consolidated report
CONSOLIDATED="${REPORT_DIR}/trivy-consolidated-${TIMESTAMP}.json"
jq -n --arg timestamp "${TIMESTAMP}" --arg severity "${SEVERITY}" \
    '{timestamp: $timestamp, severity: $severity, images: []}' \
    > "${CONSOLIDATED}"

for IMAGE in "${IMAGES[@]}"; do
    SAFE_NAME=$(echo "${IMAGE}" | sed 's/[/:]/_/g')
    REPORT_FILE="${REPORT_DIR}/trivy-${SAFE_NAME}-${TIMESTAMP}.json"
    
    if [ -f "${REPORT_FILE}" ]; then
        jq --arg image "${IMAGE}" --slurpfile data "${REPORT_FILE}" \
            '.images += [{"image": $image, "results": $data[0]}]' \
            "${CONSOLIDATED}" > "${CONSOLIDATED}.tmp" && mv "${CONSOLIDATED}.tmp" "${CONSOLIDATED}"
    fi
done

# Scan Kubernetes / IaC manifests
echo ""
echo "========================================="
echo "Trivy Config Scan (Kubernetes manifests)"
echo "========================================="
for K8S_DIR in infra/kubernetes services/*/k8s; do
    if [ -d "${K8S_DIR}" ]; then
        echo "Scanning config: ${K8S_DIR}"
        if trivy config --exit-code 1 --severity "${SEVERITY}" "${K8S_DIR}"; then
            echo -e "${GREEN}✓ Config scan passed: ${K8S_DIR}${NC}"
        else
            echo -e "${RED}✗ Config misconfigurations found in ${K8S_DIR}${NC}"
            EXIT_CODE=1
        fi
    fi
done

echo "Consolidated report: ${CONSOLIDATED}"

# Exit with appropriate code
if [ ${EXIT_CODE} -ne 0 ]; then
    echo -e "${RED}Security scan FAILED - vulnerabilities found${NC}"
    exit 1
else
    echo -e "${GREEN}Security scan PASSED - no ${SEVERITY} vulnerabilities${NC}"
    exit 0
fi