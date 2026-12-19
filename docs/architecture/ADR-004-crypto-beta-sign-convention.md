# ADR-004: Crypto Beta Sign Convention

## Status
Accepted

## Context
The Portfolio Optimizer and Signal Engine model asset sensitivity to cryptographic break probability shocks (`Δp_break`). Without a standardized sign convention, risk constraints (such as `max_crypto_beta`) and hedging logic can invert exposure signs between services.

## Decision
We define **downside exposure beta** (`β_crypto`) as:

```
β_crypto = −Cov(r, Δp_break) / Var(Δp_break)
```

where `r` is the asset return and `Δp_break` is the change in cryptographic break probability.

Under this convention:
- **Vulnerable crypto assets (e.g., BTC, ETH)** have **`β > 0`** (positive downside exposure: an increase in `p_break` causes negative returns, so `-Cov(r, Δp_break) > 0`). Portfolio exposure to these assets is capped by `max_crypto_beta`.
- **Post-Quantum Cryptography (PQC) tokens** have **`β < 0`** (negative downside exposure / hedge: an increase in `p_break` is associated with positive returns).
- **Stablecoins** have **`β ≈ 0`** (negligible sensitivity to `Δp_break`).

## Consequences
- Consistent sign semantics across `signal-engine`, `portfolio-optimizer`, and `backtest-engine`.
- `max_crypto_beta` acts uniformly as an upper bound on vulnerable crypto exposure.

## References
- [ADR-001: Polyglot Microservices](./ADR-001-polyglot-microservices.md)
