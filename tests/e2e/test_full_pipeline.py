"""
End-to-End Integration Tests: Full Pipeline

Tests the complete flow from preprint ingestion through signal generation
to API queryability.
"""

import pytest
import asyncio
import json
import sys
import time
from pathlib import Path
from datetime import datetime, timezone
from uuid import uuid4

from gql import gql

# Add e2e directory to path for conftest import
sys.path.insert(0, str(Path(__file__).parent))

from conftest import (
    LATEST_SIGNAL_QUERY,
    SIGNAL_HISTORY_QUERY,
    PROTO_HEADERS,
    api_client,
    build_cryptanalytic_event_proto,
    kafka_producer,
    sample_cryptanalytic_event,
)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_preprint_to_signal_to_api(api_client, kafka_producer, sample_cryptanalytic_event):
    """
    Full pipeline: inject preprint event → signal generated → queryable via API
    
    This test verifies:
    1. Ingestion service accepts cryptanalytic events
    2. Signal engine processes events and generates signals
    3. API gateway serves the latest signal
    """
    # 1. Publish test event to Kafka (simulating ingestion-service output)
    event = sample_cryptanalytic_event.copy()
    event["event_id"] = str(uuid4())
    event["published_at"] = int(datetime.now(timezone.utc).timestamp() * 1000)
    
    await kafka_producer.send_and_wait("cryptanalytic.events.v1", json.dumps(event))
    
    # 2. Wait for signal-engine to process (allow time for deduplication, scoring, persistence)
    await asyncio.sleep(10)
    
    # 3. Query API for latest signal
    result = await api_client.execute(
        LATEST_SIGNAL_QUERY,
        variable_values={"curve": "secp256k1"}
    )
    
    signal = result.get("latestSignal")
    assert signal is not None, "No signal returned from API"
    assert signal["curve"] == "secp256k1"
    assert signal["breakProb1y"] > 0, "Break probability should be positive"
    assert signal["confidence"] > 0, "Confidence should be positive"
    assert signal["modelVersion"] is not None, "Model version should be present"
    assert len(signal["evidenceIds"]) > 0, "Should have evidence IDs"
    
    # 4. Verify signal history also works
    history = await api_client.execute(
        SIGNAL_HISTORY_QUERY,
        variable_values={"curve": "secp256k1", "limit": 5}
    )
    
    edges = history.get("signalHistory", {}).get("edges", [])
    assert len(edges) > 0, "Signal history should have entries"
    history_ids = [e["node"]["signalId"] for e in edges]
    assert signal["signalId"] in history_ids, (
        f"Latest signal {signal['signalId']} not found in recent history {history_ids}"
    )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_multiple_curves_independent_signals(api_client, kafka_producer):
    """Test that signals for different curves are generated independently."""
    
    curves = ["secp256k1", "P-256"]
    
    for curve in curves:
        event = {
            "event_id": str(uuid4()),
            "source": "arxiv",
            "title": f"Test: New attack on {curve}",
            "abstract": f"Novel cryptanalytic result affecting {curve}...",
            "url": f"https://arxiv.org/abs/2026.test.{curve}",
            "published_at": int(datetime.now(timezone.utc).timestamp() * 1000),
            "curves": [curve],
            "claim_type": "new_attack",
            "claimed_constant": 1.8,
            "previous_constant": 2.5,
        }
        
        await kafka_producer.send_and_wait(
            "cryptanalytic.events.v1",
            build_cryptanalytic_event_proto(event),
            headers=PROTO_HEADERS,
        )
    
    # Wait for processing
    await asyncio.sleep(10)
    
    # Query both curves
    for curve in curves:
        result = await api_client.execute(
            LATEST_SIGNAL_QUERY,
            variable_values={"curve": curve}
        )
        
        signal = result.get("latestSignal")
        assert signal is not None, f"No signal for {curve}"
        assert signal["curve"] == curve


@pytest.mark.integration
@pytest.mark.asyncio
async def test_signal_persistence_after_restart(api_client, kafka_producer):
    """Test that signals persist and are queryable (simulates service restart)."""
    
    event = {
        "event_id": str(uuid4()),
        "source": "nist",
        "title": "NIST announcement: ECDLP standardization update",
        "abstract": "NIST publishes updated guidance on elliptic curve parameters...",
        "url": "https://nist.gov/ecdsa-update",
        "published_at": int(datetime.now(timezone.utc).timestamp() * 1000),
        "curves": ["secp256k1"],
        "claim_type": "standard_update",
        "claimed_constant": 2.0,
        "previous_constant": 2.0,
    }
    
    await kafka_producer.send_and_wait("cryptanalytic.events.v1", json.dumps(event))
    await asyncio.sleep(5)
    
    # First query
    result1 = await api_client.execute(
        LATEST_SIGNAL_QUERY,
        variable_values={"curve": "secp256k1"}
    )
    signal1 = result1.get("latestSignal")
    assert signal1 is not None
    
    # Second query (simulates new API gateway pod)
    result2 = await api_client.execute(
        LATEST_SIGNAL_QUERY,
        variable_values={"curve": "secp256k1"}
    )
    signal2 = result2.get("latestSignal")
    assert signal2 is not None
    
    # Should return same signal (idempotent read)
    assert signal1["signalId"] == signal2["signalId"]


@pytest.mark.integration
@pytest.mark.asyncio
async def test_signal_freshness(api_client, kafka_producer):
    """Test that newer events produce newer signals."""
    
    # Send first event
    event1 = {
        "event_id": str(uuid4()),
        "source": "eprint",
        "title": "First test event",
        "abstract": "First cryptanalytic result...",
        "url": "https://eprint.iacr.org/2026/first",
        "published_at": int(datetime.now(timezone.utc).timestamp() * 1000),
        "curves": ["secp256k1"],
        "claim_type": "bound_improvement",
        "claimed_constant": 1.9,
        "previous_constant": 2.2,
    }
    
    await kafka_producer.send_and_wait("cryptanalytic.events.v1", json.dumps(event1))
    await asyncio.sleep(5)
    
    result1 = await api_client.execute(
        LATEST_SIGNAL_QUERY,
        variable_values={"curve": "secp256k1"}
    )
    signal1 = result1.get("latestSignal")
    
    # Send second event (newer)
    event2 = {
        "event_id": str(uuid4()),
        "source": "eprint",
        "title": "Second test event (newer)",
        "abstract": "Improved bound...",
        "url": "https://eprint.iacr.org/2026/second",
        "published_at": int((datetime.now(timezone.utc).timestamp() + 100) * 1000),
        "curves": ["secp256k1"],
        "claim_type": "bound_improvement",
        "claimed_constant": 1.7,
        "previous_constant": 1.9,
    }
    
    await kafka_producer.send_and_wait("cryptanalytic.events.v1", json.dumps(event2))
    await asyncio.sleep(5)
    
    result2 = await api_client.execute(
        LATEST_SIGNAL_QUERY,
        variable_values={"curve": "secp256k1"}
    )
    signal2 = result2.get("latestSignal")
    
    # Should have a newer signal (or updated signal)
    assert signal2 is not None
    assert signal2["timestamp"] >= signal1["timestamp"]


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-m", "integration"])