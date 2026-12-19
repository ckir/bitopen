"""Kafka producer for signal engine."""

import logging

from aiokafka import AIOKafkaProducer
from crypto_risk.v1 import common_pb2, events_pb2
from google.protobuf.timestamp_pb2 import Timestamp

from signal_engine.config import settings
from signal_engine.models import Curve, Signal

logger = logging.getLogger(__name__)

_CURVE_TO_PROTO: dict[Curve, int] = {
    Curve.SECP256K1: common_pb2.CURVE_SECP256K1,
    Curve.P256: common_pb2.CURVE_P256,
    Curve.P384: common_pb2.CURVE_P384,
    Curve.P521: common_pb2.CURVE_P521,
    Curve.ED25519: common_pb2.CURVE_ED25519,
    Curve.ED448: common_pb2.CURVE_ED448,
}

_PROTO_HEADERS = [("content-type", b"application/x-protobuf")]


def _signal_to_proto(signal: Signal) -> bytes:
    """Serialize Pydantic Signal to protobuf bytes."""
    ts = Timestamp()
    ts.seconds = signal.timestamp // 1000
    ts.nanos = (signal.timestamp % 1000) * 1_000_000

    pb = events_pb2.Signal(
        signal_id=str(signal.signal_id),
        timestamp=ts,
        curve=_CURVE_TO_PROTO.get(signal.curve, common_pb2.CURVE_UNSPECIFIED),
        break_prob_1y=signal.break_prob_1y,
        break_prob_5y=signal.break_prob_5y,
        expected_constant=signal.expected_constant or 0.0,
        confidence=signal.confidence,
        evidence_ids=[str(eid) for eid in signal.evidence_ids],
        model_version=signal.model_version,
    )
    return pb.SerializeToString()


class SignalProducer:
    """Produces Signal protobuf messages to Kafka."""

    def __init__(self):
        self.producer: AIOKafkaProducer | None = None

    async def start(self):
        """Start the producer."""
        self.producer = AIOKafkaProducer(
            bootstrap_servers=settings.kafka_bootstrap_servers,
            key_serializer=lambda k: str(k).encode("utf-8") if k else None,
            acks="all",
            enable_idempotence=True,
        )
        await self.producer.start()
        logger.info(f"Started producer for topic: {settings.kafka_output_topic}")

    async def stop(self):
        """Stop the producer."""
        if self.producer:
            await self.producer.stop()
            logger.info("Stopped producer")

    async def send(self, signal: Signal) -> None:
        """Send a signal to Kafka as protobuf."""
        if not self.producer:
            raise RuntimeError("Producer not started")

        key = signal.curve.value
        value = _signal_to_proto(signal)

        await self.producer.send_and_wait(
            settings.kafka_output_topic,
            key=key,
            value=value,
            headers=_PROTO_HEADERS,
        )
        logger.debug(f"Sent signal {signal.signal_id} for curve {signal.curve}")

    async def send_batch(self, signals: list[Signal]) -> None:
        """Send multiple signals."""
        for signal in signals:
            await self.send(signal)

    async def send_dlq(self, raw_value: bytes, error: str) -> None:
        """Route unparseable message to dead-letter queue topic."""
        if not self.producer:
            raise RuntimeError("Producer not started")

        await self.producer.send_and_wait(
            settings.kafka_dlq_topic,
            value=raw_value,
            headers=[("x-dlq-error", error.encode("utf-8"))],
        )
