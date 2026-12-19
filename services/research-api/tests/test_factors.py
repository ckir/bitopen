"""
Tests for Research API Factor Libraries
"""

import pytest
import pandas as pd
import numpy as np
from unittest.mock import Mock, patch, MagicMock
from datetime import datetime, timedelta

from research_api.factors import (
    CryptanalyticFactorLibrary,
    MarketFactorLibrary,
    RiskFactorLibrary,
    FactorLibrary,
)


class TestCryptanalyticFactorLibrary:
    """Tests for CryptanalyticFactorLibrary."""
    
    @pytest.fixture
    def crypto_lib(self):
        """Create factor library with mocked engine."""
        with patch('research_api.factors.cryptanalytic.create_engine') as mock_create_engine:
            from sqlalchemy.engine import Engine
            mock_engine = Mock(spec=Engine)
            mock_create_engine.return_value = mock_engine
            lib = CryptanalyticFactorLibrary("postgresql://test")
            lib.engine = mock_engine
            return lib
    
    def test_list_factors(self, crypto_lib):
        """Test listing available factors."""
        factors = crypto_lib.list_factors()
        assert "break_prob_1y" in factors
        assert "break_prob_5y" in factors
        assert "expected_constant" in factors
        assert "confidence" in factors
        assert "signal_count" in factors
        assert "constant_trajectory" in factors
        assert "hidden_constant_estimate" in factors
        assert "signal_quality" in factors
    
    def test_unknown_factor_raises(self, crypto_lib):
        """Test that unknown factor raises ValueError."""
        with pytest.raises(ValueError, match="Unknown factor"):
            crypto_lib.get_factor("unknown_factor", "secp256k1", "2026-01-01", "2026-12-31")
    
    def test_get_factor_calls_correct_method(self, crypto_lib):
        """Test that get_factor routes to correct private method."""
        mock_result = pd.Series([0.1, 0.15, 0.2], 
                                index=pd.date_range("2026-01-01", periods=3, freq="D", tz="UTC"),
                                name="break_prob_1y")
        
        # Patch pd.read_sql at the module where it's used
        with patch('research_api.factors.cryptanalytic.pd.read_sql', return_value=mock_result.to_frame()) as mock_read_sql:
            result = crypto_lib.get_factor("break_prob_1y", "secp256k1", "2026-01-01", "2026-12-31")
            mock_read_sql.assert_called_once()
            pd.testing.assert_series_equal(result, mock_result)


class TestMarketFactorLibrary:
    """Tests for MarketFactorLibrary."""
    
    @pytest.fixture
    def mock_engine(self):
        return Mock()
    
    @pytest.fixture
    def market_lib(self, mock_engine):
        with patch('research_api.factors.market.create_engine', return_value=mock_engine):
            lib = MarketFactorLibrary("postgresql://test")
            lib.engine = mock_engine
            return lib
    
    def test_list_factors(self, market_lib):
        factors = market_lib.list_factors()
        assert "returns" in factors
        assert "volatility" in factors
        assert "volume" in factors
        assert "vwap" in factors
        assert "bid_ask_spread" in factors
    
    def test_unknown_factor_raises(self, market_lib):
        with pytest.raises(ValueError, match="Unknown factor"):
            market_lib.get_factor("unknown", "BTC-USD", "2026-01-01", "2026-12-31")


class TestRiskFactorLibrary:
    """Tests for RiskFactorLibrary."""
    
    @pytest.fixture
    def mock_engine(self):
        return Mock()
    
    @pytest.fixture
    def risk_lib(self, mock_engine):
        with patch('research_api.factors.risk.create_engine', return_value=mock_engine):
            lib = RiskFactorLibrary("postgresql://test")
            lib.engine = mock_engine
            return lib
    
    def test_list_factors(self, risk_lib):
        factors = risk_lib.list_factors()
        assert "crypto_beta" in factors
        assert "var_95" in factors
        assert "cvar_95" in factors
        assert "max_drawdown" in factors
        assert "sharpe" in factors
        assert "sortino" in factors
        assert "calmar" in factors

    def test_crypto_beta_matches_contract_fixture(self, risk_lib):
        import json
        from pathlib import Path

        fixture_path = Path(__file__).resolve().parents[3] / "tests" / "contracts" / "beta_fixture.json"
        with open(fixture_path) as f:
            fixture = json.load(f)

        dates = pd.to_datetime(fixture["dates"])
        break_prob = pd.Series(fixture["break_prob_1y"], index=dates, name="break_prob_1y")

        def mock_market_get_factor(name, symbol, start, end, **kwargs):
            return pd.Series(fixture["returns"][symbol], index=dates, name="returns")

        def mock_crypto_get_factor(name, curve, start, end, **kwargs):
            return break_prob

        with patch("research_api.factors.market.create_engine"), \
             patch("research_api.factors.cryptanalytic.create_engine"), \
             patch("research_api.factors.market.MarketFactorLibrary.get_factor", side_effect=mock_market_get_factor), \
             patch("research_api.factors.cryptanalytic.CryptanalyticFactorLibrary.get_factor", side_effect=mock_crypto_get_factor):
            btc_beta = risk_lib.get_factor("crypto_beta", "BTC", dates[0], dates[-1], window=60).iloc[-1]
            qrl_beta = risk_lib.get_factor("crypto_beta", "QRL", dates[0], dates[-1], window=60).iloc[-1]
            usdc_beta = risk_lib.get_factor("crypto_beta", "USDC", dates[0], dates[-1], window=60).iloc[-1]

        assert btc_beta == pytest.approx(0.5, abs=0.1)
        assert qrl_beta == pytest.approx(-0.4, abs=0.1)
        assert abs(usdc_beta) < 0.05


class TestFactorLibrary:
    """Tests for unified FactorLibrary."""
    
    @pytest.fixture
    def factor_lib(self):
        # Create a FactorLibrary with mocked sub-libraries
        lib = FactorLibrary.__new__(FactorLibrary)
        lib._db_url = "postgresql://test"
        
        # Create mock instances
        mock_crypto = Mock()
        mock_crypto.list_factors.return_value = ["break_prob_1y", "break_prob_5y"]
        mock_crypto.get_factor.return_value = pd.Series([0.1, 0.15], name="break_prob_1y")
        
        mock_market = Mock()
        mock_market.list_factors.return_value = ["returns", "volatility"]
        mock_market.get_factor.return_value = pd.Series([0.01, -0.02], name="returns")
        
        mock_risk = Mock()
        mock_risk.list_factors.return_value = ["crypto_beta", "var_95"]
        mock_risk.get_factor.return_value = pd.Series([1.2, 1.3], name="crypto_beta")
        
        lib._cryptanalytic = mock_crypto
        lib._market = mock_market
        lib._risk = mock_risk
        
        return lib
    
    def test_cryptanalytic_factor_requires_curve(self, factor_lib):
        with pytest.raises(ValueError, match="curve required"):
            factor_lib.get_factor("break_prob_1y", start="2026-01-01", end="2026-12-31")
    
    def test_market_factor_requires_symbol(self, factor_lib):
        with pytest.raises(ValueError, match="symbol required"):
            factor_lib.get_factor("returns", start="2026-01-01", end="2026-12-31")


class TestFactorComputation:
    """Integration-style tests for factor computations with mocked DB."""
    
    @pytest.fixture
    def sample_signals_df(self):
        """Sample signals DataFrame for testing."""
        dates = pd.date_range("2026-01-01", periods=10, freq="D", tz="UTC")
        return pd.DataFrame({
            "timestamp": dates,
            "curve": "secp256k1",
            "break_prob_1y": np.linspace(0.1, 0.2, 10),
            "break_prob_5y": np.linspace(0.3, 0.5, 10),
            "expected_constant": np.linspace(1.5, 2.0, 10),
            "confidence": np.linspace(0.7, 0.9, 10),
            "credibility": np.linspace(0.6, 0.8, 10),
            "source_count": [3, 3, 4, 4, 5, 5, 5, 4, 4, 3],
            "evidence_ids": [["e1", "e2"]] * 10,
        })
    
    @pytest.fixture
    def sample_market_df(self):
        """Sample market ticks DataFrame for testing."""
        dates = pd.date_range("2026-01-01", periods=100, freq="h", tz="UTC")
        np.random.seed(42)
        prices = 50000 * np.exp(np.cumsum(np.random.normal(0, 0.01, 100)))
        return pd.DataFrame({
            "timestamp": dates,
            "symbol": "BTC-USD",
            "last": prices,
            "bid": prices * 0.999,
            "ask": prices * 1.001,
            "volume": np.random.uniform(10, 100, 100),
        })
    
    def test_constant_trajectory_computes_bands(self, sample_signals_df):
        """Test that constant_trajectory computes confidence bands."""
        from research_api.factors.cryptanalytic import CryptanalyticFactorLibrary
        
        from sqlalchemy.engine import Engine
        mock_engine = Mock(spec=Engine)
        with patch('research_api.factors.cryptanalytic.create_engine', return_value=mock_engine):
            lib = CryptanalyticFactorLibrary("postgresql://test")
            
            # Mock the SQL query result - constant_trajectory expects expected_constant and confidence columns
            mock_df = sample_signals_df.set_index("timestamp")
            
            with patch('research_api.factors.cryptanalytic.pd.read_sql', return_value=mock_df) as mock_read_sql:
                result = lib._constant_trajectory("secp256k1", 
                                                   pd.Timestamp("2026-01-01", tz="UTC"), 
                                                   pd.Timestamp("2026-01-10", tz="UTC"))
                
                assert "expected_constant" in result.columns
                assert "confidence_lower" in result.columns
                assert "confidence_upper" in result.columns
                assert len(result) == 10
    
    def test_returns_computation(self, sample_market_df):
        """Test returns factor computation."""
        from research_api.factors.market import MarketFactorLibrary
        
        from sqlalchemy.engine import Engine
        mock_engine = Mock(spec=Engine)
        with patch('research_api.factors.market.create_engine', return_value=mock_engine):
            lib = MarketFactorLibrary("postgresql://test")
            
            # The _returns method uses SQL: SELECT timestamp, last as price
            # So we need to return a DataFrame with 'price' column
            mock_df = sample_market_df.rename(columns={"last": "price"}).set_index("timestamp")
            
            with patch('research_api.factors.market.pd.read_sql', return_value=mock_df) as mock_read_sql:
                result = lib._returns("BTC-USD", 
                                       pd.Timestamp("2026-01-01", tz="UTC"), 
                                       pd.Timestamp("2026-01-05", tz="UTC"),
                                       window="1h")
                
                assert isinstance(result, pd.Series)
                assert result.name == "returns"
                assert not result.isna().all()
                sql_arg = str(mock_read_sql.call_args[0][0])
                assert "time_bucket(" in sql_arg

    def test_realized_vol_annualization(self):
        """Test _realized_vol uses sqrt(periods_per_year / window) without inflation."""
        from research_api.factors.market import MarketFactorLibrary

        from sqlalchemy.engine import Engine
        mock_engine = Mock(spec=Engine)
        with patch("research_api.factors.market.create_engine", return_value=mock_engine):
            lib = MarketFactorLibrary("postgresql://test")
            dates = pd.date_range("2026-01-01", periods=288, freq="5min", tz="UTC")
            const_ret = 0.001
            mock_returns = pd.Series([const_ret] * 288, index=dates, name="returns")

            with patch.object(lib, "_returns", return_value=mock_returns):
                rv = lib._realized_vol(
                    "BTC-USD",
                    pd.Timestamp("2026-01-01", tz="UTC"),
                    pd.Timestamp("2026-01-02", tz="UTC"),
                    window=288,
                    freq="5min",
                )
                expected = np.sqrt(288 * const_ret**2) * np.sqrt((288 * 365) / 288)
                assert np.isclose(rv.iloc[-1], expected)

    def test_volatility_uses_1h_and_dynamic_periods(self):
        """Test _volatility defaults to 1h and derives periods_per_year dynamically."""
        from research_api.factors.market import MarketFactorLibrary

        from sqlalchemy.engine import Engine
        mock_engine = Mock(spec=Engine)
        with patch("research_api.factors.market.create_engine", return_value=mock_engine):
            lib = MarketFactorLibrary("postgresql://test")
            dates = pd.date_range("2026-01-01", periods=48, freq="1h", tz="UTC")
            mock_returns = pd.Series(np.linspace(-0.01, 0.01, 48), index=dates, name="returns")

            with patch.object(lib, "_returns", return_value=mock_returns) as mock_ret:
                vol = lib._volatility(
                    "BTC-USD",
                    pd.Timestamp("2026-01-01", tz="UTC"),
                    pd.Timestamp("2026-01-03", tz="UTC"),
                    window=24,
                )
                mock_ret.assert_called_once()
                assert mock_ret.call_args.kwargs["window"] == "1h"
                expected_last = mock_returns.iloc[-24:].std() * np.sqrt(24 * 365)
                assert np.isclose(vol.iloc[-1], expected_last)

    def test_max_drawdown_log_returns(self):
        """Test _max_drawdown uses exp(cumsum) for log returns."""
        from research_api.factors.risk import RiskFactorLibrary

        from sqlalchemy.engine import Engine
        mock_engine = Mock(spec=Engine)
        with patch("research_api.factors.risk.create_engine", return_value=mock_engine):
            lib = RiskFactorLibrary("postgresql://test")
            dates = pd.date_range("2026-01-01", periods=4, freq="D", tz="UTC")
            log_rets = pd.Series([0.0, np.log(1.2), np.log(0.6 / 1.2), np.log(0.9 / 0.6)], index=dates)

            with patch("research_api.factors.market.MarketFactorLibrary.get_factor", return_value=log_rets):
                mdd = lib._max_drawdown(
                    "BTC-USD",
                    pd.Timestamp("2026-01-01", tz="UTC"),
                    pd.Timestamp("2026-01-04", tz="UTC"),
                    window=4,
                )
                # Peak is 1.2, trough is 0.6 => drawdown is (0.6 - 1.2) / 1.2 = -0.5
                assert np.isclose(mdd.iloc[-1], -0.5)

    def test_sortino_downside_deviation(self):
        """Test _sortino uses sqrt(mean(min(excess, 0)^2))."""
        from research_api.factors.risk import RiskFactorLibrary

        from sqlalchemy.engine import Engine
        mock_engine = Mock(spec=Engine)
        with patch("research_api.factors.risk.create_engine", return_value=mock_engine):
            lib = RiskFactorLibrary("postgresql://test")
            dates = pd.date_range("2026-01-01", periods=5, freq="D", tz="UTC")
            rets = pd.Series([0.02, -0.01, 0.03, -0.02, 0.01], index=dates)

            with patch("research_api.factors.market.MarketFactorLibrary.get_factor", return_value=rets):
                sortino = lib._sortino(
                    "BTC-USD",
                    pd.Timestamp("2026-01-01", tz="UTC"),
                    pd.Timestamp("2026-01-05", tz="UTC"),
                    window=5,
                    risk_free=0.0,
                )
                downside_dev = np.sqrt(np.mean(np.minimum(rets.values, 0.0) ** 2))
                expected = rets.mean() / downside_dev * np.sqrt(252)
                assert np.isclose(sortino.iloc[-1], expected)

    def test_unified_factor_library_shares_single_engine(self):
        """Test FactorLibrary owns a single Engine and shares it with sub-libraries."""
        from sqlalchemy.engine import Engine

        mock_engine = Mock(spec=Engine)
        with patch("research_api.factors.unified.create_engine", return_value=mock_engine) as mock_ce:
            lib = FactorLibrary("postgresql://test")
            mock_ce.assert_called_once()
            assert lib.cryptanalytic.engine is mock_engine
            assert lib.market.engine is mock_engine
            assert lib.risk.engine is mock_engine


if __name__ == "__main__":
    pytest.main([__file__, "-v"])