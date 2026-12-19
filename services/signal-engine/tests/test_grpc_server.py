"""Tests for SignalQueryService gRPC server and health checking."""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import grpc
import pytest
from grpc_health.v1 import health_pb2, health_pb2_grpc

from crypto_risk.v1 import common_pb2, signal_service_pb2, signal_service_pb2_grpc
from signal_engine.grpc_server import create_grpc_server


def _make_row(ts: datetime, curve: str = "secp256k1", signal_id: str | None = None) -> dict:
    return {
        "signal_id": signal_id or str(uuid4()),
        "timestamp": ts,
        "curve": curve,
        "break_prob_1y": 0.12,
        "break_prob_5y": 0.34,
        "expected_constant": 1.414,
        "confidence": 0.85,
        "evidence_ids": [str(uuid4())],
        "model_version": "heuristic-v1",
    }


@pytest.fixture
async def grpc_channel():
    db = MagicMock()
    db.get_latest_signal = AsyncMock()
    db.list_signal_history = AsyncMock()

    server = await create_grpc_server(db, listen_addr="127.0.0.1:0")
    port = server.add_insecure_port("127.0.0.1:0")
    await server.start()

    async with grpc.aio.insecure_channel(f"127.0.0.1:{port}") as channel:
        yield channel, db

    await server.stop(0)


@pytest.mark.asyncio
async def test_get_latest_signal_found_and_not_found(grpc_channel):
    channel, db = grpc_channel
    stub = signal_service_pb2_grpc.SignalQueryServiceStub(channel)

    now = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    row = _make_row(now, curve="secp256k1")
    db.get_latest_signal.return_value = row

    resp = await stub.GetLatestSignal(
        signal_service_pb2.GetLatestSignalRequest(curve=common_pb2.CURVE_SECP256K1)
    )
    assert resp.signal.signal_id == row["signal_id"]
    assert resp.signal.curve == common_pb2.CURVE_SECP256K1
    assert resp.signal.break_prob_1y == pytest.approx(0.12)
    assert resp.signal.expected_constant == pytest.approx(1.414)

    db.get_latest_signal.return_value = None
    with pytest.raises(grpc.aio.AioRpcError) as exc_info:
        await stub.GetLatestSignal(
            signal_service_pb2.GetLatestSignalRequest(curve=common_pb2.CURVE_P256)
        )
    assert exc_info.value.code() == grpc.StatusCode.NOT_FOUND


@pytest.mark.asyncio
async def test_list_signal_history_invalid_page_size(grpc_channel):
    channel, _ = grpc_channel
    stub = signal_service_pb2_grpc.SignalQueryServiceStub(channel)

    with pytest.raises(grpc.aio.AioRpcError) as exc_info:
        await stub.ListSignalHistory(
            signal_service_pb2.ListSignalHistoryRequest(
                curve=common_pb2.CURVE_SECP256K1,
                page_size=1001,
            )
        )
    assert exc_info.value.code() == grpc.StatusCode.INVALID_ARGUMENT


@pytest.mark.asyncio
async def test_list_signal_history_pagination_round_trip(grpc_channel):
    channel, db = grpc_channel
    stub = signal_service_pb2_grpc.SignalQueryServiceStub(channel)

    t0 = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    rows = [
        _make_row(t0 + timedelta(minutes=3), signal_id="sig-3"),
        _make_row(t0 + timedelta(minutes=2), signal_id="sig-2"),
        _make_row(t0 + timedelta(minutes=1), signal_id="sig-1"),
    ]

    async def fake_list(curve, start_time=None, end_time=None, page_size=100, cursor_ts=None, cursor_id=None):
        filtered = rows
        if cursor_ts is not None and cursor_id is not None:
            filtered = [r for r in rows if (r["timestamp"], r["signal_id"]) < (cursor_ts, cursor_id)]
        return filtered[: page_size + 1]

    db.list_signal_history.side_effect = fake_list

    page1 = await stub.ListSignalHistory(
        signal_service_pb2.ListSignalHistoryRequest(
            curve=common_pb2.CURVE_SECP256K1,
            page_size=2,
        )
    )
    assert [s.signal_id for s in page1.signals] == ["sig-3", "sig-2"]
    assert page1.next_page_token != ""

    page2 = await stub.ListSignalHistory(
        signal_service_pb2.ListSignalHistoryRequest(
            curve=common_pb2.CURVE_SECP256K1,
            page_size=2,
            page_token=page1.next_page_token,
        )
    )
    assert [s.signal_id for s in page2.signals] == ["sig-1"]
    assert page2.next_page_token == ""


@pytest.mark.asyncio
async def test_health_servicer_serving(grpc_channel):
    channel, _ = grpc_channel
    health_stub = health_pb2_grpc.HealthStub(channel)

    resp = await health_stub.Check(
        health_pb2.HealthCheckRequest(service="crypto_risk.v1.SignalQueryService")
    )
    assert resp.status == health_pb2.HealthCheckResponse.SERVING
