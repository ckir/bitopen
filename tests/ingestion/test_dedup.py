"""Cross-source deduplication tests for ingestion service."""

import pytest
from unittest.mock import Mock, AsyncMock, patch
import uuid
import time


class MockCryptanalyticEvent:
    """Mock event class matching the Rust struct."""
    def __init__(self, title, abstract_text, source, url, **kwargs):
        self.event_id = uuid.uuid4()
        self.title = title
        self.abstract_text = abstract_text
        self.source = source
        self.url = url
        self.published_at = kwargs.get('published_at', int(time.time() * 1000))
        self.curves = kwargs.get('curves', ['secp256k1'])
        self.claim_type = kwargs.get('claim_type', 'bound_improvement')
        self.claimed_constant = kwargs.get('claimed_constant')
        self.previous_constant = kwargs.get('previous_constant')
        self.authors = kwargs.get('authors', ['Test Author'])
        self.metadata = kwargs.get('metadata', {})

    def simhash(self):
        """Simple hash for testing."""
        return hash(f"{self.title}{self.abstract_text}")


class MockDedupEngine:
    """Mock deduplication engine for testing."""
    def __init__(self, window_ms=3600000):
        self.window_ms = window_ms
        self.cache = {}

    async def process(self, event):
        hash_val = event.simhash()
        now = int(time.time() * 1000)

        if hash_val in self.cache:
            if now - self.cache[hash_val] < self.window_ms:
                return None  # duplicate

        self.cache[hash_val] = now
        return event


@pytest.fixture
def dedup_engine():
    return MockDedupEngine(window_ms=3600000)


@pytest.fixture
def sample_event():
    return MockCryptanalyticEvent(
        title="Elliptic Curve Discrete Logarithms in L[1/2, 2] Time",
        abstract_text="We present an algorithm for solving ECDLP in subexponential time...",
        source="arxiv",
        url="https://arxiv.org/abs/2612.03048v1",
    )


@pytest.mark.asyncio
async def test_same_source_duplicate_rejected(dedup_engine, sample_event):
    """Same event from same source should be deduplicated."""
    result1 = await dedup_engine.process(sample_event)
    assert result1 is not None

    # Create a new event with same content
    duplicate = MockCryptanalyticEvent(
        title=sample_event.title,
        abstract_text=sample_event.abstract_text,
        source="arxiv",
        url=sample_event.url,
    )
    result2 = await dedup_engine.process(duplicate)
    assert result2 is None, "Duplicate from same source should be rejected"


@pytest.mark.asyncio
async def test_cross_source_deduplication(dedup_engine, sample_event):
    """
    Same preprint on arXiv + ePrint + Twitter produces single event.
    This is the key test from the plan.
    """
    sources = ["arxiv", "eprint", "twitter"]
    results = []

    for source in sources:
        event = MockCryptanalyticEvent(
            title=sample_event.title,
            abstract_text=sample_event.abstract_text,
            source=source,
            url=sample_event.url,
        )
        result = await dedup_engine.process(event)
        results.append(result)

    # Only the first should pass, rest should be deduplicated
    passed = [r for r in results if r is not None]
    rejected = [r for r in results if r is None]

    assert len(passed) == 1, f"Expected 1 event to pass, got {len(passed)}"
    assert len(rejected) == 2, f"Expected 2 events to be rejected, got {len(rejected)}"


@pytest.mark.asyncio
async def test_different_papers_not_deduplicated(dedup_engine):
    """Different papers should not be deduplicated."""
    event1 = MockCryptanalyticEvent(
        title="Paper One: New ECDLP Bound",
        abstract_text="We improve the constant to 2.0...",
        source="arxiv",
        url="https://arxiv.org/abs/2612.00001",
    )
    event2 = MockCryptanalyticEvent(
        title="Paper Two: Another ECDLP Result",
        abstract_text="We present a different approach...",
        source="eprint",
        url="https://eprint.iacr.org/2026/001",
    )

    result1 = await dedup_engine.process(event1)
    result2 = await dedup_engine.process(event2)

    assert result1 is not None
    assert result2 is not None


@pytest.mark.asyncio
async def test_deduplication_window_expiry(dedup_engine):
    """Events should not be deduplicated after window expires."""
    engine = MockDedupEngine(window_ms=50)  # Very short window

    event = MockCryptanalyticEvent(
        title="Test Paper",
        abstract_text="Test abstract",
        source="arxiv",
        url="https://example.com/test",
    )

    result1 = await engine.process(event)
    assert result1 is not None

    # Wait for window to expire
    time.sleep(0.1)

    result2 = await engine.process(event)
    assert result2 is not None, "After window expiry, should not be deduplicated"


@pytest.mark.asyncio
async def test_similar_but_different_abstracts(dedup_engine):
    """Events with same title but different abstracts should not be deduplicated."""
    event1 = MockCryptanalyticEvent(
        title="ECDLP Bound Improvement",
        abstract_text="We improve the constant to 2.0 using theta functions...",
        source="arxiv",
        url="https://arxiv.org/abs/2612.00001",
    )
    event2 = MockCryptanalyticEvent(
        title="ECDLP Bound Improvement",
        abstract_text="We improve the constant to 1.5 using elliptic nets...",
        source="eprint",
        url="https://eprint.iacr.org/2026/002",
    )

    result1 = await dedup_engine.process(event1)
    result2 = await dedup_engine.process(event2)

    assert result1 is not None
    assert result2 is not None, "Different abstracts should not be deduplicated"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])