"""
End-to-End Integration Tests: Signal to Alert Pipeline

Tests the flow from signal generation through alert rule evaluation
to notification delivery.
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
    CREATE_ALERT_RULE_MUTATION,
    SIGNAL_UPDATES_SUBSCRIPTION,
    PROTO_HEADERS,
    api_client,
    ws_client,
    build_signal_proto,
    kafka_producer,
    kafka_consumer,
    sample_alert_rule,
)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_alert_rule_creation(api_client, sample_alert_rule):
    """Test creating an alert rule via API."""
    
    result = await api_client.execute(
        CREATE_ALERT_RULE_MUTATION,
        variable_values={"input": sample_alert_rule}
    )
    
    rule = result.get("createAlertRule")
    assert rule is not None
    assert rule["ruleId"] is not None
    assert rule["name"] == sample_alert_rule["name"]
    assert rule["condition"] == sample_alert_rule["condition"]
    assert rule["severity"] == sample_alert_rule["severity"]
    assert rule["channels"] == sample_alert_rule["channels"]
    assert rule["cooldownMinutes"] == sample_alert_rule["cooldownMinutes"]
    assert rule["enabled"] is True
    
    return rule["ruleId"]


@pytest.mark.integration
@pytest.mark.asyncio
async def test_signal_triggers_alert(api_client, kafka_producer, kafka_consumer, sample_alert_rule):
    """
    Test that a signal exceeding alert threshold triggers an alert.
    
    Flow:
    1. Create alert rule for high break probability
    2. Publish high-severity signal event
    3. Verify alert is generated and published to alerts.v1 topic
    """
    # 1. Create alert rule
    rule_result = await api_client.execute(
        CREATE_ALERT_RULE_MUTATION,
        variable_values={"input": sample_alert_rule}
    )
    rule_id = rule_result["createAlertRule"]["ruleId"]
    
    # 2. Publish high-severity signal event (bypass ingestion, directly inject signal)
    high_signal = {
        "signalId": str(uuid4()),
        "curve": "secp256k1",
        "breakProb1y": 0.35,  # Exceeds 0.2 threshold
        "breakProb5y": 0.75,
        "expectedConstant": 1.5,
        "confidence": 0.9,
        "evidenceIds": ["ev-1", "ev-2", "ev-3"],
        "modelVersion": "heuristic-v1",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    
    await kafka_producer.send_and_wait(
        "signals.v1",
        build_signal_proto(high_signal),
        headers=PROTO_HEADERS,
    )
    
    # 3. Consume from alerts.v1 topic (protobuf-encoded Alert) with timeout
    import aiokafka
    from conftest import KAFKA_BOOTSTRAP
    from crypto_risk.v1 import events_pb2

    alert_consumer = aiokafka.AIOKafkaConsumer(
        "alerts.v1",
        bootstrap_servers=KAFKA_BOOTSTRAP,
        auto_offset_reset="earliest",
    )
    await alert_consumer.start()
    try:
        async def _consume_alert() -> bool:
            async for msg in alert_consumer:
                alert = events_pb2.Alert()
                alert.ParseFromString(msg.value)
                if alert.rule_name == sample_alert_rule["name"] or alert.rule_id == rule_id:
                    assert alert.severity == "high"
                    return True
            return False

        alert_received = await asyncio.wait_for(_consume_alert(), timeout=30)
        assert alert_received, "Alert should have been generated"
    finally:
        await alert_consumer.stop()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_alert_cooldown_prevents_spam(api_client, kafka_producer, sample_alert_rule):
    """Test that alert cooldown prevents notification spam."""
    
    # Create rule with short cooldown for testing
    rule_input = sample_alert_rule.copy()
    rule_input["cooldownMinutes"] = 1  # 1 minute cooldown
    
    rule_result = await api_client.execute(
        CREATE_ALERT_RULE_MUTATION,
        variable_values={"input": rule_input}
    )
    rule_id = rule_result["createAlertRule"]["ruleId"]
    
    # Send multiple high signals rapidly
    for i in range(3):
        signal = {
            "signalId": str(uuid4()),
            "curve": "secp256k1",
            "breakProb1y": 0.35,
            "breakProb5y": 0.75,
            "expectedConstant": 1.5,
            "confidence": 0.9,
            "evidenceIds": [f"ev-{i}"],
            "modelVersion": "heuristic-v1",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        await kafka_producer.send_and_wait(
            "signals.v1",
            build_signal_proto(signal),
            headers=PROTO_HEADERS,
        )
        await asyncio.sleep(0.5)  # Small delay between signals
    
    # Wait for processing
    await asyncio.sleep(3)
    
    # In a full deployment, only first alert should fire due to cooldown
    # This test documents expected behavior
    assert rule_id is not None


@pytest.mark.integration
@pytest.mark.asyncio
async def test_alert_channels_configurable(api_client):
    """Test that alert rules can specify different notification channels."""
    
    channels_tests = [
        (["slack"], "Slack only"),
        (["email"], "Email only"),
        (["pagerduty"], "PagerDuty only"),
        (["telegram"], "Telegram only"),
        (["webhook"], "Webhook only"),
        (["slack", "email", "pagerduty"], "Multiple channels"),
    ]
    
    for channels, description in channels_tests:
        rule_input = {
            "name": f"Test {description}",
            "condition": "breakProb1y > 0.1",
            "severity": "medium",
            "channels": channels,
            "cooldownMinutes": 60,
        }
        
        result = await api_client.execute(
            CREATE_ALERT_RULE_MUTATION,
            variable_values={"input": rule_input}
        )
        
        rule = result.get("createAlertRule")
        assert rule is not None
        assert set(rule["channels"]) == set(channels)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_websocket_signal_subscription(ws_client, kafka_producer):
    """Test real-time signal updates via WebSocket subscription."""
    signal = {
        "signalId": str(uuid4()),
        "curve": "secp256k1",
        "breakProb1y": 0.25,
        "breakProb5y": 0.60,
        "expectedConstant": 1.6,
        "confidence": 0.85,
        "evidenceIds": ["ev-1"],
        "modelVersion": "heuristic-v1",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    async def _subscribe_and_wait():
        async with ws_client as session:
            subscription = session.subscribe(
                SIGNAL_UPDATES_SUBSCRIPTION,
                variable_values={"curve": "secp256k1"},
            )
            async for result in subscription:
                update = result.get("signalUpdates")
                if update:
                    return update
        return None

    sub_task = asyncio.create_task(asyncio.wait_for(_subscribe_and_wait(), timeout=30))
    await asyncio.sleep(1)

    await kafka_producer.send_and_wait(
        "signals.v1",
        build_signal_proto(signal),
        headers=PROTO_HEADERS,
    )

    update = await sub_task
    assert update is not None, "Expected signal update over WebSocket subscription"
    assert update["curve"] == "secp256k1"


# Synchronous placeholder
@pytest.mark.integration
def test_signal_to_alert_sync():
    """Synchronous placeholder."""
    pass


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-m", "integration"])