"""Tests for Bayesian updating in signal engine."""

import pytest
from datetime import datetime
from uuid import uuid4

# These imports will fail initially - that's expected for TDD
try:
    from signal_engine.scoring import BayesianUpdater, BetaPrior
    from signal_engine.models import CryptanalyticEvent
except ImportError:
    BayesianUpdater = None
    BetaPrior = None
    CryptanalyticEvent = None


@pytest.fixture
def prior():
    if BetaPrior is None:
        pytest.skip("signal_engine not implemented yet")
    return BetaPrior(alpha=2, beta=98)  # ~2% prior, more balanced


@pytest.fixture
def updater(prior):
    if BayesianUpdater is None:
        pytest.skip("signal_engine not implemented yet")
    return BayesianUpdater(prior)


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
        curves=["secp256k1"],
        claim_type="bound_improvement",
        claimed_constant=2.0,
        previous_constant=3.46,
        metadata={},
    )


class TestBayesianUpdating:
    """Test Bayesian probability updating."""

    def test_bayesian_updating_increases_probability_on_repeated_evidence(self, updater, prior):
        """Multiple independent bound improvements should increase break probability."""
        # First event: Zhang sqrt(12) -> 3.46
        event1 = CryptanalyticEvent(
            event_id=uuid4(),
            source="eprint",
            title="Zhang Bound",
            abstract_text="...",
            authors=["Zhang"],
            url="https://eprint.iacr.org/2026/001",
            published_at=int(datetime.utcnow().timestamp() * 1000),
            curves=["secp256k1"],
            claim_type="bound_improvement",
            claimed_constant=3.46,
            previous_constant=None,
            metadata={},
        )
        post1 = updater.update(event1)
        
        # Second event: Kiltz 3.46 -> 2.0 (independent)
        event2 = CryptanalyticEvent(
            event_id=uuid4(),
            source="eprint",
            title="Kiltz Bound",
            abstract_text="...",
            authors=["Kiltz"],
            url="https://eprint.iacr.org/2026/002",
            published_at=int(datetime.utcnow().timestamp() * 1000),
            curves=["secp256k1"],
            claim_type="bound_improvement",
            claimed_constant=2.0,
            previous_constant=3.46,
            metadata={},
        )
        post2 = updater.update(event2)
        
        assert post2.mean() > post1.mean()  # probability increased
        # Note: variance may increase for very skewed priors; check mean instead

    def test_single_event_updates_prior(self, updater, prior, sample_event):
        """Single event should update prior."""
        posterior = updater.update(sample_event)
        
        assert posterior.mean() > prior.mean()
        # Note: variance may increase for very skewed priors; check mean instead

    def test_stronger_evidence_larger_update(self, prior):
        """Stronger evidence (larger constant drop) should cause larger update."""
        weak_updater = BayesianUpdater(prior)
        strong_updater = BayesianUpdater(prior)
        
        # Weak evidence: small constant improvement
        weak_event = CryptanalyticEvent(
            event_id=uuid4(),
            source="eprint",
            title="Weak",
            abstract_text="...",
            authors=["Test"],
            url="https://eprint.iacr.org/2026/001",
            published_at=int(datetime.utcnow().timestamp() * 1000),
            curves=["secp256k1"],
            claim_type="bound_improvement",
            claimed_constant=3.2,
            previous_constant=3.46,
            metadata={},
        )
        
        # Strong evidence: large constant improvement
        strong_event = CryptanalyticEvent(
            event_id=uuid4(),
            source="eprint",
            title="Strong",
            abstract_text="...",
            authors=["Test"],
            url="https://eprint.iacr.org/2026/002",
            published_at=int(datetime.utcnow().timestamp() * 1000),
            curves=["secp256k1"],
            claim_type="bound_improvement",
            claimed_constant=2.0,
            previous_constant=3.46,
            metadata={},
        )
        
        weak_post = weak_updater.update(weak_event)
        strong_post = strong_updater.update(strong_event)
        
        assert strong_post.mean() > weak_post.mean()

    def test_credibility_affects_update(self, prior):
        """Higher credibility sources should cause larger updates."""
        low_cred_updater = BayesianUpdater(prior)
        high_cred_updater = BayesianUpdater(prior)
        
        # Low credibility: Twitter
        twitter_event = CryptanalyticEvent(
            event_id=uuid4(),
            source="twitter",
            title="Tweet",
            abstract_text="...",
            authors=["@test"],
            url="https://twitter.com/test/status/123",
            published_at=int(datetime.utcnow().timestamp() * 1000),
            curves=["secp256k1"],
            claim_type="bound_improvement",
            claimed_constant=2.0,
            previous_constant=3.46,
            metadata={},
        )
        
        # High credibility: IACR ePrint
        eprint_event = CryptanalyticEvent(
            event_id=uuid4(),
            source="eprint",
            title="Paper",
            abstract_text="...",
            authors=["Author"],
            url="https://eprint.iacr.org/2026/001",
            published_at=int(datetime.utcnow().timestamp() * 1000),
            curves=["secp256k1"],
            claim_type="bound_improvement",
            claimed_constant=2.0,
            previous_constant=3.46,
            metadata={},
        )
        
        twitter_post = low_cred_updater.update(twitter_event)
        eprint_post = high_cred_updater.update(eprint_event)
        
        assert eprint_post.mean() > twitter_post.mean()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])