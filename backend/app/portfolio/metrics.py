"""Risk/performance metrics (numpy only).

Conventions: returns are simple daily returns; Sharpe is annualised with excess return over
rf/periods per period (rf is an annual parameter; the organiser's definition is unknown, so we
also report rf=0 where it matters). Max drawdown is reported as a negative number (e.g. -0.083).
"""

from __future__ import annotations

import math

import numpy as np

TD = 252


def sharpe(returns, rf: float = 0.065, periods: int = TD) -> float:
    """Annualised Sharpe ratio of daily returns over the risk-free rate."""
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    if r.size < 2:
        return 0.0
    ex = r - rf / periods
    s = ex.std(ddof=1)
    if not np.isfinite(s) or s < 1e-12:
        return 0.0
    return float(ex.mean() / s * math.sqrt(periods))


def max_drawdown(equity) -> float:
    """Max peak-to-trough decline of an equity/NAV curve (levels, not returns). <= 0."""
    eq = np.asarray(equity, dtype=float)
    eq = eq[np.isfinite(eq)]
    if eq.size < 2:
        return 0.0
    peak = np.maximum.accumulate(eq)
    return float(min(0.0, (eq / peak - 1.0).min()))


def max_drawdown_from_returns(returns) -> float:
    """Largest peak-to-trough fall of the cumulative return path."""
    r = np.asarray(returns, dtype=float)
    return max_drawdown(np.r_[1.0, np.cumprod(1.0 + r)])


def ledoit_wolf(returns) -> tuple[np.ndarray, float]:
    """Ledoit-Wolf shrinkage to a scaled identity. Returns (cov, shrinkage intensity in [0,1])."""
    X = np.asarray(returns, dtype=float)
    X = np.nan_to_num(X)
    T, N = X.shape
    if T < 2:
        return np.eye(N) * 1e-4, 1.0
    X = X - X.mean(0)
    S = X.T @ X / T
    mu = np.trace(S) / N
    F = mu * np.eye(N)
    d2 = float(((S - F) ** 2).sum())
    # b2 = sum_t ||x_t x_t' - S||_F^2 / T^2, vectorised
    sq = (X**2).sum(1)
    b2 = float((sq**2).sum() - 2.0 * np.einsum("ti,ij,tj->", X, S, X) + T * (S**2).sum()) / T**2
    k = min(b2, d2) / d2 if d2 > 0 else 1.0
    k = float(min(max(k, 0.0), 1.0))
    return k * F + (1 - k) * S, k


def ledoit_wolf_cov(returns) -> np.ndarray:
    """Ledoit-Wolf shrunk covariance of daily returns."""
    return ledoit_wolf(returns)[0]


def portfolio_vol(w, cov, periods: int = TD) -> float:
    """Annualised volatility of weights under a daily covariance."""
    w = np.asarray(w, dtype=float)
    return float(math.sqrt(max(w @ cov @ w, 0.0) * periods))


def tracking_error(w, bench, cov, periods: int = TD) -> float:
    """Annualised ex-ante tracking error of stock weights w vs benchmark weights (cash = zero-vol asset)."""
    d = np.asarray(w, dtype=float) - np.asarray(bench, dtype=float)
    return portfolio_vol(d, cov, periods)


def var_4w(w, cov, conf: float = 0.95, horizon: int = 20) -> float:
    """Parametric (normal) 4-week VaR, as a return (negative number, e.g. -0.07)."""
    z = {0.95: 1.6449, 0.99: 2.3263}.get(conf, 1.6449)
    w = np.asarray(w, dtype=float)
    sd = math.sqrt(max(w @ cov @ w, 0.0) * horizon)
    return float(-z * sd)


def hist_var_4w(daily_port_returns, conf: float = 0.95, horizon: int = 20) -> float:
    """Empirical 5th pct of rolling `horizon`-day compounded returns (negative number)."""
    r = np.asarray(daily_port_returns, dtype=float)
    if r.size < horizon + 1:
        return 0.0
    lg = np.log1p(r)
    c = np.r_[0.0, np.cumsum(lg)]
    roll = np.expm1(c[horizon:] - c[:-horizon])
    return float(np.quantile(roll, 1 - conf))


def annualised_return(daily_returns, periods: int = TD) -> float:
    """Compound annual growth rate of daily returns."""
    r = np.asarray(daily_returns, dtype=float)
    if r.size == 0:
        return 0.0
    g = float(np.prod(1.0 + r))
    return float(g ** (periods / r.size) - 1.0) if g > 0 else -1.0


def annualised_vol(daily_returns, periods: int = TD) -> float:
    """Annualised standard deviation of daily returns."""
    r = np.asarray(daily_returns, dtype=float)
    return float(r.std(ddof=1) * math.sqrt(periods)) if r.size > 1 else 0.0
