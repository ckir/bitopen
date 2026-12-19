.PHONY: verify verify-python verify-rust verify-go verify-ts

verify:
	./scripts/verify.sh all

verify-python:
	./scripts/verify.sh python

verify-rust:
	./scripts/verify.sh rust

verify-go:
	./scripts/verify.sh go

verify-ts:
	./scripts/verify.sh ts
