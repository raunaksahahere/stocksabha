"""A learned challenger to the hand-weighted composite: multi-feature L2 logistic regression.

Same protocol as the main backtest (non-overlapping origins, expanding window, purged labels), so the two are
scored on exactly the same forecasts. The challenger learns its own weights for every feature the composite uses (momentum,
reversal, volatility, beta, distance from the 52-week high, volume trend, cash conversion, earnings growth) plus an intercept, refitted at every
origin on data that had fully resolved before it. Its probabilities go through the same [floor, cap] clip.

It is adopted for live forecasts only if it beats the constant base rate with a 90% bootstrap interval that
excludes zero; otherwise it is reported and not used.
"""

from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field
from sklearn.linear_model import LogisticRegression

from app.core.config import Config

C_REG = 0.05  # strong L2 shrinkage: about 50 names x a few hundred dates is a small, noisy sample


class ChallengerReport(BaseModel):
    """How the learned model scored on the same walk-forward forecasts as the main model."""

    model: str = "L2 logistic regression on standardised price and fundamentals features (C=0.05), refitted per origin"
    features: list[str] = Field(default_factory=list)
    n: int = 0
    brier: float | None = None
    brier_const: float | None = None
    brier_diff_ci90: list[float] = Field(default_factory=list)  # challenger - constant, date-block bootstrap
    accuracy: float | None = None
    mean_weights: dict[str, float] = Field(default_factory=dict)
    adopted: bool = False
    verdict: str = ""


def _rows(P, positions: list[int], feats: list[str]) -> pd.DataFrame:
    """(origin index, features..., y) rows; missing feature values count as average (0)."""
    frames = []
    assert P.Y is not None
    for i in positions:
        t = P.px.index[i]
        df = pd.DataFrame({k: P.z[k].loc[t].values for k in feats}).fillna(0.0)
        df["y"] = P.Y.loc[t].values
        df["i"] = i
        frames.append(df)
    out = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=[*feats, "y", "i"])
    return out[out["y"].notna()]


def _fit(tr: pd.DataFrame, feats: list[str]) -> LogisticRegression | None:
    if len(tr) < 300 or tr["y"].nunique() < 2:
        return None
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return LogisticRegression(C=C_REG).fit(tr[feats].values, tr["y"].astype(int).values)


def _bootstrap(R: pd.DataFrame, seed: int) -> list[float]:
    rng = np.random.default_rng(seed)
    g = R.assign(dm=(R["p"] - R["y"]) ** 2, dc=(R["b"] - R["y"]) ** 2).groupby("origin")[["dm", "dc"]].sum()
    n = R.groupby("origin").size().values
    if len(n) < 3:
        return []
    sm, sc = g["dm"].values, g["dc"].values
    d = [(sm[k].sum() - sc[k].sum()) / n[k].sum() for k in (rng.integers(0, len(n), len(n)) for _ in range(1000))]
    return [float(np.percentile(d, 5)), float(np.percentile(d, 95))]


def run_challenger(P, origins: list[int], H: int, cfg: Config, train_positions, purge: int) -> ChallengerReport:
    """Walk-forward score of the learned model, on the same origins and purge as the main backtest."""
    feats = sorted(P.z)
    rep = ChallengerReport(features=feats)
    preds, weights = [], []
    for t0 in origins:
        upto = t0 - H - purge
        tr = _rows(P, train_positions(P, upto), feats) if upto > 0 else pd.DataFrame()
        m = _fit(tr, feats) if len(tr) else None
        te = _rows(P, [t0], feats)
        if m is None or len(te) < 5:
            continue
        p = np.clip(m.predict_proba(te[feats].values)[:, 1], cfg.forecast.prob_floor, cfg.forecast.prob_cap)
        b = float(np.clip(0.5 + 0.5 * (tr["y"].mean() - 0.5), 0.45, 0.52))  # same constant as the main backtest
        preds.append(pd.DataFrame({"p": p, "y": te["y"].values, "b": b, "origin": t0}))
        weights.append(m.coef_[0])
    if not preds:
        rep.verdict = "Not enough history to fit the learned model."
        return rep
    R = pd.concat(preds, ignore_index=True)
    rep.n = len(R)
    rep.brier = float(np.mean((R["p"] - R["y"]) ** 2))
    rep.brier_const = float(np.mean((R["b"] - R["y"]) ** 2))
    rep.accuracy = float(np.mean((R["p"] >= 0.5) == (R["y"] == 1)))
    rep.brier_diff_ci90 = _bootstrap(R, cfg.seed)
    rep.mean_weights = {k: round(float(w), 4) for k, w in zip(feats, np.mean(weights, axis=0), strict=True)}
    rep.adopted = bool(rep.brier_diff_ci90 and rep.brier_diff_ci90[1] < 0)
    rep.verdict = (
        "Beats the constant base rate with a 90% interval below zero: adopted."
        if rep.adopted
        else "No demonstrated edge over the constant base rate (90% interval includes zero or is above it): reported, not used."
    )
    return rep
