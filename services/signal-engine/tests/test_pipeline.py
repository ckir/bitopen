"""Tests for signal engine Kafka/DB pipeline, latency, and idempotency."""

import asyncio
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from crypto_risk.v1 import common_pb2, events_pb2
from google.protobuf.timestamp_pb2 import Timestamp

from signal_engine.config import settings
from signal_engine.consumer import EventConsumer
from signal_engine.kafka_producer import SignalProducer
from signal_engine.main import SignalEngine
from signal_engine.models import CryptanalyticEvent, Curve, Signal


def _make_proto_event_bytes(event_id: str | None = None) -> bytes:
    ts = Timestamp()
    ts.seconds = 1767225600
    pb = events_pb2.CryptanalyticEvent(
        event_id=event_id or str(uuid4()),
        source=common_pb2.SOURCE_EPRINT,
        title="Proto Test",
        summary="Summary",
        url="https://eprint.iacr.org/2026/001",
        published_at=ts,
        target_curve=common_pb2.CURVE_SECP256K1,
        claim_type=common_pb2.CLAIM_TYPE_BOUND_IMPROVEMENT,
        claimed_constant=2.0,
        previous_constant=3.46,
    )
    return pb.SerializeToString()


class TestPipeline:
    """Test proto Kafka, DLQ, latency, and DB-failure offset safety."""

    @pytest.mark.asyncio
    async def test_consumer_getmany_proto_and_dlq(self):
        dlq_producer = MagicMock()
        dlq_producer.send_dlq = AsyncMock()

        consumer = EventConsumer(dlq_producer=dlq_producer)
        mock_aiokafka = MagicMock()
        valid_bytes = _make_proto_event_bytes()
        bad_bytes = b"\xff\xfe\xfd-not-proto"
        mock_aiokafka.getmany = AsyncMock(
            return_value={
                "tp0": [
                    SimpleNamespace(value=valid_bytes),
                    SimpleNamespace(value=bad_bytes),
                ]
            }
        )
        consumer.consumer = mock_aiokafka

        events = await consumer.consume()
        assert len(events) == 1
        assert events[0].curves == [Curve.SECP256K1]
        dlq_producer.send_dlq.assert_awaited_once()
        assert dlq_producer.send_dlq.call_args[0][0] == bad_bytes

    @pytest.mark.asyncio
    async def test_producer_sends_proto_with_content_type_header(self):
        producer = SignalProducer()
        mock_aiokafka = MagicMock()
        mock_aiokafka.send_and_wait = AsyncMock()
        producer.producer = mock_aiokafka

        sig = Signal(
            curve=Curve.SECP256K1,
            break_prob_1y=0.05,
            break_prob_5y=0.15,
            expected_constant=2.0,
            confidence=0.8,
            evidence_ids=[uuid4()],
            model_version="heuristic-v1",
        )
        await producer.send(sig)

        mock_aiokafka.send_and_wait.assert_awaited_once()
        kwargs = mock_aiokafka.send_and_wait.call_args.kwargs
        assert kwargs["headers"] == [("content-type", b"application/x-protobuf")]
        parsed = events_pb2.Signal()
        parsed.ParseFromString(kwargs["value"])
        assert parsed.signal_id == str(sig.signal_id)

    @pytest.mark.asyncio
    async def test_single_event_latency_under_2s(self):
        engine = SignalEngine()
        engine.database.upsert_signals_and_posteriors = AsyncMock()
        engine.producer.send_batch = AsyncMock()

        event = CryptanalyticEvent(
            event_id=uuid4(),
            source="eprint",
            title="Latency Test",
            abstract_text="...",
            authors=[],
            url="https://eprint.iacr.org/2026/001",
            published_at=1767225600000,
            curves=["secp256k1"],
            claim_type="bound_improvement",
            claimed_constant=2.0,
            previous_constant=3.46,
        )

        start = time.monotonic()
        await engine._process_batch([event])
        elapsed = time.monotonic() - start

        assert elapsed < 2.0
        engine.database.upsert_signals_and_posteriors.assert_awaited_once()
        engine.producer.send_batch.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_db_failure_does_not_commit_offset(self):
        engine = SignalEngine()
        engine.database.upsert_signals_and_posteriors = AsyncMock(
            side_effect=RuntimeError("DB down")
        )
        engine.producer.send_batch = AsyncMock()
        engine.consumer.commit = AsyncMock()

        event = CryptanalyticEvent(
            event_id=uuid4(),
            source="eprint",
            title="DB Failure Test",
            abstract_text="...",
            authors=[],
            url="https://eprint.iacr.org/2026/001",
            published_at=1767225600000,
            curves=["secp256k1"],
            claim_type="bound_improvement",
            claimed_constant=2.0,
            previous_constant=3.46,
        )

        calls = 0

        async def _consume_once():
            nonlocal calls
            calls += 1
            if calls == 1:
                return [event]
            engine._running = False
            return []

        engine.consumer.consume = _consume_once
        engine._running = True

        await engine.process_loop()

        engine.producer.send_batch.assert_not_called()
        engine.consumer.commit.assert_not_called()
