"""Sector map: dataset sectors if present, else correlation clusters of market-residual returns.

Inferred clusters are labelled "Inferred cluster k" and are never presented as official sectors.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from app.portfolio._data import panels, returns, universe

UNCLASSIFIED = "Unclassified"
RATE_SENSITIVE = {
    "financials",
    "banks",
    "bank",
    "nbfc",
    "realty",
    "real estate",
    "autos",
    "auto",
    "automobile",
    "housing finance",
    "capital goods",
    "infrastructure",
    "construction",
}
DEFENSIVE = {"it", "pharma", "healthcare", "fmcg", "consumer staples", "technology", "software"}

_CACHE: dict[tuple, tuple[dict[str, str], bool]] = {}


def _given(corpus) -> dict[str, str]:
    df = corpus.raw.companies
    if df is None or "sector" not in getattr(df, "columns", []):
        return {}
    out = {}
    for _, r in df.iterrows():
        s = r.get("sector", "")
        s = "" if (s is None or (isinstance(s, float) and np.isnan(s))) else str(s).strip()
        out[str(r["company"])] = s
    return out


def _average_linkage(D: np.ndarray, k: int) -> list[list[int]]:
    """Agglomerative clustering (average linkage) in numpy; deterministic."""
    n = D.shape[0]
    clusters = [[i] for i in range(n)]
    # cluster distance matrix
    C = D.copy().astype(float)
    np.fill_diagonal(C, np.inf)
    sizes = np.ones(n)
    active = list(range(n))
    while len(active) > k:
        sub = C[np.ix_(active, active)]
        idx = int(np.argmin(sub))
        a, b = active[idx // len(active)], active[idx % len(active)]
        if a > b:
            a, b = b, a
        # merge b into a: average linkage update
        for j in active:
            if j in (a, b):
                continue
            d = (C[a, j] * sizes[a] + C[b, j] * sizes[b]) / (sizes[a] + sizes[b])
            C[a, j] = C[j, a] = d
        sizes[a] += sizes[b]
        clusters[a] = clusters[a] + clusters[b]
        clusters[b] = []
        active.remove(b)
    return [clusters[i] for i in active]


def infer_clusters(corpus, names: list[str] | None = None, as_of: str | None = None, window: int = 250) -> dict[str, str]:
    """Return-correlation clusters standing in for sectors when the dataset has none."""
    close, _ = panels(corpus, as_of)
    names = names or universe(corpus, close, min_obs=20)
    if not names:
        return {}
    R = returns(close[names]).iloc[-window:].fillna(0.0).to_numpy(float)
    n = len(names)
    if n < 6 or R.shape[0] < 20:
        return dict.fromkeys(names, "Inferred cluster 1")
    resid = R - R.mean(axis=1, keepdims=True)  # remove equal-weight market factor
    sd = resid.std(0)
    sd[sd < 1e-12] = 1.0
    Z = (resid - resid.mean(0)) / sd
    corr = np.clip(Z.T @ Z / len(Z), -1, 1)
    D = np.sqrt(np.maximum(0.5 * (1 - corr), 0.0))
    k = int(np.clip(round(n / 7), 4, 8))
    k = min(k, max(1, n // 3))
    groups = _average_linkage(D, k)
    # fold clusters smaller than 3 into their nearest larger cluster
    changed = True
    while changed and len(groups) > 1:
        changed = False
        groups.sort(key=len)
        if len(groups[0]) < 3:
            small = groups.pop(0)
            dist = [D[np.ix_(small, g)].mean() for g in groups]
            groups[int(np.argmin(dist))] += small
            changed = True
    groups.sort(key=lambda g: (-len(g), min(g)))
    out = {}
    for j, g in enumerate(groups, start=1):
        for i in g:
            out[names[i]] = f"Inferred cluster {j}"
    return out


def sector_map(corpus, as_of: str | None = None) -> tuple[dict[str, str], bool]:
    """(company -> sector, inferred?) If <80% of companies carry a sector, infer clusters for all."""
    t = str(as_of or corpus.as_of)[:10]
    from app.portfolio._data import content_key

    comp = corpus.raw.companies
    key = (content_key(corpus.raw.prices), content_key(comp.astype(str)) if comp is not None else "", t)
    if key in _CACHE:
        return _CACHE[key]
    given = _given(corpus)
    companies = corpus.companies()
    have = [c for c in companies if given.get(c)]
    if companies and len(have) >= 0.8 * len(companies):
        res = ({c: (given.get(c) or UNCLASSIFIED) for c in companies}, False)
    else:
        inferred = infer_clusters(corpus, as_of=t)
        res = ({c: inferred.get(c, UNCLASSIFIED) for c in companies}, True)
    if len(_CACHE) > 64:
        _CACHE.clear()
    _CACHE[key] = res
    return res


def is_rate_sensitive(sector: str) -> bool:
    """Whether a sector usually moves with interest rates."""
    return sector.strip().lower() in RATE_SENSITIVE


def is_defensive(sector: str) -> bool:
    """Whether a sector is usually defensive."""
    return sector.strip().lower() in DEFENSIVE


def high_beta_cluster(smap: dict[str, str], beta: dict[str, float]) -> str:
    """Sector/cluster with the highest average beta (rate-sensitivity proxy when sectors are inferred)."""
    by: dict[str, list[float]] = {}
    for c, s in smap.items():
        if c in beta:
            by.setdefault(s, []).append(beta[c])
    if not by:
        return ""
    return max(sorted(by), key=lambda s: float(np.mean(by[s])))


def sector_frame(smap: dict[str, str]) -> pd.Series:
    """The sector map as a Series."""
    return pd.Series(smap, name="sector")
