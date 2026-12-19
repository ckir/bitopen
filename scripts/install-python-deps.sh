#!/usr/bin/env bash
# Install third-party Python deps (runtime + dev/test extras) for all services.
# Tests run via PYTHONPATH, so the service packages themselves are not installed.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

python -m pip install --upgrade pip
python - <<'PY' > /tmp/py-reqs.txt
import glob, tomllib
reqs = {"grpcio-tools", "pytest", "pytest-asyncio", "pytest-mock", "grpcio", "protobuf"}
for f in glob.glob("services/*/pyproject.toml") + glob.glob("tests/*/pyproject.toml"):
    p = tomllib.load(open(f, "rb"))["project"]
    reqs.update(p.get("dependencies", []))
    for extra in ("dev", "test"):
        reqs.update(p.get("optional-dependencies", {}).get(extra, []))
print("\n".join(sorted(reqs)))
PY
python -m pip install -r /tmp/py-reqs.txt
python -m pip install -e gen/python
python -m pip install -e services/derivative-pricer  # builds the Rust extension via maturin (needs cargo)
