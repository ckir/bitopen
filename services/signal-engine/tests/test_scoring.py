"""Tests for signal engine scoring module."""

import pytest
from datetime import datetime
from uuid import uuid4

# These imports will fail initially - that's expected for TDD
try:
    from signal_engine.scoring import HeuristicScorer, SourceCredibility
    from signal_engine.models import CryptanalyticEvent, Signal
except ImportError:
    HeuristicScorer = None
    SourceCredibility = None
    CryptanalyticEvent = None
    Signal = None


@pytest.fixture
def scorer():
    if HeuristicScorer is None:
        pytest.skip("signal_engine not implemented yet")
    return HeuristicScorer()


@pytest.fixture
def sample_event():
    """Create a sample CryptanalyticEvent for testing."""
    if CryptanalyticEvent is None:
        pytest.skip("signal_engine not implemented yet")
    return CryptanalyticEvent(
        event_id=uuid4(),
        source="eprint",
        title="Test Paper",
        abstract_text="Test abstract",
        authors=["Test Author"],
        url="https://eprint.iacr.org/2026/001",
        published_at=int(datetime.utcnow().timestamp() * 1000),
        curves=["secp256k1", "P-256"],
        claim_type="bound_improvement",
        claimed_constant=2.0,
        previous_constant=3.46,
        metadata={},
    )


class TestSourceCredibility:
    """Test source credibility weights."""

    def test_source_credibility_weights(self, scorer):
        assert scorer.credibility(SourceCredibility.IACR) == 0.9
        assert scorer.credibility(SourceCredibility.ARXIV) == 0.8
        assert scorer.credibility(SourceCredibility.NIST) == 0.95
        assert scorer.credibility(SourceCredibility.GITHUB) == 0.6
        assert scorer.credibility(SourceCredibility.TWITTER) == 0.3


class TestConstantDeltaScoring:
    """Test constant delta scoring."""

    def test_significant_constant_drop(self, scorer):
        """Kiltz: 3.46 -> 2.0 = 42% drop should score high."""
        score = scorer.score_constant_delta(3.46, 2.0)
        assert 0.7 < score < 0.9

    def test_minor_constant_improvement(self, scorer):
        """Minor improvement: 3.46 -> 3.2 = 7% drop should score lower."""
        score = scorer.score_constant_delta(3.46, 3.2)
        assert 0.2 < score < 0.4

    def test_no_previous_constant(self, scorer):
        """No previous constant should return neutral score."""
        score = scorer.score_constant_delta(None, 2.0)
        assert score == 0.5

        score = scorer.score_constant_delta(0, 2.0)
        assert score == 0.5


class TestCompositeSignalGeneration:
    """Test composite signal generation."""

    def test_generate_signal_from_event(self, scorer, sample_event):
        signal = scorer.generate_signal(sample_event)
        
        assert signal.break_prob_1y > 0.1
        assert signal.break_prob_5y > signal.break_prob_1y
        assert signal.confidence > 0.5
        assert signal.curve in ["secp256k1", "P-256"]
        assert signal.model_version == "heuristic-v1"
        assert len(signal.evidence_ids) == 1
        assert signal.evidence_ids[0] == sample_event.event_id

    def test_twitter_source_lower_confidence(self, scorer, sample_event):
        """Twitter source should produce lower confidence signals."""
        twitter_event = sample_event.model_copy(update={"source": "twitter"})
        twitter_signal = scorer.generate_signal(twitter_event)
        
        eprint_signal = scorer.generate_signal(sample_event)
        
        assert twitter_signal.confidence < eprint_signal.confidence
        assert twitter_signal.break_prob_1y < eprint_signal.break_prob_1y

    def test_practical_attack_higher_weight(self, scorer, sample_event):
        """Practical attack claim type should score higher."""
        attack_event = sample_event.model_copy(update={"claim_type": "practical_attack"})
        attack_signal = scorer.generate_signal(attack_event)
        
        bound_signal = scorer.generate_signal(sample_event)
        
        assert attack_signal.confidence > bound_signal.confidence

    def test_generate_signals_three_curves_deterministic_ids(self, scorer, sample_event):
        """3-curve event should produce 3 Signals with deterministic uuid5 IDs."""
        from uuid import NAMESPACE_URL, uuid5

        three_curve_event = sample_event.model_copy(
            update={"curves": ["secp256k1", "P-256", "ed25519"]}
        )
        signals = scorer.generate_signals(three_curve_event)
        assert len(signals) == 3

        expected_curves = ["secp256k1", "P-256", "ed25519"]
        for signal, curve_str in zip(signals, expected_curves):
            assert signal.curve.value == curve_str
            expected_id = uuid5(
                NAMESPACE_URL,
                f"{three_curve_event.event_id}:{curve_str}:{scorer.model_version}",
            )
            assert signal.signal_id == expected_id
            assert 0.0 <= signal.metadata["normalized_claim_weight"] <= 1.0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])