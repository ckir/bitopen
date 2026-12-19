"""Pydantic models for signal engine."""

from datetime import datetime
from enum import Enum
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, ConfigDict


class SourceCredibility(str, Enum):
    """Source credibility levels."""

    IACR = "iacr"
    EPRINT = "eprint"
    ARXIV = "arxiv"
    NIST = "nist"
    GITHUB = "github"
    TWITTER = "twitter"


class ClaimType(str, Enum):
    """Types of cryptanalytic claims."""

    BOUND_IMPROVEMENT = "bound_improvement"
    PRACTICAL_ATTACK = "practical_attack"
    THEORETICAL_BREAK = "theoretical_break"
    SIDE_CHANNEL = "side_channel"
    IMPLEMENTATION_FLAW = "implementation_flaw"
    QUANTUM_ALGORITHM = "quantum_algorithm"
    OTHER = "other"


class Curve(str, Enum):
    """Supported elliptic curves."""

    SECP256K1 = "secp256k1"
    P256 = "P-256"
    P384 = "P-384"
    P521 = "P-521"
    ED25519 = "ed25519"
    ED448 = "ed448"


class CryptanalyticEvent(BaseModel):
    """Cryptanalytic event from ingestion service."""

    model_config = ConfigDict(use_enum_values=True)

    event_id: UUID = Field(default_factory=uuid4)
    source: SourceCredibility
    title: str
    abstract_text: str
    authors: list[str]
    url: str
    published_at: int  # Unix timestamp in milliseconds
    curves: list[Curve]
    claim_type: ClaimType
    claimed_constant: float | None = None
    previous_constant: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    def model_copy(self, update: dict | None = None, **kwargs):
        """Create a copy with updates."""
        data = self.model_dump()
        if update:
            data.update(update)
        data.update(kwargs)
        return self.__class__(**data)


class Signal(BaseModel):
    """Generated trading signal."""

    model_config = ConfigDict(use_enum_values=True)

    signal_id: UUID = Field(default_factory=uuid4)
    timestamp: int = Field(default_factory=lambda: int(datetime.utcnow().timestamp() * 1000))
    curve: Curve
    break_prob_1y: float = Field(ge=0.0, le=1.0)
    break_prob_5y: float = Field(ge=0.0, le=1.0)
    expected_constant: float | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_ids: list[UUID]
    model_version: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class BetaPrior(BaseModel):
    """Beta distribution prior for Bayesian updating."""

    alpha: float = Field(gt=0.0)
    beta: float = Field(gt=0.0)

    def mean(self) -> float:
        return self.alpha / (self.alpha + self.beta)

    def variance(self) -> float:
        a, b = self.alpha, self.beta
        return (a * b) / ((a + b) ** 2 * (a + b + 1))

    def update(self, success: bool, weight: float = 1.0) -> "BetaPrior":
        """Return updated prior after observing evidence."""
        if success:
            return BetaPrior(alpha=self.alpha + weight, beta=self.beta)
        else:
            return BetaPrior(alpha=self.alpha, beta=self.beta + weight)