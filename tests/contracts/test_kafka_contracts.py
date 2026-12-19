"""Contract tests for Kafka protobuf payloads."""

from google.protobuf.timestamp_pb2 import Timestamp

from crypto_risk.v1 import common_pb2, events_pb2


def test_signal_protobuf_round_trip() -> None:
    """Verify Signal protobuf binary payload round-trips cleanly."""
    ts = Timestamp(seconds=1700000000, nanos=123456000)
    original = events_pb2.Signal(
        signal_id="sig-001",
        timestamp=ts,
        curve=common_pb2.CURVE_SECP256K1,
        break_prob_1y=0.012,
        break_prob_5y=0.085,
        expected_constant=256.0,
        confidence=0.91,
        evidence_ids=["ev-1", "ev-2"],
        model_version="v1.2.0",
    )

    payload = original.SerializeToString()
    assert isinstance(payload, bytes)
    assert len(payload) > 0

    decoded = events_pb2.Signal()
    decoded.ParseFromString(payload)

    assert decoded.DESCRIPTOR.full_name == "crypto_risk.v1.Signal"
    assert decoded.signal_id == original.signal_id
    assert decoded.timestamp.seconds == original.timestamp.seconds
    assert decoded.timestamp.nanos == original.timestamp.nanos
    assert decoded.curve == original.curve
    assert decoded.break_prob_1y == original.break_prob_1y
    assert decoded.break_prob_5y == original.break_prob_5y
    assert decoded.HasField("expected_constant")
    assert decoded.expected_constant == original.expected_constant
    assert decoded.confidence == original.confidence
    assert list(decoded.evidence_ids) == ["ev-1", "ev-2"]
    assert decoded.model_version == original.model_version


def test_signal_protobuf_optional_field_omitted() -> None:
    """Verify Signal round-trips when optional expected_constant is omitted."""
    original = events_pb2.Signal(
        signal_id="sig-002",
        curve=common_pb2.CURVE_ED25519,
        break_prob_1y=0.001,
        break_prob_5y=0.01,
        confidence=0.75,
        model_version="v1.0.0",
    )

    decoded = events_pb2.Signal()
    decoded.ParseFromString(original.SerializeToString())

    assert not decoded.HasField("expected_constant")
    assert decoded.signal_id == "sig-002"
    assert decoded.curve == common_pb2.CURVE_ED25519


def test_cryptanalytic_event_protobuf_round_trip() -> None:
    """Verify CryptanalyticEvent protobuf binary payload round-trips cleanly."""
    published = Timestamp(seconds=1700000500, nanos=0)
    original = events_pb2.CryptanalyticEvent(
        event_id="evt-123",
        source=common_pb2.SOURCE_ARXIV,
        title="New Lattice Reduction Bound",
        summary="Improved asymptotic constant for ECDLP.",
        url="https://arxiv.org/abs/2401.00001",
        published_at=published,
        target_curve=common_pb2.CURVE_SECP256K1,
        claim_type=common_pb2.CLAIM_TYPE_BOUND_IMPROVEMENT,
        claimed_constant=1.18,
        previous_constant=1.25,
        credibility_score=0.88,
        metadata={"author": "researcher", "peer_reviewed": "true"},
    )

    payload = original.SerializeToString()
    assert isinstance(payload, bytes)
    assert len(payload) > 0

    decoded = events_pb2.CryptanalyticEvent()
    decoded.ParseFromString(payload)

    assert decoded.DESCRIPTOR.full_name == "crypto_risk.v1.CryptanalyticEvent"
    assert decoded.event_id == original.event_id
    assert decoded.source == original.source
    assert decoded.title == original.title
    assert decoded.summary == original.summary
    assert decoded.url == original.url
    assert decoded.published_at.seconds == original.published_at.seconds
    assert decoded.target_curve == original.target_curve
    assert decoded.claim_type == original.claim_type
    assert decoded.HasField("claimed_constant")
    assert decoded.claimed_constant == original.claimed_constant
    assert decoded.HasField("previous_constant")
    assert decoded.previous_constant == original.previous_constant
    assert decoded.credibility_score == original.credibility_score
    assert dict(decoded.metadata) == {"author": "researcher", "peer_reviewed": "true"}
