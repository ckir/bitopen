"""Tests for Bayesian updating in signal engine."""

import math
from datetime import datetime, timedelta, timezone

import pytest

from signal_engine.models import BetaPrior, Curve
from signal_engine.scoring import BayesianUpdater


@pytest.fixture
def prior():
    return BetaPrior(alpha=2.0, beta=98.0)


@pytest.fixture
def updater(prior):
    return BayesianUpdater(prior=prior, k=3.0, half_life_days=180.0)


class TestBayesianUpdating:
    """Test log-odds Bayesian probability updating."""

    def test_bayesian_updating_increases_probability_on_positive_evidence(self, updater, prior):
        """Repeated positive evidence (> 0.5) should increase break probability."""
        t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
        p1 = updater.update(Curve.SECP256K1, evidence_strength=0.8, at=t0)
        p2 = updater.update(Curve.SECP256K1, evidence_strength=0.8, at=t0 + timedelta(days=1))

        assert p1 > prior.mean()
        assert p2 > p1

    def test_stronger_evidence_larger_update(self, prior):
        """Stronger evidence should cause larger probability update."""
        t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
        weak_updater = BayesianUpdater(prior=prior)
        strong_updater = BayesianUpdater(prior=prior)

        p_weak = weak_updater.update(Curve.SECP256K1, evidence_strength=0.6, at=t0)
        p_strong = strong_updater.update(Curve.SECP256K1, evidence_strength=0.9, at=t0)

        assert p_strong > p_weak

    def test_180_day_half_life_decay(self, updater):
        """After 180 days with neutral evidence (0.5), log-odds deviation halves."""
        t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
        updater.update(Curve.SECP256K1, evidence_strength=0.9, at=t0)
        l_after_event = updater.get_log_odds(Curve.SECP256K1)
        l0 = updater._l0

        updater.update(Curve.SECP256K1, evidence_strength=0.5, at=t0 + timedelta(days=180))
        l_after_180d = updater.get_log_odds(Curve.SECP256K1)

        expected_l = l0 + (l_after_event - l0) * 0.5
        assert math.isclose(l_after_180d, expected_l, rel_tol=1e-6)

    def test_10000_updates_bounded_in_open_unit_interval(self, updater):
        """10,000 extreme updates must remain strictly in (0, 1)."""
        t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
        for i in range(10_000):
            strength = 1.0 if i < 5_000 else 0.0
            prob = updater.update(
                Curve.SECP256K1,
                evidence_strength=strength,
                at=t0 + timedelta(hours=i),
            )
            assert 0.0 < prob < 1.0
