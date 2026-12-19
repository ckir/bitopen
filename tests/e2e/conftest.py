"""
E2E Test Configuration and Fixtures

Provides fixtures for integration testing with deployed services.
"""

import os
import asyncio
import pytest
import pytest_asyncio
from typing import AsyncGenerator, Generator
from unittest.mock import AsyncMock, Mock

import aiohttp
import aiokafka
from gql import Client, gql
from gql.transport.aiohttp import AIOHTTPTransport
from gql.transport.websockets import WebsocketsTransport


# Test configuration
BASE_URL = os.environ.get("E2E_BASE_URL", "http://localhost:8080")
WS_URL = os.environ.get("E2E_WS_URL", "ws://localhost:8080")
KAFKA_BOOTSTRAP = os.environ.get("E2E_KAFKA_BOOTSTRAP", "localhost:9092")
DATABASE_URL = os.environ.get("E2E_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/crypto_risk")


@pytest.fixture(scope="session")
def event_loop() -> Generator:
    """Create event loop for async tests."""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(scope="session")
def k8s_cluster() -> bool:
    """Check if running in a k8s cluster with deployed services."""
    return os.environ.get("KUBERNETES_SERVICE_HOST") is not None


@pytest.fixture(scope="session")
async def kafka_producer():
    """Create Kafka producer for test events."""
    producer = aiokafka.AIOKafkaProducer(
        bootstrap_servers=KAFKA_BOOTSTRAP,
        value_serializer=lambda v: v.encode() if isinstance(v, str) else v,
    )
    await producer.start()
    yield producer
    await producer.stop()


@pytest.fixture(scope="session")
async def kafka_consumer():
    """Create Kafka consumer for verifying events."""
    consumer = aiokafka.AIOKafkaConsumer(
        "signals.v1",
        "alerts.v1",
        "cryptanalytic.events.v1",
        bootstrap_servers=KAFKA_BOOTSTRAP,
        group_id="e2e-tests",
        auto_offset_reset="latest",
        value_deserializer=lambda m: m.decode(),
    )
    await consumer.start()
    yield consumer
    await consumer.stop()


@pytest.fixture(scope="session")
async def api_client() -> AsyncGenerator:
    """Create GraphQL client for API gateway."""
    transport = AIOHTTPTransport(
        url=f"{BASE_URL}/graphql",
        headers={"Content-Type": "application/json"},
    )
    client = Client(transport=transport, fetch_schema_from_transport=False)
    yield client
    await transport.close()


@pytest.fixture(scope="session")
async def ws_client() -> AsyncGenerator:
    """Create WebSocket client for subscriptions."""
    transport = WebsocketsTransport(
        url=f"{WS_URL}/graphql",
        init_payload={"Authorization": f"Bearer {os.environ.get('E2E_JWT_TOKEN', 'test-token')}"},
    )
    client = Client(transport=transport, fetch_schema_from_transport=False)
    yield client
    await transport.close()


@pytest.fixture(scope="session")
async def http_session() -> AsyncGenerator:
    """Create HTTP session for REST endpoints."""
    async with aiohttp.ClientSession(base_url=BASE_URL) as session:
        yield session


@pytest.fixture
def sample_cryptanalytic_event():
    """Sample cryptanalytic event for testing ingestion."""
    from datetime import datetime, timezone
    import uuid
    
    return {
        "event_id": str(uuid.uuid4()),
        "source": "eprint",
        "title": "Test: New ECDLP bound L[1/2, 1.5]",
        "abstract": "We improve Kiltz's bound on the ECDLP for secp256k1 using a new sieving technique...",
        "url": "https://eprint.iacr.org/2026/test",
        "published_at": int(datetime.now(timezone.utc).timestamp() * 1000),
        "curves": ["secp256k1"],
        "claim_type": "bound_improvement",
        "claimed_constant": 1.5,
        "previous_constant": 2.0,
    }


@pytest.fixture
def sample_alert_rule():
    """Sample alert rule for testing alerting."""
    return {
        "name": "High Break Probability Alert",
        "condition": "breakProb1y > 0.2 AND confidence > 0.7",
        "severity": "high",
        "channels": ["slack", "webhook"],
        "cooldownMinutes": 60,
    }


@pytest.fixture
def sample_backtest_input():
    """Sample backtest input for testing."""
    return {
        "strategyId": "EventDrivenMomentum",
        "startDate": "2026-01-01T00:00:00Z",
        "endDate": "2026-12-31T23:59:59Z",
        "initialCapital": 1000000,
        "parameters": {
            "signalThreshold": 0.15,
            "holdingPeriodDays": 5,
            "maxPositionSize": 0.1,
        },
    }


@pytest.fixture
def sample_portfolio_input():
    """Sample portfolio optimization input."""
    return {
        "expectedReturns": {
            "BTC-USD": 0.15,
            "ETH-USD": 0.12,
            "QRL-USD": 0.08,
            "USDC-USD": 0.02,
        },
        "covariance": [
            [0.04, 0.02, 0.01, 0.0],
            [0.02, 0.05, 0.015, 0.0],
            [0.01, 0.015, 0.06, 0.0],
            [0.0, 0.0, 0.0, 0.0001],
        ],
        "cryptographicBetas": {
            "BTC-USD": 1.2,
            "ETH-USD": 0.8,
            "QRL-USD": 0.3,
            "USDC-USD": 0.0,
        },
        "maxCryptoBeta": 0.3,
        "maxWeight": 0.4,
    }


@pytest.fixture
def sample_derivative_input():
    """Sample derivative pricing input."""
    return {
        "type": "DIGITAL_OPTION",
        "notional": 1000000,
        "expiry": 1.0,
        "breakProb1y": 0.15,
        "riskFreeRate": 0.05,
    }


# GraphQL queries and mutations
LATEST_SIGNAL_QUERY = gql("""
    query LatestSignal($curve: String!) {
        latestSignal(curve: $curve) {
            signalId
            curve
            breakProb1y
            breakProb5y
            expectedConstant
            confidence
            evidenceIds
            modelVersion
            timestamp
        }
    }
""")

SIGNAL_HISTORY_QUERY = gql("""
    query SignalHistory($curve: String!, $limit: Int, $before: DateTime) {
        signalHistory(curve: $curve, limit: $limit, before: $before) {
            edges {
                node {
                    signalId
                    curve
                    breakProb1y
                    breakProb5y
                    confidence
                    timestamp
                }
                cursor
            }
            pageInfo {
                hasPreviousPage
                startCursor
            }
        }
    }
""")

OPTIMIZE_PORTFOLIO_MUTATION = gql("""
    mutation OptimizePortfolio($input: PortfolioInput!) {
        optimizePortfolio(input: $input) {
            weights { asset weight }
            portfolioBeta
            expectedReturn
        }
    }
""")

DERIVATIVE_PRICE_QUERY = gql("""
    query DerivativePrice($input: DerivativeInput!) {
        derivativePrice(input: $input) {
            price
            greeks {
                delta
                theta
                rho
                vega
                dv01
                breakBeta
                duration
                convexity
            }
        }
    }
""")

RUN_BACKTEST_MUTATION = gql("""
    mutation RunBacktest($input: BacktestInput!) {
        runBacktest(input: $input) {
            jobId
        }
    }
""")

BACKTEST_RESULTS_QUERY = gql("""
    query BacktestResults($strategyId: ID!) {
        backtestResults(strategyId: $strategyId) {
            jobId
            strategyId
            sharpeRatio
            sortinoRatio
            maxDrawdown
            totalReturn
            trades
        }
    }
""")

CREATE_ALERT_RULE_MUTATION = gql("""
    mutation CreateAlertRule($input: AlertRuleInput!) {
        createAlertRule(input: $input) {
            ruleId
            name
            condition
            severity
            channels
            cooldownMinutes
            enabled
        }
    }
""")

SIGNAL_UPDATES_SUBSCRIPTION = gql("""
    subscription SignalUpdates($curve: String!) {
        signalUpdates(curve: $curve) {
            signalId
            curve
            breakProb1y
            timestamp
        }
    }
""")


async def wait_for_job(client: Client, job_id: str, timeout: int = 60, poll_interval: int = 2):
    """Poll for backtest job completion."""
    for _ in range(timeout // poll_interval):
        result = await client.execute(BACKTEST_RESULTS_QUERY, variable_values={"strategyId": job_id})
        if result.get("backtestResults") and result["backtestResults"].get("jobId"):
            return result["backtestResults"]
        await asyncio.sleep(poll_interval)
    raise TimeoutError(f"Job {job_id} did not complete within {timeout}s")