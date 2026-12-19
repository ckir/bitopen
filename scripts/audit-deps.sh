#!/bin/bash
# Multi-language dependency and secret audit script
# Run with: ./scripts/audit-deps.sh

set -uo pipefail

EXIT_CODE=0
SKIPPED=()
FAILED=()
PASSED=()

run_check() {
    local name="$1"
    local bin="$2"
    shift 2

    if ! command -v "${bin}" &> /dev/null; then
        echo "[SKIP] ${name}: '${bin}' not installed"
        SKIPPED+=("${name}")
        return 0
    fi

    echo "[RUN]  ${name}..."
    if "${bin}" "$@"; then
        echo "[PASS] ${name}"
        PASSED+=("${name}")
    else
        echo "[FAIL] ${name}"
        FAILED+=("${name}")
        EXIT_CODE=1
    fi
}

# 1. Node.js (npm audit --omit=dev)
if command -v npm &> /dev/null; then
    for pkg in $(find . -maxdepth 3 -name "package.json" -not -path "*/node_modules/*"); do
        dir=$(dirname "${pkg}")
        run_check "npm audit (${dir})" npm --prefix "${dir}" audit --omit=dev
    done
else
    echo "[SKIP] npm audit: 'npm' not installed"
    SKIPPED+=("npm audit")
fi

# 2. Python (pip-audit)
run_check "pip-audit" pip-audit

# 3. Rust (cargo audit)
if command -v cargo &> /dev/null && cargo audit --version &> /dev/null; then
    for toml in $(find . -maxdepth 3 -name "Cargo.toml"); do
        dir=$(dirname "${toml}")
        run_check "cargo audit (${dir})" cargo audit --manifest-path "${toml}"
    done
else
    echo "[SKIP] cargo audit: 'cargo-audit' not installed"
    SKIPPED+=("cargo audit")
fi

# 4. Go (govulncheck)
if command -v govulncheck &> /dev/null; then
    for gomod in $(find . -maxdepth 3 -name "go.mod"); do
        dir=$(dirname "${gomod}")
        run_check "govulncheck (${dir})" govulncheck -C "${dir}" ./...
    done
else
    echo "[SKIP] govulncheck: 'govulncheck' not installed"
    SKIPPED+=("govulncheck")
fi

# 5. Secrets (gitleaks)
run_check "gitleaks" gitleaks detect --source . --no-git

echo ""
echo "========================================="
echo "Dependency & Secret Audit Summary"
echo "========================================="
echo "Passed:  ${#PASSED[@]}"
echo "Failed:  ${#FAILED[@]}"
echo "Skipped: ${#SKIPPED[@]}"

exit "${EXIT_CODE}"
