"""Kafka consumer for signal engine."""

import logging
from typing import Any
from uuid import UUID

from aiokafka import AIOKafkaConsumer
from crypto_risk.v1 import common_pb2, events_pb2
from google.protobuf.message import DecodeError
from pydantic import ValidationError

from signal_engine.config import settings
from signal_engine.models import ClaimType, CryptanalyticEvent, Curve, SourceCredibility

logger = logging.getLogger(__name__)

_SOURCE_MAP: dict[int, SourceCredibility] = {
    common_pb2.SOURCE_ARXIV: SourceCredibility.ARXIV,
    common_pb2.SOURCE_EPRINT: SourceCredibility.EPRINT,
    common_pb2.SOURCE_NIST: SourceCredibility.NIST,
    common_pb2.SOURCE_GITHUB: SourceCredibility.GITHUB,
    common_pb2.SOURCE_TWITTER: SourceCredibility.TWITTER,
}

_CURVE_MAP: dict[int, Curve] = {
    common_pb2.CURVE_SECP256K1: Curve.SECP256K1,
    common_pb2.CURVE_P256: Curve.P256,
    common_pb2.CURVE_P384: Curve.P384,
    common_pb2.CURVE_P521: Curve.P521,
    common_pb2.CURVE_ED25519: Curve.ED25519,
    common_pb2.CURVE_ED448: Curve.ED448,
}

_CLAIM_TYPE_MAP: dict[int, ClaimType] = {
    common_pb2.CLAIM_TYPE_BOUND_IMPROVEMENT: ClaimType.BOUND_IMPROVEMENT,
    common_pb2.CLAIM_TYPE_PRACTICAL_ATTACK: ClaimType.PRACTICAL_ATTACK,
    common_pb2.CLAIM_TYPE_THEORETICAL_BREAK: ClaimType.THEORETICAL_BREAK,
    common_pb2.CLAIM_TYPE_SIDE_CHANNEL: ClaimType.SIDE_CHANNEL,
    common_pb2.CLAIM_TYPE_IMPLEMENTATION_FLAW: ClaimType.IMPLEMENTATION_FLAW,
    common_pb2.CLAIM_TYPE_QUANTUM_ALGORITHM: ClaimType.QUANTUM_ALGORITHM,
    common_pb2.CLAIM_TYPE_OTHER: ClaimType.OTHER,
}


def _proto_to_event(raw: bytes) -> CryptanalyticEvent:
    """Deserialize protobuf CryptanalyticEvent bytes into Pydantic model."""
    pb = events_pb2.CryptanalyticEvent()
    pb.ParseFromString(raw)
    if not pb.event_id:
        raise ValueError("Missing event_id in CryptanalyticEvent")

    curve = _CURVE_MAP.get(pb.target_curve, Curve.SECP256K1)
    source = _SOURCE_MAP.get(pb.source, SourceCredibility.EPRINT)
    claim_type = _CLAIM_TYPE_MAP.get(pb.claim_type, ClaimType.OTHER)
    published_ms = (
        pb.published_at.seconds * 1000 + pb.published_at.nanos // 1_000_000
        if pb.HasField("published_at")
        else 0
    )

    return CryptanalyticEvent(
        event_id=UUID(pb.event_id),
        source=source,
        title=pb.title,
        abstract_text=pb.summary,
        authors=[],
        url=pb.url,
        published_at=published_ms,
        curves=[curve],
        claim_type=claim_type,
        claimed_constant=pb.claimed_constant if pb.claimed_constant > 0 else None,
        previous_constant=pb.previous_constant if pb.previous_constant > 0 else None,
        metadata={},
    )


class EventConsumer:
    """Consumes CryptanalyticEvent protobuf messages from Kafka."""

    def __init__(self, dlq_producer: Any = None):
        self.consumer: AIOKafkaConsumer | None = None
        self.dlq_producer = dlq_producer

    async def start(self):
        """Start the consumer."""
        self.consumer = AIOKafkaConsumer(
            settings.kafka_input_topic,
            bootstrap_servers=settings.kafka_bootstrap_servers,
            group_id=settings.kafka_consumer_group,
            enable_auto_commit=settings.kafka_enable_auto_commit,
            auto_offset_reset="earliest",
            max_poll_records=settings.batch_size,
        )
        await self.consumer.start()
        logger.info(f"Started consumer for topic: {settings.kafka_input_topic}")

    async def stop(self):
        """Stop the consumer."""
        if self.consumer:
            await self.consumer.stop()
            logger.info("Stopped consumer")

    async def consume(self) -> list[CryptanalyticEvent]:
        """Consume a batch of events using getmany."""
        if not self.consumer:
            raise RuntimeError("Consumer not started")

        events: list[CryptanalyticEvent] = []
        records = await self.consumer.getmany(
            timeout_ms=settings.poll_timeout_ms,
            max_records=settings.batch_size,
        )
        for _tp, messages in records.items():
            for msg in messages:
                try:
                    event = _proto_to_event(msg.value)
                    events.append(event)
                except (DecodeError, ValidationError, ValueError) as e:
                    logger.warning(f"Failed to parse event, routing to DLQ: {e}")
                    if self.dlq_producer is not None:
                        await self.dlq_producer.send_dlq(msg.value, str(e))

        return events

    async def commit(self):
        """Commit offsets."""
        if self.consumer:
            await self.consumer.commit()
