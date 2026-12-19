"""gRPC server for SignalQueryService and health checking."""

import base64
from datetime import datetime, timezone
import json
import logging
from typing import Any

import grpc
from google.protobuf.timestamp_pb2 import Timestamp
from grpc_health.v1 import health, health_pb2, health_pb2_grpc

from crypto_risk.v1 import common_pb2, events_pb2, signal_service_pb2, signal_service_pb2_grpc
from signal_engine.database import SignalDatabase
from signal_engine.models import Curve

logger = logging.getLogger(__name__)

DEFAULT_PAGE_SIZE = 100
MAX_PAGE_SIZE = 1000

_PROTO_TO_CURVE = {
    common_pb2.CURVE_SECP256K1: Curve.SECP256K1.value,
    common_pb2.CURVE_P256: Curve.P256.value,
    common_pb2.CURVE_P384: Curve.P384.value,
    common_pb2.CURVE_P521: Curve.P521.value,
    common_pb2.CURVE_ED25519: Curve.ED25519.value,
    common_pb2.CURVE_ED448: Curve.ED448.value,
}
_CURVE_TO_PROTO = {v: k for k, v in _PROTO_TO_CURVE.items()}


def _encode_page_token(timestamp: datetime, signal_id: Any) -> str:
    payload = json.dumps({"ts": timestamp.isoformat(), "id": str(signal_id)}).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii")


def _decode_page_token(token: str) -> tuple[datetime, str]:
    try:
        raw = base64.urlsafe_b64decode(token.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
        ts = datetime.fromisoformat(data["ts"])
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return ts, str(data["id"])
    except Exception as exc:
        raise ValueError(f"Invalid page_token: {exc}") from exc


def _row_to_proto(row: dict[str, Any]) -> events_pb2.Signal:
    ts = Timestamp()
    row_ts = row["timestamp"]
    if row_ts.tzinfo is None:
        row_ts = row_ts.replace(tzinfo=timezone.utc)
    ts.FromDatetime(row_ts)

    kwargs: dict[str, Any] = {
        "signal_id": str(row["signal_id"]),
        "timestamp": ts,
        "curve": _CURVE_TO_PROTO.get(row["curve"], common_pb2.CURVE_UNSPECIFIED),
        "break_prob_1y": float(row["break_prob_1y"]),
        "break_prob_5y": float(row["break_prob_5y"]),
        "confidence": float(row["confidence"]),
        "evidence_ids": [str(eid) for eid in (row.get("evidence_ids") or [])],
        "model_version": str(row["model_version"]),
    }
    if row.get("expected_constant") is not None:
        kwargs["expected_constant"] = float(row["expected_constant"])

    return events_pb2.Signal(**kwargs)


class SignalQueryServiceServicer(signal_service_pb2_grpc.SignalQueryServiceServicer):
    """gRPC servicer for querying cryptanalytic risk signals."""

    def __init__(self, database: SignalDatabase):
        self.database = database

    async def GetLatestSignal(
        self,
        request: signal_service_pb2.GetLatestSignalRequest,
        context: grpc.aio.ServicerContext,
    ) -> signal_service_pb2.GetLatestSignalResponse:
        curve_str = _PROTO_TO_CURVE.get(request.curve)
        if curve_str is None:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, f"Unsupported curve: {request.curve}")

        row = await self.database.get_latest_signal(curve_str)
        if row is None:
            await context.abort(grpc.StatusCode.NOT_FOUND, f"No signal found for curve {curve_str}")

        return signal_service_pb2.GetLatestSignalResponse(signal=_row_to_proto(row))

    async def ListSignalHistory(
        self,
        request: signal_service_pb2.ListSignalHistoryRequest,
        context: grpc.aio.ServicerContext,
    ) -> signal_service_pb2.ListSignalHistoryResponse:
        curve_str = _PROTO_TO_CURVE.get(request.curve)
        if curve_str is None:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, f"Unsupported curve: {request.curve}")

        page_size = request.page_size if request.page_size != 0 else DEFAULT_PAGE_SIZE
        if page_size < 1 or page_size > MAX_PAGE_SIZE:
            await context.abort(
                grpc.StatusCode.INVALID_ARGUMENT,
                f"page_size must be between 1 and {MAX_PAGE_SIZE}, got {page_size}",
            )

        cursor_ts = None
        cursor_id = None
        if request.page_token:
            try:
                cursor_ts, cursor_id = _decode_page_token(request.page_token)
            except ValueError as exc:
                await context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(exc))

        start_time = (
            request.start_time.ToDatetime(tzinfo=timezone.utc)
            if request.HasField("start_time")
            else None
        )
        end_time = (
            request.end_time.ToDatetime(tzinfo=timezone.utc)
            if request.HasField("end_time")
            else None
        )

        rows = await self.database.list_signal_history(
            curve=curve_str,
            start_time=start_time,
            end_time=end_time,
            page_size=page_size,
            cursor_ts=cursor_ts,
            cursor_id=cursor_id,
        )

        has_more = len(rows) > page_size
        page_rows = rows[:page_size]
        next_page_token = (
            _encode_page_token(page_rows[-1]["timestamp"], page_rows[-1]["signal_id"])
            if has_more and page_rows
            else ""
        )

        return signal_service_pb2.ListSignalHistoryResponse(
            signals=[_row_to_proto(r) for r in page_rows],
            next_page_token=next_page_token,
        )


async def create_grpc_server(
    database: SignalDatabase,
    listen_addr: str = "[::]:50051",
) -> grpc.aio.Server:
    """Create and configure the async gRPC server with SignalQueryService and HealthServicer."""
    server = grpc.aio.server()
    signal_service_pb2_grpc.add_SignalQueryServiceServicer_to_server(
        SignalQueryServiceServicer(database), server
    )

    health_servicer = health.aio.HealthServicer()
    health_pb2_grpc.add_HealthServicer_to_server(health_servicer, server)
    await health_servicer.set("", health_pb2.HealthCheckResponse.SERVING)
    await health_servicer.set(
        "crypto_risk.v1.SignalQueryService",
        health_pb2.HealthCheckResponse.SERVING,
    )

    server.add_insecure_port(listen_addr)
    return server
