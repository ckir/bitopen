"""Signal Engine main entry point."""

from datetime import datetime, timezone
import asyncio
import logging
import signal as sig

import structlog
from prometheus_client import start_http_server

from signal_engine.config import settings
from signal_engine.consumer import EventConsumer
from signal_engine.kafka_producer import SignalProducer
from signal_engine.database import SignalDatabase
from signal_engine.grpc_server import create_grpc_server
from signal_engine.models import BetaPrior, Curve, Signal
from signal_engine.scoring import HeuristicScorer, BayesianUpdater

# Configure structured logging
structlog.configure(
    processors=[
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.add_log_level,
        structlog.processors.JSONRenderer() if settings.log_json else structlog.dev.ConsoleRenderer(),
    ],
    wrapper_class=structlog.make_filtering_bound_logger(
        getattr(logging, settings.log_level.upper(), logging.INFO)
    ),
)

logger = structlog.get_logger()


class SignalEngine:
    """Main signal engine service."""

    def __init__(self):
        self.producer = SignalProducer()
        self.consumer = EventConsumer(dlq_producer=self.producer)
        self.database = SignalDatabase()
        self.scorer = HeuristicScorer(model_version=settings.model_version)
        self.bayesian = BayesianUpdater(
            prior=BetaPrior(
                alpha=settings.base_prior_alpha,
                beta=settings.base_prior_beta,
            ),
            k=settings.bayesian_k,
            half_life_days=settings.bayesian_half_life_days,
        )
        self._running = False
        self._grpc_server = None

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

        # Start gRPC server
        self._grpc_server = await create_grpc_server(self.database, "[::]:50051")
        await self._grpc_server.start()
        logger.info("gRPC server listening on :50051")

        self._running = True
        logger.info("Signal Engine started")

    async def stop(self):
        """Stop all components."""
        logger.info("Stopping Signal Engine")
        self._running = False

        if self._grpc_server is not None:
            await self._grpc_server.stop(5)
            self._grpc_server = None

        await self.consumer.stop()
        await self.producer.stop()
        await self.database.close()
        logger.info("Signal Engine stopped")

    async def process_loop(self):
        """Main processing loop."""
        while self._running:
            try:
                events = await self.consumer.consume()
                if not events:
                    continue

                await self._process_batch(events)
                await self.consumer.commit()

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in processing loop: {e}", exc_info=True)
                await asyncio.sleep(1)  # Brief pause before retry

    async def _process_batch(self, events) -> None:
        """Process a batch of events: score, update posteriors, persist, then produce."""
        all_signals: list[Signal] = []
        posteriors: dict[Curve, tuple[float, float, datetime]] = {}

        for event in events:
            signals = self.scorer.generate_signals(event)
            all_signals.extend(signals)

            evidence_strength = self.bayesian.compute_evidence_strength(event)
            ts_val = float(event.published_at)
            while ts_val > 1e11:
                ts_val /= 1000.0
            event_at = datetime.fromtimestamp(ts_val, tz=timezone.utc)
            for s in signals:
                prob = self.bayesian.update(s.curve, evidence_strength, event_at)
                posteriors[s.curve] = (
                    self.bayesian.get_log_odds(s.curve),
                    prob,
                    event_at,
                )

        if all_signals:
            await self.database.upsert_signals_and_posteriors(all_signals, posteriors)
            await self.producer.send_batch(all_signals)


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