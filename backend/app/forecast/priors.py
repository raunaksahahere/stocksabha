"""Market priors learned from real NSE price history.

A few years of a ~50-name dataset is far too short to fit feature weights reliably (in the
sealed window, Brier noise of ~0.01 swamps any edge). So the feature weights and the
calibration slope are learned once, offline, from a long public NSE price history
(`scripts/learn_priors.py`, using data from `scripts/fetch_market_data.py`), and stored as a
small JSON file of coefficients. At run time the desk combines these priors with what its
own dataset history says (see engine.py). No market *facts* about any company enter the
forecast through this file: only how much each generic feature has historically mattered.
"""

from __future__ import annotations

import json
import os
import warnings
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from app.core.config import BACKEND_DIR

PRICE_FEATURES = ["mom3", "rev1w", "vol60", "d52", "beta", "voltr"]
DEFAULT_PATH = BACKEND_DIR / "data" / "priors" / "market_priors.json"


@lru_cache(maxsize=4)
def _load(path: str) -> dict | None:
    p = Path(path)
    if not p.exists():
        return None
    try:
        d = json.loads(p.read_text())
        return d if isinstance(d.get("weights"), dict) else None
    except (OSError, ValueError):
        return None


def load_priors() -> dict | None:
    """Pre-trained signal priors, unless disabled with DESK_USE_PRIORS=0."""
    if os.getenv("DESK_USE_PRIORS", "1") == "0":
        return None
    return _load(os.getenv("PRIORS_PATH", str(DEFAULT_PATH)))


def learn(P, step: int = 5, min_hist: int = 260) -> dict:
    """Fit pooled logistic of y (beat EW index over H days) on cross-sectional z-features.

    P is a features.Panels built on the long real-market history. Uses every `step`-th date
    with full feature history; returns weights normalised so the composite has unit scale,
    the Platt slope on that composite, per-feature ICs, and sample sizes.
    """
    from sklearn.linear_model import LogisticRegression

    feats = [k for k in PRICE_FEATURES if k in P.z]
    idx = list(range(min_hist, len(P.px) - P.horizon, step))
    Xs: list[np.ndarray] = []
    Ys: list[np.ndarray] = []
    D: list[int] = []
    assert P.Y is not None, "panels must carry labels"
    for i in idx:
        t = P.px.index[i]
        y = P.Y.loc[t]
        cols = [P.z[k].loc[t] for k in feats]
        df = pd.concat(cols + [y], axis=1, keys=feats + ["y"]).dropna()
        if len(df) < 10:
            continue
        Xs.append(df[feats].values)
        Ys.append(df["y"].values)
        D += [i] * len(df)
    X, Y = np.vstack(Xs), np.concatenate(Ys)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        m = LogisticRegression(C=0.1).fit(X, Y)
    w = m.coef_[0]
    scale = float(np.linalg.norm(w)) or 1.0
    weights = {k: float(v / scale) for k, v in zip(feats, w)}
    S = X @ (w / scale)
    S = (S - S.mean()) / (S.std() or 1.0)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        c = float(LogisticRegression(C=1.0).fit(S.reshape(-1, 1), Y).coef_[0, 0])
    ics = {}
    for j, k in enumerate(feats):
        per_list: list[float] = []
        for i in sorted(set(D))[:: max(1, P.horizon // step)]:
            msk = np.array(D) == i
            if msk.sum() >= 10:
                per_list.append(pd.Series(X[msk, j]).rank().corr(pd.Series(Y[msk])))
        per = np.array([v for v in per_list if np.isfinite(v)])
        ics[k] = {
            "ic_mean": float(per.mean()) if len(per) else 0.0,
            "ic_t": float(per.mean() / (per.std(ddof=1) / np.sqrt(len(per)))) if len(per) > 2 and per.std() > 0 else 0.0,
        }
    return {
        "weights": weights,
        "platt_c": max(0.0, c),
        "n_rows": len(Y),
        "base_rate": float(Y.mean()),
        "feature_ic_vs_beat": ics,
        "horizon_days": P.horizon,
    }
