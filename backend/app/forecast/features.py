"""As-of-safe feature panels for the 20-day "beats the equal-weight index" forecast.

Everything here is built from `corpus.raw.prices` rows with date <= corpus.as_of and
`corpus.raw.results` rows whose publish date (period_end + 20 calendar days, the same
rule the corpus uses for result documents) is <= corpus.as_of. Rolling windows only
look backwards; forward labels are NaN wherever t+H is beyond as_of. So nothing
after T can leak into a feature, a label or a calibration fit.
"""

from __future__ import annotations

import hashlib
import warnings
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from app.core.config import Config

# prior signs for the composite S. 0 => reported but not in S.
FEATURE_SIGNS: dict[str, int] = {
    "mom3": +1,  # 3-month momentum skipping the last week
    "rev1w": +1,  # 1-week reversal (last week's losers tend to bounce)
    "vol60": -1,  # high-vol names beat the EW mean less often (mechanical skew effect)
    "d52": +1,  # closeness to 52-week high
    "eg": +1,  # PAT growth year on year (earnings-surprise proxy)
    "cfo_pat": +1,  # cash conversion (earnings quality)
    "beta": 0,  # weak/unstable prior: reported only
    "voltr": 0,  # volume trend: sign ambiguous, reported only
}
MIN_CS = 5  # minimum names per date for a cross-sectional z-score
WEIGHT_OVERRIDE: dict[str, float] | None = None  # set by scripts/learn_priors.py for out-of-sample tests


def composite_weights(keys: list[str]) -> dict[str, float]:
    """Weights for the composite S. Default: research priors (+1/-1). If real-market priors are
    available (forecast/priors.py), price-feature weights come from them, and fundamentals keep
    their prior sign scaled to the average learned weight magnitude."""
    from app.forecast.priors import load_priors

    pri = load_priors() or {}
    # learned weights are used only if they beat the base rate out-of-sample (lam_prior > 0)
    learned = WEIGHT_OVERRIDE if WEIGHT_OVERRIDE is not None else (pri.get("weights") if pri.get("lam_prior", 0) > 0 else None)
    if not learned:
        return {k: float(FEATURE_SIGNS.get(k, 0)) for k in keys}
    mag = float(np.mean([abs(v) for v in learned.values()])) if learned else 1.0
    return {k: float(learned[k]) if k in learned else float(FEATURE_SIGNS.get(k, 0)) * mag for k in keys}


PUBLISH_LAG_DAYS = 20


def result_publish_date(period_end) -> pd.Timestamp:
    """Date a quarterly result is assumed public: period end plus the publication lag."""
    return pd.Timestamp(period_end) + pd.Timedelta(days=PUBLISH_LAG_DAYS)


def published_results(corpus) -> pd.DataFrame:
    """Results rows already public at as_of, sorted, with a `pub` column."""
    res = corpus.raw.results
    if res is None or len(res) == 0 or "period_end" not in res.columns:
        return pd.DataFrame(columns=["company", "period_end", "pub"])
    res = res.copy()
    res["pub"] = res["period_end"].map(lambda d: result_publish_date(d).date().isoformat())
    res = res[res["pub"] <= corpus.as_of]
    return res.sort_values(["company", "period_end"]).reset_index(drop=True)


def cs_z(df: pd.DataFrame) -> pd.DataFrame:
    """Cross-sectional z-score per date, winsorised at +/-3; NaN where too few names."""
    mu = df.mean(axis=1)
    sd = df.std(axis=1).replace(0, np.nan)
    z = df.sub(mu, axis=0).div(sd, axis=0).clip(-3, 3)
    enough = df.notna().sum(axis=1) >= MIN_CS
    return z.where(enough, axis=0)


@dataclass
class Panels:
    """Aligned date-by-company price, return and feature panels for one as-of date."""

    as_of: str
    horizon: int
    px: pd.DataFrame  # date x company close
    ret: pd.DataFrame
    idx: pd.Series  # equal-weight index level
    idx_ret: pd.Series
    raw: dict[str, pd.DataFrame] = field(default_factory=dict)
    z: dict[str, pd.DataFrame] = field(default_factory=dict)
    S: pd.DataFrame | None = None  # composite, re-standardised per date
    fwd: pd.DataFrame | None = None  # forward H-day return minus index forward return
    Y: pd.DataFrame | None = None  # 1[fwd > 0], NaN when unknown
    fingerprint: str = ""


def _prices_asof(corpus) -> pd.DataFrame:
    p = corpus.raw.prices
    p = p[p["date"].astype(str) <= corpus.as_of]
    return p


def fingerprint(corpus, cfg: Config) -> str:
    """Hash of the prices, results and priors visible at as_of, used as a cache key."""
    p = _prices_asof(corpus)
    r = published_results(corpus)
    h = hashlib.sha256()
    from app.forecast.priors import load_priors

    h.update(
        f"{corpus.as_of}|{cfg.forecast.horizon_days}|{cfg.forecast.lam}|{cfg.forecast.prob_floor}|{cfg.forecast.prob_cap}".encode()
    )
    h.update(repr((WEIGHT_OVERRIDE, (load_priors() or {}).get("weights"))).encode())
    h.update(pd.util.hash_pandas_object(p.reset_index(drop=True), index=False).values.tobytes())
    if len(r):
        h.update(pd.util.hash_pandas_object(r.drop(columns=["pub"]).reset_index(drop=True), index=False).values.tobytes())
    return h.hexdigest()[:16]


def _fundamental_panels(corpus, dates: pd.Index, cols: list[str]) -> dict[str, pd.DataFrame]:
    res = published_results(corpus)
    out: dict[str, pd.DataFrame] = {}
    if len(res) == 0 or "pat" not in res.columns:
        return out
    rows = []
    for c, g in res.groupby("company", sort=False):
        g = g.sort_values("period_end")
        pat = g["pat"].astype(float)
        lag4 = pat.shift(4)
        eg = np.where(lag4.abs() > 1e-9, pat / lag4 - 1, np.nan)
        if "cfo" in g.columns:
            cfo_ttm = g["cfo"].astype(float).rolling(4, min_periods=2).sum()
            pat_ttm = pat.rolling(4, min_periods=2).sum()
            cp = np.where(pat_ttm > 1e-9, cfo_ttm / pat_ttm, np.nan)
        else:
            cp = np.full(len(g), np.nan)
        for pub, e, q in zip(g["pub"], eg, cp):
            rows.append((pub, c, e, q))
    df = pd.DataFrame(rows, columns=["pub", "company", "eg", "cfo_pat"])
    for k in ("eg", "cfo_pat"):
        wide = df.pivot_table(index="pub", columns="company", values=k, aggfunc="last")
        all_idx = wide.index.union(dates).sort_values()
        wide = wide.reindex(all_idx).ffill().reindex(dates).reindex(columns=cols)
        out[k] = wide.astype(float)
    return out


def build_panels(corpus, cfg: Config) -> Panels:
    """Price, return, feature and label panels using only data published by as_of."""
    H = cfg.forecast.horizon_days
    p = _prices_asof(corpus)
    cols = [c for c in corpus.companies() if c in set(p["company"])]
    px = p.pivot_table(index="date", columns="company", values="close", aggfunc="last").sort_index().reindex(columns=cols)
    px.index = px.index.astype(str)
    vol = (
        p.pivot_table(index="date", columns="company", values="volume", aggfunc="last").sort_index().reindex(columns=cols)
        if "volume" in p.columns
        else None
    )
    ret = px.pct_change(fill_method=None)
    idx_ret = ret.mean(axis=1).fillna(0.0)
    idx = (1 + idx_ret).cumprod()

    raw: dict[str, pd.DataFrame] = {}
    raw["mom3"] = px.shift(5) / px.shift(68) - 1
    raw["rev1w"] = -(px / px.shift(5) - 1)
    raw["vol60"] = ret.rolling(60, min_periods=40).std() * np.sqrt(252)
    var = idx_ret.rolling(120, min_periods=60).var()
    raw["beta"] = ret.rolling(120, min_periods=60).cov(idx_ret).div(var, axis=0)
    raw["d52"] = px / px.rolling(252, min_periods=60).max() - 1
    if vol is not None:
        vol.index = vol.index.astype(str)
        v = vol.astype(float).replace(0, np.nan)
        raw["voltr"] = np.log(v.rolling(20, min_periods=10).mean() / v.rolling(120, min_periods=60).mean())
    raw.update(_fundamental_panels(corpus, px.index, cols))

    z = {k: cs_z(v) for k, v in raw.items()}
    weights = composite_weights(list(z))
    signed = [weights[k] * z[k] for k in z if weights.get(k, 0) != 0]
    if signed:
        stack = np.stack([s.values for s in signed])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            m = np.nanmean(stack, axis=0)
        S = cs_z(pd.DataFrame(m, index=px.index, columns=cols))
    else:
        S = pd.DataFrame(np.nan, index=px.index, columns=cols)

    fwd = px.shift(-H) / px - 1
    fwd = fwd.sub(idx.shift(-H) / idx - 1, axis=0)
    Y = (fwd > 0).astype(float).where(fwd.notna())
    return Panels(
        as_of=corpus.as_of,
        horizon=H,
        px=px,
        ret=ret,
        idx=idx,
        idx_ret=idx_ret,
        raw=raw,
        z=z,
        S=S,
        fwd=fwd,
        Y=Y,
        fingerprint=fingerprint(corpus, cfg),
    )


_CACHE: dict[str, Panels] = {}


def get_panels(corpus, cfg: Config) -> Panels:
    """Panels for the current corpus, cached by fingerprint."""
    fp = fingerprint(corpus, cfg)
    if fp not in _CACHE:
        if len(_CACHE) > 8:
            _CACHE.clear()
        _CACHE[fp] = build_panels(corpus, cfg)
    return _CACHE[fp]


def latest_features(corpus, cfg: Config) -> dict[str, dict[str, float]]:
    """Raw + z features and S at as_of for every company (NaN-free: missing => omitted)."""
    P = get_panels(corpus, cfg)
    out: dict[str, dict[str, float]] = {}
    if len(P.px) == 0:
        return out
    t = P.px.index[-1]
    for c in P.px.columns:
        d: dict[str, float] = {}
        for k in P.raw:
            v = P.raw[k].at[t, c]
            if pd.notna(v):
                d[k] = float(v)
            zv = P.z[k].at[t, c]
            if pd.notna(zv):
                d["z_" + k] = float(zv)
        s = P.S.at[t, c] if P.S is not None else float("nan")
        d["S"] = float(s) if pd.notna(s) else 0.0
        out[c] = d
    return out


# ───────────── shared number formatting (price passages and feature notes cite the same strings) ─────────────
def fmt_pct(x: float) -> str:
    """A fraction as a one-decimal percentage ('-0.0%' printed as '0.0%')."""
    v = round(float(x) * 100, 1)
    if v == 0:
        v = 0.0
    return f"{v:.1f}%"


def fmt_pp(x: float) -> str:
    """A fraction as one-decimal percentage points, without the sign."""
    v = round(float(x) * 100, 1)
    if v == 0:
        v = 0.0
    return f"{v:.1f}"
