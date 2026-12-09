"""Price panels for the portfolio track. Everything is sliced to dates <= corpus.as_of (no lookahead)."""

from __future__ import annotations

import numpy as np
import pandas as pd

_CACHE: dict[str, tuple[pd.DataFrame, pd.DataFrame]] = {}


def content_key(df: pd.DataFrame) -> str:
    """Content hash (not id(): ids are reused after garbage collection, which made caches go stale)."""
    h = pd.util.hash_pandas_object(df.reset_index(drop=True), index=False).values
    return f"{len(df)}:{int(h.sum() % (2**61))}:{int(h[:: max(1, len(h) // 97)].sum() % (2**61))}"


def _full_panels(corpus) -> tuple[pd.DataFrame, pd.DataFrame]:
    prices = corpus.raw.prices
    key = content_key(prices)
    hit = _CACHE.get(key)
    if hit is not None:
        return hit
    df = prices[["date", "company", "close", "volume"]].copy()
    df["date"] = df["date"].astype(str).str[:10]
    close = df.pivot_table(index="date", columns="company", values="close", aggfunc="last").sort_index()
    vol = df.pivot_table(index="date", columns="company", values="volume", aggfunc="last").sort_index()
    if len(_CACHE) > 8:
        _CACHE.clear()
    _CACHE[key] = (close, vol)
    return close, vol


def panels(corpus, as_of: str | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(close, volume) wide frames with date index (ISO str), rows <= as_of only."""
    close, vol = _full_panels(corpus)
    t = str(as_of or corpus.as_of)[:10]
    return close.loc[close.index <= t], vol.loc[vol.index <= t]


def returns(close: pd.DataFrame) -> pd.DataFrame:
    return close.pct_change(fill_method=None).iloc[1:]


def universe(corpus, close: pd.DataFrame, min_obs: int = 60) -> list[str]:
    """Companies listed in the corpus that have a recent close and enough history."""
    listed = [c for c in corpus.companies() if c in close.columns]
    if close.empty:
        return []
    recent = close.iloc[-5:]
    out = []
    for c in listed:
        s = close[c]
        if s.notna().sum() >= min_obs + 1 and recent[c].notna().any():
            out.append(c)
    return out


def window_returns(close: pd.DataFrame, names: list[str], n: int = 250) -> np.ndarray:
    """T x N matrix of the last n daily returns (NaN -> 0)."""
    r = returns(close[names]).iloc[-n:]
    return r.fillna(0.0).to_numpy(dtype=float)


def betas(R: np.ndarray) -> np.ndarray:
    """Beta of each column vs the equal-weight market of all columns."""
    if R.shape[0] < 2:
        return np.ones(R.shape[1])
    m = R.mean(axis=1)
    vm = m.var(ddof=1)
    if vm <= 0:
        return np.ones(R.shape[1])
    mc = m - m.mean()
    return ((R - R.mean(0)) * mc[:, None]).sum(0) / (len(m) - 1) / vm
