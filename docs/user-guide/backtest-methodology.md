# Backtest Methodology

## Overview

The platform provides **point-in-time backtesting** with strict lookahead bias prevention for three core strategies. All backtests enforce temporal ordering: at each timestamp `t`, only data available at or before `t` is used for signal generation, position sizing, and risk management.

## Core Strategies

### 1. Event-Driven Momentum (EDM)

**Thesis**: Cryptanalytic breakthroughs create short-term momentum in crypto assets before market fully prices the risk.

**Logic**:
1. Monitor `breakProb1y` for secp256k1
2. When `breakProb1y` crosses threshold `θ` with confidence > `κ`:
   - Short BTC/ETH futures
   - Long put spreads (OTM puts)
3. Hold for `H` days or until signal reverts below `θ/2`
4. Position size: `min(max_position, capital × signal_strength)`

**Parameters**:
| Parameter | Default | Range | Description |
|-----------|---------|-------|-------------|
| `signalThreshold` | 0.15 | [0.05, 0.30] | breakProb1y entry threshold |
| `confidenceThreshold` | 0.65 | [0.5, 0.9] | Minimum confidence |
| `holdingPeriodDays` | 5 | [1, 20] | Max holding period |
| `maxPositionSize` | 0.10 | [0.02, 0.25] | Max capital per trade |
| `reversionThreshold` | 0.5 | [0.3, 0.8] | Exit when signal < entry × this |

**Point-in-Time Enforcement**:
- Signal at `t` uses only events with `published_at ≤ t`
- No future events, no revised signals
- Position sizing uses mark-to-market at `t`

### 2. Migration Arbitrage (MA)

**Thesis**: Capital rotates from vulnerable curves (secp256k1) to quantum-resistant alternatives (QRL, post-quantum tokens) before break.

**Logic**:
1. Track `breakProb1y` for secp256k1 and P-256
2. Track `crypto_beta` for each asset (sensitivity to break prob)
3. When secp256k1 breakProb1y > P-256 breakProb1y + `δ`:
   - Short high-beta assets (BTC, ETH)
   - Long low/negative-beta assets (QRL, stablecoins)
4. Rebalance weekly based on updated betas

**Parameters**:
| Parameter | Default | Range | Description |
|-----------|---------|-------|-------------|
| `betaSpreadThreshold` | 0.5 | [0.2, 1.0] | Min beta difference for trade |
| `rebalanceFrequencyDays` | 7 | [1, 30] | Portfolio rebalance interval |
| `maxGrossExposure` | 1.5 | [1.0, 2.0] | Max gross leverage |
| `minBetaForShort` | 0.8 | [0.5, 1.2] | Min beta to short |

**Point-in-Time Enforcement**:
- Betas estimated using rolling 60-day window ending at `t-1`
- Only historical returns and signals available at `t`
- No forward-looking beta estimates

### 3. Tail Hedging (TH)

**Thesis**: Cryptographic break events are low-probability, high-impact. Systematic tail hedging improves risk-adjusted returns.

**Logic**:
1. Maintain permanent hedge portfolio:
   - Long put spreads on BTC/ETH (5-10% OTM)
   - Long variance swaps (volatility hedge)
   - Long digital break options (direct break bet)
2. Hedge ratio determined by portfolio `crypto_beta` and CVaR budget
3. Roll hedges at expiry, adjust notional based on signal changes

**Parameters**:
| Parameter | Default | Range | Description |
|-----------|---------|-------|-------------|
| `hedgeBudgetPct` | 0.05 | [0.02, 0.15] | Max % of capital for hedging |
| `putSpreadWidth` | 0.10 | [0.05, 0.20] | Put spread width as % of spot |
| `varSwapTenor` | 0.25 | [0.1, 1.0] | Variance swap tenor (years) |
| `digitalOptionNotional` | 0.5 | [0.2, 1.0] | Digital option notional as % of hedge budget |
| `rollDaysBeforeExpiry` | 14 | [7, 30] | Days before expiry to roll |

**Point-in-Time Enforcement**:
- Hedge pricing uses market data at `t`
- Break probability for digital options uses signal at `t`
- No future volatility or break prob in pricing

## Point-in-Time (PIT) Framework

### Design Principles

1. **No Lookahead**: At simulation time `t`, only data with timestamp `≤ t` is accessible
2. **Immutable History**: Once a signal/price is recorded, it never changes
3. **Explicit As-Of**: Every query specifies `as_of` timestamp
4. **Reproducibility**: Same inputs + same code = same outputs

### Implementation

```python
# BacktestEngine enforces PIT via:
class PointInTimeData:
    def get_signals(self, curve: str, as_of: pd.Timestamp) -> pd.DataFrame:
        """Only signals with timestamp <= as_of"""
        return self.signals[
            (self.signals.curve == curve) &
            (self.signals.timestamp <= as_of)
        ]
    
    def get_market_data(self, symbol: str, as_of: pd.Timestamp) -> pd.DataFrame:
        """Only ticks with timestamp <= as_of"""
        return self.market_data[
            (self.market_data.symbol == symbol) &
            (self.market_data.timestamp <= as_of)
        ]
    
    def get_factor(self, name: str, as_of: pd.Timestamp, **kwargs) -> pd.Series:
        """Factor computed only from data <= as_of"""
        # Factor library internally enforces PIT
```

### Violation Detection

The framework raises `LookaheadBiasError` if:
- Strategy accesses data with timestamp > current simulation time
- Factor computation uses future data
- Signal used for decision at `t` was generated after `t`

```python
class LookaheadBiasError(Exception):
    """Raised when strategy accesses future data"""
    pass

# Example violation:
# strategy.on_data(t) calls get_signals(as_of=t + 1 day)  # ERROR
```

## Walk-Forward Validation

### Methodology

1. **Expanding Window**: Train on `[t₀, tᵢ]`, test on `[tᵢ, tᵢ₊₁]`
2. **Rolling Window**: Train on `[tᵢ₋ₖ, tᵢ]`, test on `[tᵢ, tᵢ₊₁]`
3. **Purged K-Fold**: Gap between train/test to prevent leakage

### Configuration

```python
backtest_config = {
    "train_window_days": 252,      # 1 year training
    "test_window_days": 63,        # 1 quarter testing
    "step_days": 21,               # Monthly step
    "purge_days": 5,               # Gap to prevent leakage
    "min_train_samples": 100,      # Minimum for model fitting
}
```

### Metrics per Fold

Each fold produces:
- Sharpe, Sortino, Calmar ratios
- Max drawdown, tail ratio
- Hit rate, profit factor
- Turnover, transaction costs

## Performance Metrics

### Return Metrics
| Metric | Formula | Description |
|--------|---------|-------------|
| Total Return | (V_T - V_0) / V_0 | Cumulative P&L |
| Annualized Return | (1 + Total)^(252/T) - 1 | Yearly rate |
| Volatility | std(daily_returns) × √252 | Annualized std |

### Risk-Adjusted Metrics
| Metric | Formula | Description |
|--------|---------|-------------|
| Sharpe | (μ - r_f) / σ | Risk-adjusted return |
| Sortino | (μ - r_f) / σ_downside | Downside risk only |
| Calmar | Annualized / MaxDD | Return per max drawdown |
| Omega | E[max(R,0)] / E[max(-R,0)] | Gain/loss ratio |

### Tail Metrics
| Metric | Formula | Description |
|--------|---------|-------------|
| Max Drawdown | max_{t≤T} (peak_t - V_t) / peak_t | Worst peak-to-trough |
| CVaR 95% | E[R | R ≤ VaR_95%] | Expected shortfall |
| Tail Ratio | P95 / |P05| | Right/left tail |

### Execution Metrics
| Metric | Description |
|--------|-------------|
| Trades | Total round trips |
| Win Rate | % profitable trades |
| Profit Factor | Gross profit / gross loss |
| Avg Holding Period | Mean days per trade |
| Turnover | Annual portfolio turnover |

## Transaction Costs

### Model

```python
# Per-trade cost
cost = commission + slippage + spread

# Default assumptions
commission_bps = 2.0      # 2 bps per side
slippage_bps = 5.0        # 5 bps per side (market impact)
spread_bps = 3.0          # 3 bps (bid-ask)
total_cost_bps = 20.0     # Round trip
```

### Impact on Strategies

- EDM: High turnover → costs critical
- MA: Weekly rebalance → moderate costs
- TH: Rolling hedges → costs in hedge budget

## Distributed Backtesting (Ray)

### Architecture

```
Driver (BacktestEngine)
    │
    ├──▶ Worker 1: Fold 1 (train: 0-252, test: 252-315)
    ├──▶ Worker 2: Fold 2 (train: 21-273, test: 273-336)
    ├──▶ Worker 3: Fold 3 (train: 42-294, test: 294-357)
    └──▶ Worker N: Fold N...
```

### Sharding

- Each worker gets independent data copy (PIT enforced per worker)
- Results aggregated by driver
- Fault tolerance: failed folds retried

### Configuration

```python
ray.init(num_cpus=8, object_store_memory=4_000_000_000)

backtest_engine = BacktestEngine(
    data_source=pit_data,
    ray_config={
        "num_workers": 8,
        "resources_per_worker": {"CPU": 1, "memory": 2_000_000_000},
        "max_retries": 2,
    }
)
```

## Running Backtests

### Via API

```bash
# Submit backtest
curl -X POST https://api.crypto-risk.example.com/graphql \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "query": "mutation { runBacktest(input: { strategyId: \"EventDrivenMomentum\", startDate: \"2026-01-01\", endDate: \"2026-12-31\", initialCapital: 1000000, parameters: { signalThreshold: 0.15, holdingPeriodDays: 5 } }) { jobId } }"
  }'

# Poll results
curl -X POST https://api.crypto-risk.example.com/graphql \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"query": "{ backtestResults(strategyId: \"EventDrivenMomentum\") { sharpeRatio maxDrawdown totalReturn trades equityCurve } }"}'
```

### Via Research API (Jupyter)

```python
from research_api import FactorLibrary, DataAccessLayer

# Load PIT data
dal = DataAccessLayer(db_url=os.environ["DATABASE_URL"])
pit_data = dal.get_pit_data("2026-01-01", "2026-12-31")

# Run custom backtest
from backtest_engine import BacktestEngine, EventDrivenMomentum

engine = BacktestEngine(pit_data)
strategy = EventDrivenMomentum(
    signal_threshold=0.15,
    holding_period_days=5,
    max_position_size=0.10
)

results = engine.run(strategy, "2026-01-01", "2026-12-31")
print(f"Sharpe: {results.sharpe_ratio:.2f}")
print(f"Max DD: {results.max_drawdown:.2%}")
results.equity_curve.plot()
```

## Best Practices

1. **Always use PIT data**: Never use `signals` table directly without `as_of`
2. **Set realistic costs**: Include commission, slippage, spread
3. **Walk-forward only**: Never optimize on full history
4. **Purge gaps**: Prevent leakage between train/test
5. **Report all folds**: Not just best fold
6. **Test parameter stability**: Small changes shouldn't flip results
7. **Out-of-sample validation**: Reserve final 20% for final test

## Common Pitfalls

| Pitfall | Detection | Fix |
|---------|-----------|-----|
| Using revised signals | PIT check fails | Use `as_of` timestamp |
| Future beta estimates | Beta at t uses returns at t+1 | Rolling window ending at t-1 |
| Optimizing on test set | Single backtest, no walk-forward | Use walk-forward framework |
| Ignoring costs | High Sharpe, low net | Add transaction cost model |
| Survivorship bias | Assets added mid-backtest | Use point-in-time universe |

## References

- [Preventing Lookahead Bias](https://www.quantstart.com/articles/preventing-lookahead-bias-in-backtesting/)
- [Walk-Forward Analysis](https://www.investopedia.com/terms/w/walk-forward-testing.asp)
- [Purged Cross-Validation](https://arxiv.org/abs/1803.01883)
- [Bayesian Backtesting](https://arxiv.org/abs/1906.09558)