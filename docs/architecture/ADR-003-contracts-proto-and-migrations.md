# ADR-003: Contracts, Proto, and Migrations

## Status
Accepted

## Context
In a polyglot microservices architecture (Rust, Go, Python, TypeScript), schema drift between services, inconsistent port conventions, isolated Docker build contexts, and duplicated database migration scripts cause integration failures and operational friction.

## Decision

### 1. `proto/` as the Single Source of Truth
- All inter-service contracts (Kafka events and gRPC services) are defined in `proto/` and managed with `buf`.
- **Kafka**: Messages use Protobuf binary encoding with a `content-type` header (`application/x-protobuf`).
- **gRPC**: All gRPC servers listen on `:50051`.
- **Observability & Health**: All services expose HTTP `/health`, `/ready`, and `/metrics` endpoints on `:9090`.

### 2. `db/migrations/` as the Single DB Schema Source
- All TimescaleDB / PostgreSQL schema definitions and migrations live exclusively in `db/migrations/`.
- Services do not maintain separate or duplicate DDL scripts.

### 3. Root Docker Build Contexts
- All service Dockerfiles use the repository root as their build context so they can directly reference `proto/` for code generation and `db/migrations/` where needed.

### 4. `api-gateway` Protocol Surface
- The `api-gateway` exposes REST routes alongside GraphQL and WebSocket (`graphql-ws`) endpoints, backed by the same downstream gRPC/Kafka contracts.

## Consequences
- Eliminates schema drift across Rust, Go, Python, and TypeScript services.
- Standardizes service discovery, health checks, and Prometheus scraping (`:50051` gRPC, `:9090` HTTP).
- Simplifies CI/CD builds with a uniform root Docker context.

## References
- [ADR-001: Polyglot Microservices](./ADR-001-polyglot-microservices.md)
- [ADR-002: Event Sourcing and CQRS](./ADR-002-event-sourcing.md)
