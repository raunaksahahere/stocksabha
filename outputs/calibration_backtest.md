### Walk-forward backtest (as of 2026-12-09, horizon 20 trading days)

- Non-overlapping origins: **39**, forecasts scored: **2067**
- Brier, model (lam=0.5): **0.2491** | constant base rate: **0.2491** | always 50%: **0.2500**
- Brier skill vs 50%: 0.0036; 90% date-block bootstrap CI of (model - constant) Brier: [-0.0000, +0.0000]
- Mean per-date rank IC: -0.011 (t = -0.32)
- Historical share of names beating the equal-weight index: 0.466
- Signal weight lam chosen from this backtest: **0.0** (rule: 0.5; 0.3 if IC t < 1; 0 if model Brier >= constant-base Brier); Brier at that lam: 0.2491

| p bin | n | mean p | observed frequency |
|---|---|---|---|
| 0.00-0.44 | 0 | n/a | n/a |
| 0.44-0.48 | 954 | 0.471 | 0.470 |
| 0.48-0.52 | 1113 | 0.482 | 0.464 |
| 0.52-0.56 | 0 | n/a | n/a |
| 0.56-1.00 | 0 | n/a | n/a |

**Caveats**

- Real public price history (about 4 years, 53 large caps): a small sample, so treat every number as noisy.
- The sealed evaluation window will differ from this in-sample history.
- Brier standard error is about 0.01 at this sample size, larger than any plausible edge (0.001-0.004).
- Text tilts from news/filings are NOT backtested (no time-stamped text history); they are capped at +/-0.20 logit.
- The 90% bootstrap interval for (model - constant base rate) Brier includes 0: no demonstrated edge.

_Educational research, not investment advice. Paper trading only._
