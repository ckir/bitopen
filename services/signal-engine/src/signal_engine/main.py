"""Signal Engine main entry point."""

import asyncio
import logging
import signal as sig

import structlog
from prometheus_client import start_http_server

from signal_engine.config import settings
from signal_engine.consumer import EventConsumer
from signal_engine.kafka_producer import SignalProducer
from signal_engine.database import SignalDatabase
from signal_engine.scoring import HeuristicScorer, BayesianUpdater

# Configure structured logging
structlog.configure(
    processors=[
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.add_log_level,
        structlog.processors.JSONRenderer() if settings.log_json else structlog.dev.ConsoleRenderer(),
    ],
    wrapper_class=structlog.make_filtering_bound_logger(settings.log_level),
)

logger = structlog.get_logger()


class SignalEngine:
    """Main signal engine service."""

    def __init__(self):
        self.consumer = EventConsumer()
        self.producer = SignalProducer()
        self.database = SignalDatabase()
        self.scorer = HeuristicScorer()
        self.bayesian = BayesianUpdater(
            prior=None  # Will use default in HeuristicScorer
        )
        self._running = False

    async def start(self):
        """Start all components."""
        logger.info("Starting Signal Engine")

        # Start metrics server
        start_http_server(settings.prometheus_port)
        logger.info(f"Prometheus metrics on port {settings.prometheus_port}")

        # Connect to database
        await self.database.connect()

        # Start Kafka producer
        await self.producer.start()

        # Start Kafka consumer
        await self.consumer.start()

        self._running = True
        logger.info("Signal Engine started")

    async def stop(self):
        """Stop all components."""
        logger.info("Stopping Signal Engine")
        self._running = False

        await self.consumer.stop()
        await self.producer.stop()
        await self.database.close()
        logger.info("Signal Engine stopped")

    async def process_loop(self):
        """Main processing loop."""
        while self._running:
            try:
                events = await self.consumer.consume()

                for event in events:
                    await self._process_event(event)

                await self.consumer.commit()

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in processing loop: {e}", exc_info=True)
                await asyncio.sleep(1)  # Brief pause before retry

    async def _process_event(self, event) -> None:
        """Process a single cryptanalytic event."""
        try:
            logger.info(
                "Processing event",
                event_id=str(event.event_id),
                source=event.source.value,
                title=event.title[:100],
            )

            # Generate heuristic signal
            signal = self.scorer.generate_signal(event)

            # Update Bayesian posterior
            self.bayesian.update(event)

            # Send to Kafka
            await self.producer.send(signal)

            # Persist to database
            await self.database.upsert_signal(signal)

            logger.info(
                "Signal generated",
                signal_id=str(signal.signal_id),
                curve=signal.curve.value,
                break_prob_1y=signal.break_prob_1y,
                break_prob_5y=signal.break_prob_5y,
                confidence=signal.confidence,
            )

        except Exception as e:
            logger.error(
                f"Failed to process event {event.event_id}: {e}",
                exc_info=True,
            )


async def main():
    """Main entry point."""
    engine = SignalEngine()

    # Setup signal handlers
    loop = asyncio.get_running_loop()
    for s in (sig.SIGTERM, sig.SIGINT):
        loop.add_signal_handler(s, lambda: asyncio.create_task(engine.stop()))

    await engine.start()
    await engine.process_loop()
    await engine.stop()


if __name__ == "__main__":
    asyncio.run(main())