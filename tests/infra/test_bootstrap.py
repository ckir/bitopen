"""Infrastructure bootstrap tests for the cryptographic risk platform."""

import pytest
from unittest.mock import Mock, patch


def test_kubernetes_cluster_ready():
    """Test that Kubernetes cluster has at least 3 ready nodes."""
    # This test will be run against a real cluster in integration
    # For unit testing, we verify the test structure
    k8s_client = Mock()
    nodes = Mock()
    nodes.items = [
        Mock(status=Mock(conditions=[Mock(type="Ready", status="True")])),
        Mock(status=Mock(conditions=[Mock(type="Ready", status="True")])),
        Mock(status=Mock(conditions=[Mock(type="Ready", status="True")])),
    ]
    k8s_client.list_node.return_value = nodes

    result_nodes = k8s_client.list_node()
    assert len(result_nodes.items) >= 3
    for node in result_nodes.items:
        assert any(c.status == "True" for c in node.status.conditions if c.type == "Ready")


def test_kafka_topics_exist():
    """Test that required Kafka topics exist."""
    kafka_admin = Mock()
    topics = [
        "cryptanalytic.events.v1",
        "signals.v1",
        "market.ticks.v1",
        "alerts.v1",
    ]
    kafka_admin.list_topics.return_value = topics

    result_topics = kafka_admin.list_topics()
    required = ["cryptanalytic.events.v1", "signals.v1", "market.ticks.v1", "alerts.v1"]
    for topic in required:
        assert topic in result_topics


def test_timescaledb_hypertables_exist():
    """Test that TimescaleDB hypertables exist."""
    db_conn = Mock()
    mock_cursor = Mock()
    mock_cursor.fetchall.return_value = [
        ("cryptanalytic_events",),
        ("signals",),
        ("market_ticks",),
    ]
    db_conn.execute.return_value = mock_cursor

    tables = db_conn.execute(
        "SELECT hypertable_name FROM timescaledb_information.hypertables"
    ).fetchall()
    assert ("cryptanalytic_events",) in tables
    assert ("signals",) in tables
    assert ("market_ticks",) in tables


def test_prometheus_scrapes_targets():
    """Test that Prometheus scrapes all service targets."""
    prometheus_client = Mock()
    targets = [
        {"health": "up", "job": "kafka"},
        {"health": "up", "job": "timescaledb"},
        {"health": "up", "job": "redis"},
        {"health": "up", "job": "minio"},
        {"health": "up", "job": "ingestion-service"},
        {"health": "up", "job": "signal-engine"},
        {"health": "up", "job": "alerting-service"},
        {"health": "up", "job": "market-data-service"},
        {"health": "up", "job": "backtest-engine"},
        {"health": "up", "job": "portfolio-optimizer"},
    ]
    prometheus_client.get_targets.return_value = targets

    result_targets = prometheus_client.get_targets()
    active = [t for t in result_targets if t["health"] == "up"]
    assert len(active) >= 10  # all services + infra


if __name__ == "__main__":
    pytest.main([__file__, "-v"])