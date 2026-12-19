import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from crypto_risk.v1 import common_pb2, events_pb2


def test_signal_round_trip():
    orig = events_pb2.Signal(
        signal_id="sig-123",
        curve=common_pb2.CURVE_SECP256K1,
        break_prob_1y=0.01,
        break_prob_5y=0.05,
        expected_constant=2.5,
        confidence=0.92,
        evidence_ids=["ev-1", "ev-2"],
        model_version="v1.0.0",
    )
    raw = orig.SerializeToString()
    decoded = events_pb2.Signal()
    decoded.ParseFromString(raw)

    assert decoded.signal_id == orig.signal_id
    assert decoded.curve == orig.curve
    assert decoded.expected_constant == orig.expected_constant
    assert list(decoded.evidence_ids) == ["ev-1", "ev-2"]
    assert decoded.model_version == orig.model_version
