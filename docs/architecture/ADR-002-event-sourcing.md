# ADR-002: Event Sourcing and CQRS for Cryptanalytic Signal Pipeline

## Status
Accepted

## Context
The signal generation pipeline processes cryptanalytic events from multiple sources (arXiv, ePrint, NIST, GitHub, Twitter/X) and must:
1. Maintain complete audit trail of all evidence and scoring decisions
2. Support point-in-time queries for backtesting (no lookahead bias)
3. Enable replay for model updates and regulatory review
4. Handle high-throughput ingestion with exactly-once semantics
5. Provide real-time signal updates to downstream consumers

## Decision
We implement **Event Sourcing** with **CQRS (Command Query Responsibility Segregation)** for the signal pipeline:

### Event Store (Apache Kafka)
- **`cryptanalytic.events.v1`**: Raw ingested events from all sources
  - Schema: `event_id`, `source`, `title`, `abstract`, `url`, `published_at`, `curves[]`, `claim_type`, `claimed_constant`, `previous_constant`
  - Retention: 7 years (regulatory)
  - Partitions: by `curve` for ordering guarantees

- **`signals.v1`**: Generated signals (read model projection)
  - Schema: `signal_id`, `curve`, `break_prob_1y`, `break_prob_5y`, `expected_constant`, `confidence`, `evidence_ids[]`, `model_version`, `timestamp`
  - Compacted topic (latest signal per curve)
  - Also written to TimescaleDB for historical queries

- **`signal_engine.commands.v1`**: Commands for signal engine (reprocessing, model updates)
  - Schema: `command_id`, `type` (REPROCESS, UPDATE_MODEL, RECALIBRATE), `params`, `requested_at`, `requested_by`

### Command Side (Signal Engine)
- Consumes `cryptanalytic.events.v1` via Kafka consumer group
- Deduplicates events by `event_id` (idempotent)
- Scores events with HeuristicScorer + BayesianUpdater
- Produces `signals.v1` with exactly-once semantics (transactional producer)
- Handles commands from `signal_engine.commands.v1` for reprocessing

### Query Side (API Gateway + TimescaleDB)
- TimescaleDB `signals` hypertable for historical queries
- Continuous aggregates for 1h/1d rollups
- GraphQL API serves latest signal (from Kafka compacted topic) and history (from TimescaleDB)
- WebSocket subscriptions push real-time updates from `signals.v1`

## Event Flow
```
Source (arXiv/ePrint/NIST/GitHub/Twitter)
    │
    ▼
Ingestion Service (Rust)
    │  - Fetches, parses, normalizes
    │  - Deduplicates cross-source
    │  - Produces to cryptanalytic.events.v1
    ▼
Kafka: cryptanalytic.events.v1 (partitioned by curve)
    │
    ▼
Signal Engine (Python)
    │  - Consumes events
    │  - Heuristic scoring + Bayesian updating
    │  - Produces to signals.v1 (transactional)
    ▼
Kafka: signals.v1 (compacted by curve)
    │
    ├──▶ API Gateway (GraphQL subscriptions)
    │
    └──▶ TimescaleDB (via Kafka Connect / consumer)
         │
         ▼
    Historical queries, backtesting, research
```

## Schema Evolution
- Protobuf schemas in `proto/` directory (single source of truth)
- Managed with `buf` for breaking change detection
- Kafka messages use Protobuf binary encoding with a `content-type` header (`application/x-protobuf`)
- Forward/backward compatibility required

## Exactly-Once Semantics
- Ingestion: Kafka transactions for `cryptanalytic.events.v1`
- Signal Engine: Idempotent write-then-produce pattern (replacing dual-write 2PC): upsert to TimescaleDB first (enforcing uniqueness on `event_id`), then produce to `signals.v1`
- Deduplication: `event_id` tracked in Redis + TimescaleDB unique constraint

## Replay Capability
- **Full replay**: Reset signal engine consumer group offset to earliest, reprocess all events
- **Partial replay**: Send `REPROCESS` command with date range to `signal_engine.commands.v1`
- **Model update**: Send `UPDATE_MODEL` command, triggers reprocessing with new model version
- **Backtesting**: Point-in-time queries on TimescaleDB `signals` table (immutable after write)

## Point-in-Time Queries for Backtesting
```sql
-- Get signal as of specific timestamp (no lookahead)
SELECT * FROM signals
WHERE curve = 'secp256k1' AND timestamp <= '2026-06-15 12:00:00'
ORDER BY timestamp DESC LIMIT 1;
```

TimescaleDB continuous aggregates ensure fast historical queries:
```sql
-- 1-hour rollup for backtesting
SELECT time_bucket('1 hour', timestamp) AS bucket,
       curve,
       AVG(break_prob_1y) AS avg_break_prob_1y,
       AVG(confidence) AS avg_confidence
FROM signals
GROUP BY bucket, curve;
```

## Consequences

### Positive
- Complete audit trail for regulatory compliance
- Reproducible signal generation for backtesting
- Real-time updates via Kafka compacted topics
- Independent scaling of ingestion, processing, query
- Exactly-once semantics prevent duplicate signals
- Schema evolution with Protobuf

### Negative
- Increased complexity (Kafka, dual write, replay logic)
- Eventual consistency between Kafka and TimescaleDB
- Need for idempotent consumers
- Operational burden of Kafka cluster
- Debugging requires distributed tracing

## Mitigation
- Kafka Connect for reliable TimescaleDB sync
- Outbox pattern for dual write reliability
- Comprehensive integration tests with testcontainers
- OpenTelemetry tracing across all services
- Runbook for replay procedures

## Alternatives Considered
1. **Direct DB writes**: Simpler but no audit trail, hard to replay, coupling between ingestion and storage
2. **CDC (Change Data Capture)**: Adds latency, complex setup, still needs event log for replay
3. **Pure Request-Response**: No audit trail, cannot reconstruct state, poor for backtesting

## References
- [Event Sourcing](https://martinfowler.com/eaaDev/EventSourcing.html)
- [CQRS](https://martinfowler.com/bliki/CQRS.html)
- [Kafka Exactly-Once Semantics](https://docs.confluent.io/platform/current/streams/developer-guide/exactly-once.html)
- [ADR-001: Polyglot Microservices](./ADR-001-polyglot-microservices.md)