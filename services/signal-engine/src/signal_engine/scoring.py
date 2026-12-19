"""Signal scoring and Bayesian updating."""

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from signal_engine.models import (
    CryptanalyticEvent,
    Signal,
    SourceCredibility,
    ClaimType,
    Curve,
    BetaPrior,
)


@dataclass(frozen=True)
class SourceCredibilityWeight:
    """Credibility weights for different sources."""

    IACR: float = 0.9
    EPRINT: float = 0.9
    ARXIV: float = 0.8
    NIST: float = 0.95
    GITHUB: float = 0.6
    TWITTER: float = 0.3


@dataclass(frozen=True)
class ClaimTypeWeight:
    """Weights for different claim types."""

    BOUND_IMPROVEMENT: float = 1.0
    PRACTICAL_ATTACK: float = 2.0
    THEORETICAL_BREAK: float = 1.5
    SIDE_CHANNEL: float = 0.7
    IMPLEMENTATION_FLAW: float = 0.8
    QUANTUM_ALGORITHM: float = 1.2
    OTHER: float = 0.5


class HeuristicScorer:
    """Heuristic signal generator with credibility-weighted scoring."""

    SOURCE_WEIGHTS = SourceCredibilityWeight()
    CLAIM_WEIGHTS = ClaimTypeWeight()

    # ECDLP constants for secp256k1/P-256
    BASE_CONSTANT = 3.46  # sqrt(pi/2) ~ 1.25 * sqrt(n) for Pollard's rho
    _MAX_CLAIM_WEIGHT = max(vars(CLAIM_WEIGHTS).values())

    def __init__(self, model_version: str = "heuristic-v1"):
        self.model_version = model_version

    def credibility(self, source: SourceCredibility) -> float:
        """Get credibility weight for a source."""
        return getattr(self.SOURCE_WEIGHTS, source.value.upper(), 0.5)

    def claim_weight(self, claim_type: ClaimType) -> float:
        """Get weight for a claim type."""
        return getattr(self.CLAIM_WEIGHTS, claim_type.value.upper(), 0.5)

    def score_constant_delta(self, previous: float | None, claimed: float | None) -> float:
        """
        Score the significance of a constant improvement.

        Returns a score between 0 and 1 where:
        - 1.0 = massive breakthrough (constant -> 0)
        - 0.5 = no previous constant or no improvement
        - 0.0 = worse than previous
        """
        if previous is None or previous <= 0 or claimed is None or claimed <= 0:
            return 0.5

        if claimed >= previous:
            return 0.0  # No improvement or regression

        # Calculate relative improvement
        relative_improvement = (previous - claimed) / previous

        # Map to score using sigmoid-like function
        # 7% improvement -> ~0.3, 42% (Kiltz) -> ~0.8, 90% -> ~0.95
        score = 1.0 - math.exp(-5 * relative_improvement)
        return max(0.0, min(1.0, score))

    def _get_source_credibility(self, source: SourceCredibility | str) -> float:
        """Get normalized credibility score for source."""
        if isinstance(source, str):
            try:
                source = SourceCredibility(source)
            except ValueError:
                return 0.5
        return self.credibility(source)

    def _get_claim_weight(self, claim_type: ClaimType | str) -> float:
        """Get claim type weight."""
        if isinstance(claim_type, str):
            try:
                claim_type = ClaimType(claim_type)
            except ValueError:
                return 0.5
        return self.claim_weight(claim_type)

    def generate_signals(self, event: CryptanalyticEvent) -> list[Signal]:
        """Generate one Signal per curve from a cryptanalytic event."""
        # Base score from constant delta
        constant_score = self.score_constant_delta(
            event.previous_constant, event.claimed_constant
        )

        # Source credibility factor
        source_cred = self._get_source_credibility(event.source)

        # Claim type weight normalized to [0, 1]
        claim_wt = self._get_claim_weight(event.claim_type)
        normalized_claim_wt = max(0.0, min(1.0, claim_wt / self._MAX_CLAIM_WEIGHT))

        # Composite confidence score
        confidence = constant_score * 0.5 + source_cred * 0.3 + normalized_claim_wt * 0.2

        # Clamp confidence
        confidence = max(0.1, min(0.95, confidence))

        # Calculate break probabilities
        # Base probability scaled by confidence and constant improvement
        base_prob_1y = 0.01  # 1% base annual break probability
        base_prob_5y = 0.05  # 5% base 5-year break probability

        # Adjust based on constant improvement
        if event.previous_constant and event.claimed_constant:
            improvement_ratio = event.previous_constant / event.claimed_constant
            prob_multiplier = improvement_ratio ** 2  # Quadratic scaling
        else:
            prob_multiplier = 2.0

        break_prob_1y = min(0.5, base_prob_1y * prob_multiplier * (1 + confidence * 5))
        break_prob_5y = min(0.8, base_prob_5y * prob_multiplier * (1 + confidence * 10))

        # Ensure 5y > 1y
        if break_prob_5y < break_prob_1y:
            break_prob_5y = break_prob_1y * 1.5

        # Expected constant
        expected_constant = event.claimed_constant or self.BASE_CONSTANT

        curves = event.curves if event.curves else [Curve.SECP256K1]
        source_val = event.source.value if hasattr(event.source, "value") else event.source
        claim_val = event.claim_type.value if hasattr(event.claim_type, "value") else event.claim_type

        signals: list[Signal] = []
        for curve in curves:
            curve_val = curve.value if hasattr(curve, "value") else str(curve)
            signal_id = uuid5(
                NAMESPACE_URL,
                f"{event.event_id}:{curve_val}:{self.model_version}",
            )
            signals.append(
                Signal(
                    signal_id=signal_id,
                    curve=curve,
                    break_prob_1y=break_prob_1y,
                    break_prob_5y=break_prob_5y,
                    expected_constant=expected_constant,
                    confidence=confidence,
                    evidence_ids=[event.event_id],
                    model_version=self.model_version,
                    metadata={
                        "source": source_val,
                        "claim_type": claim_val,
                        "constant_score": constant_score,
                        "source_credibility": source_cred,
                        "claim_weight": claim_wt,
                        "normalized_claim_weight": normalized_claim_wt,
                    },
                )
            )
        return signals

    def generate_signal(self, event: CryptanalyticEvent) -> Signal:
        """Generate a single signal (first curve) from a cryptanalytic event."""
        return self.generate_signals(event)[0]


class BayesianUpdater:
    """Bayesian probability updater for break risk in log-odds space."""

    _MAX_CLAIM_WEIGHT = max(vars(ClaimTypeWeight()).values())
    _LOG_ODDS_MIN = -30.0
    _LOG_ODDS_MAX = 30.0

    def __init__(
        self,
        prior: BetaPrior | None = None,
        k: float = 3.0,
        half_life_days: float = 180.0,
    ):
        self.prior = prior or BetaPrior(alpha=1.0, beta=99.0)
        self.k = k
        self.half_life_days = half_life_days

        p0 = max(1e-12, min(1.0 - 1e-12, self.prior.mean()))
        self._l0 = math.log(p0 / (1.0 - p0))
        self._log_odds: dict[Curve, float] = {}
        self._last_updated: dict[Curve, datetime] = {}

    def update(self, curve: Curve, evidence_strength: float, at: datetime) -> float:
        """Update posterior log-odds for a curve with exponential time decay.

        ℓ ← ℓ₀ + (ℓ − ℓ₀) · 2^(−Δt / half_life) + k · (evidence_strength − 0.5)
        Returns updated probability strictly bounded in (0, 1).
        """
        l_prev = self._log_odds.get(curve, self._l0)
        if curve in self._last_updated:
            dt_days = max(0.0, (at - self._last_updated[curve]).total_seconds() / 86400.0)
            decay = 2.0 ** (-dt_days / self.half_life_days)
        else:
            decay = 1.0

        l_new = self._l0 + (l_prev - self._l0) * decay + self.k * (evidence_strength - 0.5)
        l_new = max(self._LOG_ODDS_MIN, min(self._LOG_ODDS_MAX, l_new))

        self._log_odds[curve] = l_new
        self._last_updated[curve] = at
        return self.get_probability(curve)

    def get_probability(self, curve: Curve) -> float:
        """Get current break probability for a curve, bounded in (0, 1)."""
        l_val = self._log_odds.get(curve, self._l0)
        return 1.0 / (1.0 + math.exp(-l_val))

    def get_log_odds(self, curve: Curve) -> float:
        """Get current log-odds for a curve."""
        return self._log_odds.get(curve, self._l0)

    def compute_evidence_strength(self, event: CryptanalyticEvent) -> float:
        """Compute normalized evidence strength in [0, 1] from an event."""
        constant_score = self._score_constant_delta(
            event.previous_constant, event.claimed_constant
        )
        source_cred = self._get_source_credibility(event.source)
        claim_wt = self._get_claim_weight(event.claim_type)
        norm_claim_wt = max(0.0, min(1.0, claim_wt / self._MAX_CLAIM_WEIGHT))
        strength = constant_score * 0.5 + source_cred * 0.3 + norm_claim_wt * 0.2
        return max(0.0, min(1.0, strength))

    def _score_constant_delta(self, previous: float | None, claimed: float | None) -> float:
        """Score constant delta (same logic as HeuristicScorer)."""
        if previous is None or previous <= 0 or claimed is None or claimed <= 0:
            return 0.5
        if claimed >= previous:
            return 0.0
        relative_improvement = (previous - claimed) / previous
        score = 1.0 - math.exp(-5 * relative_improvement)
        return max(0.0, min(1.0, score))

    def _get_source_credibility(self, source: SourceCredibility | str) -> float:
        if isinstance(source, str):
            try:
                source = SourceCredibility(source)
            except ValueError:
                return 0.5
        return getattr(SourceCredibilityWeight(), source.value.upper(), 0.5)

    def _get_claim_weight(self, claim_type: ClaimType | str) -> float:
        if isinstance(claim_type, str):
            try:
                claim_type = ClaimType(claim_type)
            except ValueError:
                return 0.5
        return getattr(ClaimTypeWeight(), claim_type.value.upper(), 0.5)