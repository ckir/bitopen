"""Kafka producer for signal engine."""

import json
import logging
from typing import Any
from uuid import UUID

from aiokafka import AIOKafkaProducer

from signal_engine.config import settings
from signal_engine.models import Signal

logger = logging.getLogger(__name__)


class SignalProducer:
    """Produces Signal messages to Kafka."""

    def __init__(self):
        self.producer: AIOKafkaProducer | None = None

    async def start(self):
        """Start the producer."""
        self.producer = AIOKafkaProducer(
            bootstrap_servers=settings.kafka_bootstrap_servers,
            value_serializer=lambda v: json.dumps(v, default=str).encode("utf-8"),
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
        """Send a signal to Kafka."""
        if not self.producer:
            raise RuntimeError("Producer not started")

        # Use curve as key for partitioning
        key = signal.curve.value

        # Prepare message value
        value = signal.model_dump(mode="json")

        await self.producer.send_and_wait(
            settings.kafka_output_topic,
            key=key,
            value=value,
        )
        logger.debug(f"Sent signal {signal.signal_id} for curve {signal.curve}")

    async def send_batch(self, signals: list[Signal]) -> None:
        """Send multiple signals."""
        for signal in signals:
            await self.send(signal)