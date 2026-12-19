# Signal Interpretation Guide

## Overview

The platform generates **cryptanalytic break probability signals** for secp256k1 and P-256 curves. These signals quantify the probability that a practical attack on the Elliptic Curve Discrete Logarithm Problem (ECDLP) will be discovered within a given time horizon.

## Signal Structure

Each signal contains:

| Field | Type | Description |
|-------|------|-------------|
| `signalId` | UUID | Unique identifier |
| `curve` | Enum | `secp256k1` or `P-256` |
| `breakProb1y` | Float [0,1] | 1-year break probability |
| `breakProb5y` | Float [0,1] | 5-year break probability |
| `expectedConstant` | Float | Algorithmic constant `c` in L[1/2, c] |
| `confidence` | Float [0,1] | Overall signal confidence |
| `evidenceIds` | String[] | Source evidence identifiers |
| `modelVersion` | String | Model version (e.g., `heuristic-v1`, `bayesian-v2`) |
| `timestamp` | DateTime | Signal generation time |

## Understanding Break Probability

### The L-Notation

ECDLP complexity is expressed in **L-notation**: L[α, c] = exp((c + o(1)) · (ln p)^α · (ln ln p)^(1-α))

- **secp256k1 / P-256**: Field size p ≈ 2²⁵⁶
- **Current best**: L[1/2, c] with c ≈ 2.0 (Pollard's rho with optimizations)
- **Breakthrough**: c < 1.5 would be significant; c ≤ 1.0 would be catastrophic

### Break Probability Calculation

```
breakProb1y = P(∃ attack with c ≤ c_threshold within 1 year | evidence)
breakProb5y = P(∃ attack with c ≤ c_threshold within 5 years | evidence)
```

Where `c_threshold` is the constant at which the attack becomes practical given current/future compute.

### Interpretation Scale

| breakProb1y | Risk Level | Action |
|-------------|------------|--------|
| < 0.01 | Negligible | Monitor |
| 0.01 - 0.05 | Low | Increase monitoring |
| 0.05 - 0.15 | Medium | Consider hedging |
| 0.15 - 0.30 | High | Active hedging, reduce exposure |
| > 0.30 | Critical | Emergency migration, max hedging |

## Signal Components

### Expected Constant (`expectedConstant`)

The estimated algorithmic constant `c` based on current evidence.

- **c ≥ 2.0**: No improvement over Pollard's rho
- **1.5 ≤ c < 2.0**: Moderate improvement (sieve optimizations, parallelization)
- **1.0 ≤ c < 1.5**: Major breakthrough (new algorithmic approach)
- **c < 1.0**: Catastrophic (sub-exponential or polynomial)

### Confidence (`confidence`)

Weighted combination of:
- **Source credibility**: Peer-reviewed > preprint > blog > social media
- **Evidence diversity**: Multiple independent sources increase confidence
- **Reproducibility**: Code/artifacts available for verification
- **Author reputation**: Known cryptanalysts vs. unknown

### Evidence IDs (`evidenceIds`)

References to source documents:
- `arxiv:2026.XXXXX` - arXiv preprints
- `eprint:2026/XXX` - IACR ePrint Archive
- `nist:SP-800-XXX` - NIST publications
- `github:user/repo#commit` - GitHub repositories
- `twitter:user/status/ID` - Twitter/X posts

## Signal Generation Methodology

### 1. Heuristic Scoring

Each event is scored on multiple dimensions:

| Dimension | Weight | Description |
|-----------|--------|-------------|
| Novelty | 0.25 | New technique vs. incremental improvement |
| Generality | 0.20 | Applies to all curves or curve-specific |
| Practicality | 0.20 | Theoretical vs. implementable |
| Verification | 0.15 | Reproducible with code/artifacts |
| Venue | 0.10 | Peer-reviewed > preprint > blog > social |
| Author Reputation | 0.10 | Track record in cryptanalysis |

Score ∈ [0, 1] per dimension → weighted sum → heuristic score

### 2. Bayesian Updating

Prior: Beta(α=2, β=8) reflecting low base rate of breakthroughs

Likelihood: Based on heuristic score and source credibility

Posterior: Beta(α', β') → break probability = α' / (α' + β')

### 3. Credibility-Weighted Aggregation

Multiple events for same curve are combined:

```
combined_score = Σ(credibility_i × score_i) / Σ(credibility_i)
```

Where `credibility_i` incorporates source type, author reputation, verification status.

## Using Signals for Trading

### Signal-to-Position Mapping

| Signal State | Position Action |
|--------------|-----------------|
| breakProb1y < 0.05, confidence > 0.7 | Long crypto, short hedge |
| breakProb1y 0.05-0.15 | Neutral, monitor |
| breakProb1y 0.15-0.30, confidence > 0.6 | Reduce long, increase hedge |
| breakProb1y > 0.30, confidence > 0.5 | Flat/short, max hedge |

### Example Strategy: Event-Driven Momentum

1. **Entry**: breakProb1y crosses above 0.10 with confidence > 0.65
2. **Position**: Short BTC/ETH futures, long put spreads
3. **Holding**: 5 trading days or until signal reverts
4. **Exit**: breakProb1y falls below 0.08 or confidence < 0.5

See [Backtest Methodology](./backtest-methodology.md) for full strategy details.

## Risk Factors

### Cryptographic Beta

Measures asset sensitivity to break probability changes:

```
crypto_beta = Cov(asset_returns, ΔbreakProb) / Var(ΔbreakProb)
```

- **High beta (>1.0)**: Asset crashes when break prob rises (BTC, ETH)
- **Low beta (<0.3)**: Asset resilient (QRL, stablecoins)
- **Negative beta**: Asset benefits from break prob rise (post-quantum tokens)

### Tail Risk

Break events are **fat-tailed**:
- Low probability but catastrophic impact
- Traditional VaR underestimates risk
- Use CVaR (Expected Shortfall) and stress testing

## Monitoring Dashboard

Key metrics to watch:

1. **Signal Trend**: breakProb1y over time (7d, 30d, 90d)
2. **Evidence Flow**: New events per source per day
3. **Model Stability**: Signal variance across model versions
4. **Cross-Curve Correlation**: secp256k1 vs P-256 signals

## Alerting

Configure alerts for:

- `breakProb1y > 0.2 AND confidence > 0.7` → High severity
- `breakProb5y > 0.5` → Medium severity
- `evidenceCount increase > 3 in 24h` → Info (increased research activity)
- `modelVersion change` → Info (model update)

## FAQ

### Q: How often are signals updated?
A: Near real-time. Ingestion runs every 15 min; signal engine processes within 5 min of new event. Typical latency: <5 min from publication to signal update.

### Q: Can I trust a single high-probability signal?
A: No. Always check:
- Multiple independent sources
- Confidence score
- Evidence quality (peer-reviewed vs. preprint)
- Model version (newer models may have different calibration)

### Q: What if signals conflict between curves?
A: secp256k1 and P-256 may have different signals. This is expected - attacks may be curve-specific. Monitor both.

### Q: How do I handle false positives?
A: The platform's Bayesian framework naturally downweights unverified claims. Use confidence threshold (e.g., >0.7) and require multiple sources before acting.

### Q: Can I backtest my own strategy?
A: Yes. Use the Research API with factor library, or submit custom backtest via API with your parameters.

## References

- [Original ECDLP Paper](https://iacr.org/archive/eurocrypt2000/18070341.pdf)
- [Pollard's Rho](https://en.wikipedia.org/wiki/Pollard%27s_rho_algorithm_for_logarithms)
- [L-Notation](https://en.wikipedia.org/wiki/L-notation)
- [Bayesian Updating for Rare Events](https://arxiv.org/abs/stat/0406021)
- [Cryptographic Agility](https://csrc.nist.gov/projects/cryptographic-agility)