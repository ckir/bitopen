"""TimescaleDB database operations for signal engine."""

from datetime import datetime, timezone
import json
import logging
from typing import Any
from uuid import UUID

import asyncpg

from signal_engine.config import settings
from signal_engine.models import Curve, Signal

logger = logging.getLogger(__name__)


def _to_datetime(ts: int | float | datetime) -> datetime:
    """Convert an epoch timestamp (seconds or milliseconds) or datetime to UTC datetime."""
    if isinstance(ts, datetime):
        return ts
    val = float(ts)
    while val > 1e11:
        val /= 1000.0
    return datetime.fromtimestamp(val, tz=timezone.utc)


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
        logger.info("Connected to TimescaleDB")

    async def close(self):
        """Close connection pool."""
        if self.pool:
            await self.pool.close()
            logger.info("Closed database connection")

    async def upsert_signals_and_posteriors(
        self,
        signals: list[Signal],
        posteriors: dict[Curve, tuple[float, float, datetime]],
    ) -> None:
        """Upsert signals and curve posteriors atomically in one transaction."""
        if not self.pool:
            raise RuntimeError("Database not connected")

        async with self.pool.acquire() as conn:
            async with conn.transaction():
                for signal in signals:
                    await conn.execute(
                        """
                        INSERT INTO signals (
                            signal_id, timestamp, curve, break_prob_1y, break_prob_5y,
                            expected_constant, confidence, evidence_ids, model_version, metadata
                        ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                        ON CONFLICT (signal_id, timestamp) DO NOTHING
                        """,
                        signal.signal_id,
                        _to_datetime(signal.timestamp),
                        signal.curve.value,
                        signal.break_prob_1y,
                        signal.break_prob_5y,
                        signal.expected_constant,
                        signal.confidence,
                        [str(eid) for eid in signal.evidence_ids],
                        signal.model_version,
                        json.dumps(signal.metadata),
                    )

                for curve, (log_odds, _probability, updated_at) in posteriors.items():
                    await conn.execute(
                        """
                        INSERT INTO curve_posteriors (curve, log_odds, updated_at)
                        VALUES ($1, $2, $3)
                        ON CONFLICT (curve) DO UPDATE SET
                            log_odds = EXCLUDED.log_odds,
                            updated_at = EXCLUDED.updated_at
                        """,
                        curve.value,
                        log_odds,
                        _to_datetime(updated_at),
                    )

    async def upsert_signal(self, signal: Signal) -> None:
        """Insert signal (immutable - no updates)."""
        if not self.pool:
            raise RuntimeError("Database not connected")

        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO signals (
                    signal_id, timestamp, curve, break_prob_1y, break_prob_5y,
                    expected_constant, confidence, evidence_ids, model_version, metadata
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                ON CONFLICT (signal_id, timestamp) DO NOTHING
                """,
                signal.signal_id,
                _to_datetime(signal.timestamp),
                signal.curve.value,
                signal.break_prob_1y,
                signal.break_prob_5y,
                signal.expected_constant,
                signal.confidence,
                [str(eid) for eid in signal.evidence_ids],
                signal.model_version,
                json.dumps(signal.metadata),
            )

    async def get_latest_signal(self, curve: str) -> dict[str, Any] | None:
        """Get latest signal for a curve."""
        if not self.pool:
            raise RuntimeError("Database not connected")

        async with self.pool.acquire() as conn:
            row = await conn.fetchrow("""
                SELECT * FROM signals
                WHERE curve = $1
                ORDER BY timestamp DESC, signal_id DESC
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

    async def list_signal_history(
        self,
        curve: str,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        page_size: int = 100,
        cursor_ts: datetime | None = None,
        cursor_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """List signal history for a curve with keyset pagination."""
        if not self.pool:
            raise RuntimeError("Database not connected")

        query = "SELECT * FROM signals WHERE curve = $1"
        params: list[Any] = [curve]
        idx = 2

        if start_time is not None:
            query += f" AND timestamp >= ${idx}"
            params.append(start_time)
            idx += 1

        if end_time is not None:
            query += f" AND timestamp <= ${idx}"
            params.append(end_time)
            idx += 1

        if cursor_ts is not None and cursor_id is not None:
            query += f" AND (timestamp, signal_id) < (${idx}, ${idx + 1})"
            params.extend([cursor_ts, cursor_id])
            idx += 2

        query += f" ORDER BY timestamp DESC, signal_id DESC LIMIT ${idx}"
        params.append(page_size + 1)

        async with self.pool.acquire() as conn:
            rows = await conn.fetch(query, *params)
            return [dict(row) for row in rows]