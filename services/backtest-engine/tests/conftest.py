"""Pytest fixtures and synthetic data helpers for backtest-engine unit tests."""

from datetime import datetime, timedelta
from typing import List

import numpy as np
import pandas as pd
import pytest

from backtest_engine.data import Signal
from backtest_engine.data_provider import MarketDataProvider, SignalProvider


def generate_synthetic_signals(count: int = 100, seed: int = 42) -> List[Signal]:
    """Generate deterministic synthetic signals for unit tests."""
    rng = np.random.default_rng(seed)
    base_date = datetime(2026, 1, 1)
    signals: List[Signal] = []
    for i in range(count):
        signals.append(
            Signal(
                signal_id=f"sig-{i}",
                timestamp=base_date + timedelta(days=i * 3.65),
                curve="secp256k1" if i % 2 == 0 else "p256",
                break_prob_1y=float(max(0.0, min(1.0, 0.1 + rng.normal(0, 0.15)))),
                break_prob_5y=float(max(0.0, min(1.0, 0.05 + rng.normal(0, 0.1)))),
                expected_constant=float(2.8 + rng.normal(0, 0.3)),
                confidence=float(max(0.3, min(1.0, 0.7 + rng.normal(0, 0.15)))),
                evidence_ids=[f"ev-{i}-{j}" for j in range(int(rng.integers(1, 4)))],
                model_version="heuristic-v1",
            )
        )
    return signals


def generate_synthetic_market_data(periods: int = 365, seed: int = 42) -> pd.DataFrame:
    """Generate deterministic synthetic market data for unit tests."""
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2026-01-01", periods=periods, freq="D")

    btc_returns = rng.normal(0.0002, 0.015, periods)
    btc_prices = 50000 * (1 + pd.Series(btc_returns, index=dates)).cumprod()

    eth_returns = rng.normal(0.0003, 0.02, periods)
    eth_prices = 3000 * (1 + pd.Series(eth_returns, index=dates)).cumprod()

    qrl_returns = rng.normal(0.0001, 0.03, periods)
    qrl_prices = 1.0 * (1 + pd.Series(qrl_returns, index=dates)).cumprod()

    frames = []
    for symbol, prices in [("BTC-USD", btc_prices), ("ETH-USD", eth_prices), ("QRL-USD", qrl_prices)]:
        df = pd.DataFrame(
            {
                "open": prices * 0.999,
                "high": prices * 1.005,
                "low": prices * 0.995,
                "close": prices,
                "volume": rng.uniform(1000, 10000, periods),
            },
            index=dates,
        )
        df["symbol"] = symbol
        frames.append(df)

    return pd.concat(frames).sort_index()


@pytest.fixture(autouse=True)
def _mock_synthetic_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Provide deterministic synthetic data when no TimescaleDB is running."""

    def _load_signals(self: SignalProvider) -> None:
        self._signal_cache = generate_synthetic_signals()
        self._loaded = True

    def _load_market_data(self: MarketDataProvider) -> None:
        self._market_cache = generate_synthetic_market_data()
        self._loaded = True

    monkeypatch.setattr(SignalProvider, "_load_signals", _load_signals)
    monkeypatch.setattr(MarketDataProvider, "_load_market_data", _load_market_data)
