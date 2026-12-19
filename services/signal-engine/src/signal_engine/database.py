"""TimescaleDB database operations for signal engine."""

import logging
from typing import Any
from uuid import UUID

import asyncpg

from signal_engine.config import settings
from signal_engine.models import Signal

logger = logging.getLogger(__name__)


class SignalDatabase:
    """Database operations for signals."""

    def __init__(self):
        self.pool: asyncpg.Pool | None = None

    async def connect(self):
        """Create connection pool."""
        self.pool = await asyncpg.create_pool(
            settings.database_url,
            min_size=1,
            max_size=settings.database_pool_size,
        )
        await self._init_schema()
        logger.info("Connected to TimescaleDB")

    async def close(self):
        """Close connection pool."""
        if self.pool:
            await self.pool.close()
            logger.info("Closed database connection")

    async def _init_schema(self):
        """Initialize database schema."""
        async with self.pool.acquire() as conn:
            # Create signals table if not exists
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS signals (
                    signal_id UUID PRIMARY KEY,
                    timestamp BIGINT NOT NULL,
                    curve VARCHAR(20) NOT NULL,
                    break_prob_1y DOUBLE PRECISION NOT NULL,
                    break_prob_5y DOUBLE PRECISION NOT NULL,
                    expected_constant DOUBLE PRECISION,
                    confidence DOUBLE PRECISION NOT NULL,
                    evidence_ids UUID[] NOT NULL,
                    model_version VARCHAR(50) NOT NULL,
                    metadata JSONB DEFAULT '{}',
                    created_at TIMESTAMPTZ DEFAULT NOW()
                );
            """)

            # Create hypertable if not already
            try:
                await conn.execute("""
                    SELECT create_hypertable('signals', 'timestamp',
                        if_not_exists => TRUE,
                        migrate_data => TRUE
                    );
                """)
            except asyncpg.exceptions.DuplicateObjectError:
                pass  # Already a hypertable

            # Create index on curve + timestamp for queries
            await conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_signals_curve_timestamp
                ON signals (curve, timestamp DESC);
            """)

            # Create index on model_version for version queries
            await conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_signals_model_version
                ON signals (model_version);
            """)

    async def upsert_signal(self, signal: Signal) -> None:
        """Insert signal (immutable - no updates)."""
        if not self.pool:
            raise RuntimeError("Database not connected")

        async with self.pool.acquire() as conn:
            await conn.execute("""
                INSERT INTO signals (
                    signal_id, timestamp, curve, break_prob_1y, break_prob_5y,
                    expected_constant, confidence, evidence_ids, model_version, metadata
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                ON CONFLICT (signal_id) DO NOTHING
            """,
                signal.signal_id,
                signal.timestamp,
                signal.curve.value,
                signal.break_prob_1y,
                signal.break_prob_5y,
                signal.expected_constant,
                signal.confidence,
                [str(eid) for eid in signal.evidence_ids],
                signal.model_version,
                signal.metadata,
            )

    async def get_latest_signal(self, curve: str) -> dict[str, Any] | None:
        """Get latest signal for a curve."""
        if not self.pool:
            raise RuntimeError("Database not connected")

        async with self.pool.acquire() as conn:
            row = await conn.fetchrow("""
                SELECT * FROM signals
                WHERE curve = $1
                ORDER BY timestamp DESC
                LIMIT 1
            """, curve)
            return dict(row) if row else None

    async def get_signals_for_backtest(
        self,
        curve: str,
        start_ts: int,
        end_ts: int,
        model_version: str | None = None,
    ) -> list[dict[str, Any]]:
        """Get signals for backtesting."""
        if not self.pool:
            raise RuntimeError("Database not connected")

        async with self.pool.acquire() as conn:
            query = """
                SELECT * FROM signals
                WHERE curve = $1 AND timestamp BETWEEN $2 AND $3
            """
            params = [curve, start_ts, end_ts]

            if model_version:
                query += " AND model_version = $4"
                params.append(model_version)

            query += " ORDER BY timestamp ASC"
            rows = await conn.fetch(query, *params)
            return [dict(row) for row in rows]

    async def get_break_probability_series(
        self,
        curve: str,
        start_ts: int,
        end_ts: int,
    ) -> list[dict[str, Any]]:
        """Get time series of break probabilities."""
        if not self.pool:
            raise RuntimeError("Database not connected")

        async with self.pool.acquire() as conn:
            rows = await conn.fetch("""
                SELECT timestamp, break_prob_1y, break_prob_5y, confidence
                FROM signals
                WHERE curve = $1 AND timestamp BETWEEN $2 AND $3
                ORDER BY timestamp ASC
            """, curve, start_ts, end_ts)
            return [dict(row) for row in rows]