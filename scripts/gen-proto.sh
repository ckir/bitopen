#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

# 1. Go
mkdir -p gen/go
PATH="$(go env GOPATH)/bin:$PATH" buf generate proto --template proto/buf.gen.yaml

# 2. Python
mkdir -p gen/python/src
python3 -m grpc_tools.protoc \
  -I proto \
  --python_out=gen/python/src \
  --grpc_python_out=gen/python/src \
  proto/crypto_risk/v1/*.proto
touch gen/python/src/crypto_risk/__init__.py
touch gen/python/src/crypto_risk/v1/__init__.py

# 3. TypeScript (ts-proto via grpc_tools.protoc)
mkdir -p services/api-gateway/src/gen
python3 -m grpc_tools.protoc \
  -I proto \
  --plugin="protoc-gen-ts_proto=${ROOT_DIR}/services/api-gateway/node_modules/.bin/protoc-gen-ts_proto" \
  --ts_proto_out=services/api-gateway/src/gen \
  --ts_proto_opt=outputServices=grpc-js,esModuleInterop=true \
  proto/crypto_risk/v1/*.proto
