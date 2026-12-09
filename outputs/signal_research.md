# Signal research: real NSE data, walk-forward and purged

Universe: 127 NSE stocks, 2012-01-02 to 2026-12-09. Event: beat the equal-weight average over the next 20 trading days. Every number below is out of sample (expanding-window refit, 20-day purge).

## Price, volume and sector features

Test from 2020-01-01: 85 origins, 10,795 forecasts.

| Model | Brier (lower is better) |
|---|---|
| Constant base rate | 0.2489 |
| Logistic (L2) | 0.2504 |
| Gradient-boosted trees | 0.2502 |

| Feature / model | Mean rank IC | t-stat | Origins |
|---|---|---|---|
| mom12_1 | +0.0141 | +0.57 | 85 |
| mom3 | -0.0204 | -1.02 | 85 |
| rev1w | +0.0292 | +1.61 | 85 |
| vol60 | +0.0190 | +0.75 | 85 |
| d52 | -0.0194 | -0.86 | 85 |
| beta | +0.0386 | +1.28 | 85 |
| volume_surprise | -0.0083 | -0.58 | 85 |
| sector_rel20 | -0.0113 | -0.82 | 85 |
| sector_mom3 | -0.0093 | -0.43 | 85 |
| p_lr | -0.0011 | -0.07 | 85 |
| p_gb | +0.0030 | +0.19 | 85 |

## Adding NSE delivery %

Test from 2024-01-29: 34 origins, 4,318 forecasts.

| Model | Brier (lower is better) |
|---|---|
| Constant base rate | 0.2493 |
| Logistic (L2) | 0.2512 |
| Gradient-boosted trees | 0.2515 |

| Feature / model | Mean rank IC | t-stat | Origins |
|---|---|---|---|
| mom12_1 | -0.0356 | -1.04 | 34 |
| mom3 | -0.0737 | -2.44 | 34 |
| rev1w | +0.0281 | +0.81 | 34 |
| vol60 | -0.0214 | -0.49 | 34 |
| d52 | -0.0220 | -0.81 | 34 |
| beta | +0.0142 | +0.29 | 34 |
| volume_surprise | +0.0307 | +1.45 | 34 |
| sector_rel20 | -0.0125 | -0.58 | 34 |
| sector_mom3 | -0.0573 | -1.46 | 34 |
| deliv_surprise | -0.0299 | -1.35 | 34 |
| p_lr | -0.0139 | -0.57 | 34 |
| p_gb | -0.0129 | -0.50 | 34 |

## Verdict

No single feature clears |t| >= 2 out of sample; the desk keeps forecasts shrunk toward the base rate.
