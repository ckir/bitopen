"""Kafka consumer for signal engine."""

import json
import logging
from typing import Any
from uuid import UUID

from aiokafka import AIOKafkaConsumer
from pydantic import ValidationError

from signal_engine.config import settings
from signal_engine.models import CryptanalyticEvent

logger = logging.getLogger(__name__)


class EventConsumer:
    """Consumes CryptanalyticEvent from Kafka."""

    def __init__(self):
        self.consumer: AIOKafkaConsumer | None = None

    async def start(self):
        """Start the consumer."""
        self.consumer = AIOKafkaConsumer(
            settings.kafka_input_topic,
            bootstrap_servers=settings.kafka_bootstrap_servers,
            group_id=settings.kafka_consumer_group,
            enable_auto_commit=settings.kafka_enable_auto_commit,
            auto_offset_reset="earliest",
            value_deserializer=lambda m: json.loads(m.decode("utf-8")),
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
        """Consume a batch of events."""
        if not self.consumer:
            raise RuntimeError("Consumer not started")

        events = []
        try:
            async for msg in self.consumer:
                try:
                    event = CryptanalyticEvent(**msg.value)
                    events.append(event)
                except ValidationError as e:
                    logger.warning(f"Failed to parse event: {e}")
                    continue

                if len(events) >= settings.batch_size:
                    break

        except Exception as e:
            logger.error(f"Error consuming events: {e}")
            raise

        return events

    async def commit(self):
        """Commit offsets."""
        if self.consumer:
            await self.consumer.commit()