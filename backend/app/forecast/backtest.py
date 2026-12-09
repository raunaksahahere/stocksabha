"""Walk-forward backtest of the base forecast, strictly inside pre-T history.

Protocol:
- origins on a non-overlapping grid (step = H) ending at the last date whose H-day label is
  known at T; expanding training window; purge: training labels must have ENDED >= 2 days
  before the origin (row index <= t0 - H - 2); training rows sampled every 5 days.
- per origin: base rate b (pooled mean, halved toward 0.5, clipped [0.45, 0.52]), Platt slope
  c on the composite S (L2 logistic, C=0.05, slope only, floored at 0), p = clip(sigmoid(logit b
  + lam*c*S)).
- reports model Brier vs constant-b Brier vs 0.25, per-date Spearman IC (mean, t), a 5-bin
  reliability table and a date-block bootstrap CI for (model - constant-b) Brier.
- recommends lam: 0.5 default; 0.3 if IC t < 1; 0 if model Brier >= constant-b Brier.
"""

from __future__ import annotations

import itertools
import warnings

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field
from sklearn.linear_model import LogisticRegression

from app.core.config import Config
from app.forecast.challenger import ChallengerReport, run_challenger
from app.forecast.features import Panels, get_panels

STEP_TRAIN = 5
MIN_HIST = 130
MIN_TRAIN_ROWS = 300
PURGE_EXTRA = 2
REL_EDGES = [0.0, 0.44, 0.48, 0.52, 0.56, 1.0]


class ReliabilityBin(BaseModel):
    """One bin of the reliability diagram: forecast range, count, mean forecast and observed frequency."""

    lo: float
    hi: float
    n: int
    mean_p: float | None = None
    freq: float | None = None


class BacktestReport(BaseModel):
    """Walk-forward backtest results: Brier scores, information coefficient, reliability and caveats."""

    as_of: str
    horizon_days: int
    n_origins: int = 0
    n: int = 0
    origins: list[str] = Field(default_factory=list)
    lam_used: float = 0.5
    lam_recommended: float = 0.0
    base_rate_hat: float | None = None
    brier_model: float | None = None
    brier_const: float | None = None
    brier_coin: float = 0.25
    brier_model_at_recommended: float | None = None
    bss_vs_coin: float | None = None
    brier_diff_ci90: list[float] = Field(default_factory=list)  # model - const, date-block bootstrap
    ic_mean: float | None = None
    ic_t: float | None = None
    ic_by_origin: dict[str, float] = Field(default_factory=dict)
    reliability: list[ReliabilityBin] = Field(default_factory=list)
    challenger: ChallengerReport | None = None
    synthetic: bool = False
    caveats: list[str] = Field(default_factory=list)


def brier(p, y) -> float:
    """Mean squared error of probabilities against 0/1 outcomes."""
    p = np.asarray(p, dtype=float)
    y = np.asarray(y, dtype=float)
    return float(np.mean((p - y) ** 2))


def logit(p):
    """Log-odds of a probability (scalar or array)."""
    if np.ndim(p) == 0:
        return float(np.log(p / (1 - p)))
    p = np.asarray(p, dtype=float)
    return np.log(p / (1 - p))


def sigmoid(x):
    """Inverse of logit."""
    return 1.0 / (1.0 + np.exp(-x))


def shrunk_base_rate(y) -> tuple[float, float]:
    """Observed base rate and a version shrunk halfway to 50%, clipped to a narrow band."""
    b_hat = float(np.mean(y)) if len(y) else 0.5
    b = float(np.clip(0.5 + 0.5 * (b_hat - 0.5), 0.45, 0.52))
    return b_hat, b


def platt_slope(S, y) -> float:
    """Slope of an L2 logistic fit of y on S (C=0.05), floored at 0 and capped at 1."""
    S = np.asarray(S, dtype=float).reshape(-1, 1)
    y = np.asarray(y, dtype=float)
    if len(y) < 20 or len(np.unique(y)) < 2:
        return 0.0
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        m = LogisticRegression(C=0.05).fit(S, y)
    return float(np.clip(m.coef_[0, 0], 0.0, 1.0))


def long_rows(P: Panels, idx_positions) -> pd.DataFrame:
    """(t index, company, S, y, fwd) rows for the given date positions; S NaN -> 0."""
    frames = []
    dates = P.px.index
    assert P.Y is not None and P.S is not None and P.fwd is not None, "panels must be built with labels"
    for i in idx_positions:
        t = dates[i]
        y = P.Y.loc[t]
        df = pd.DataFrame(
            {"i": i, "company": P.px.columns, "S": P.S.loc[t].fillna(0.0).values, "y": y.values, "fwd": P.fwd.loc[t].values}
        )
        frames.append(df)
    if not frames:
        return pd.DataFrame(columns=["i", "company", "S", "y", "fwd"])
    out = pd.concat(frames, ignore_index=True)
    return out[out["y"].notna()]


def training_positions(P: Panels, upto: int) -> list[int]:
    """Every STEP_TRAIN-th date position <= upto (aligned to upto), with enough feature history."""
    return list(range(upto, MIN_HIST - 1, -STEP_TRAIN))[::-1]


def fit_calibration(P: Panels, upto: int) -> tuple[float, float, float, int]:
    """(b_hat, b, c, n_rows) from labelled rows at positions <= upto."""
    tr = long_rows(P, training_positions(P, upto))
    if len(tr) == 0:
        return 0.5, 0.5, 0.0, 0
    b_hat, b = shrunk_base_rate(tr["y"].values)
    return b_hat, b, platt_slope(tr["S"].values, tr["y"].values), len(tr)


def _predict(S, b, c, lam, cfg: Config):
    z = logit(b) + lam * c * np.asarray(S, dtype=float)
    return np.clip(sigmoid(z), cfg.forecast.prob_floor, cfg.forecast.prob_cap)


def _origins(n_dates: int, H: int) -> list[int]:
    """Non-overlapping forecast origins, stepping back H days from the last labelled date."""
    out, t0 = [], n_dates - 1 - H
    while t0 >= MIN_HIST:
        out.append(t0)
        t0 -= H
    return out[::-1]


def _walk_forward(P, origins: list[int], H: int, lam: float, cfg: Config) -> list[pd.DataFrame]:
    """Predictions at each origin from a calibration fitted only on data that ended before it (purged)."""
    preds = []
    for t0 in origins:
        upto = t0 - H - PURGE_EXTRA
        if upto < MIN_HIST:
            continue
        _b_hat, b, c, ntr = fit_calibration(P, upto)
        te = long_rows(P, [t0])
        if ntr < MIN_TRAIN_ROWS or len(te) < MIN_CS_TEST:
            continue
        preds.append(te.assign(b=b, c=c, p=_predict(te["S"], b, c, lam, cfg), origin=P.px.index[t0]))
    return preds


def _caveats(synthetic: bool) -> list[str]:
    return [
        "Synthetic development fixture: these numbers say nothing about real markets."
        if synthetic
        else "Real public price history (about 4 years, 53 large caps): a small sample, so treat every number as noisy.",
        "The sealed evaluation window will differ from this in-sample history.",
        "Brier standard error is about 0.01 at this sample size, larger than any plausible edge (0.001-0.004).",
        "Text tilts from news/filings are NOT backtested (no time-stamped text history); they are capped at +/-0.20 logit.",
    ]


def _information_coefficients(rep: BacktestReport, R: pd.DataFrame) -> None:
    """Rank IC of signal vs forward return per origin, with its mean and t-stat."""
    ics = {}
    for o, g in R.groupby("origin"):
        if g["S"].std() > 0 and g["fwd"].std() > 0:
            ics[str(o)] = float(g["S"].rank().corr(g["fwd"].rank()))
    rep.ic_by_origin = ics
    if len(ics) >= 2:
        v = np.array(list(ics.values()))
        rep.ic_mean = float(v.mean())
        sd = float(v.std(ddof=1))
        rep.ic_t = float(rep.ic_mean / (sd / np.sqrt(len(v)))) if sd > 0 else 0.0


def _reliability(R: pd.DataFrame) -> list[ReliabilityBin]:
    bins = []
    for lo, hi in itertools.pairwise(REL_EDGES):
        g = R[(R["p"] >= lo) & (R["p"] < hi)]
        mean_p = float(g["p"].mean()) if len(g) else None
        freq = float(g["y"].mean()) if len(g) else None
        bins.append(ReliabilityBin(lo=lo, hi=hi, n=len(g), mean_p=mean_p, freq=freq))
    return bins


def _bootstrap_ci90(R: pd.DataFrame, seed: int) -> list[float] | None:
    """Date-block bootstrap of the Brier difference (model - constant base rate)."""
    rng = np.random.default_rng(seed)
    per = R.assign(dm=(R["p"] - R["y"]) ** 2, dc=(R["b"] - R["y"]) ** 2).groupby("origin")[["dm", "dc"]].agg(["sum", "count"])
    sm, sc, cnt = per[("dm", "sum")].values, per[("dc", "sum")].values, per[("dm", "count")].values
    if len(cnt) < 3:
        return None
    diffs = []
    for _ in range(1000):
        k = rng.integers(0, len(cnt), len(cnt))
        diffs.append((sm[k].sum() - sc[k].sum()) / cnt[k].sum())
    return [float(np.percentile(diffs, 5)), float(np.percentile(diffs, 95))]


def _recommended_lam(rep: BacktestReport) -> float:
    """0.5 by default; 0.3 if the IC t-stat is below 1; 0 if the model does not beat the constant base rate."""
    if rep.brier_model is not None and rep.brier_const is not None and rep.brier_model >= rep.brier_const:
        return 0.0
    return 0.3 if rep.ic_t is None or rep.ic_t < 1 else 0.5


def _compute(corpus, cfg: Config) -> BacktestReport:
    """Purged walk-forward backtest of the calibrated signal against the constant base rate."""
    P = get_panels(corpus, cfg)
    H = cfg.forecast.horizon_days
    lam = cfg.forecast.lam
    rep = BacktestReport(
        as_of=corpus.as_of, horizon_days=H, lam_used=lam, synthetic=bool(getattr(corpus.raw, "synthetic", False))
    )
    last_label = len(P.px) - 1 - H
    preds = _walk_forward(P, _origins(len(P.px), H), H, lam, cfg)
    caveats = _caveats(rep.synthetic)
    if not preds:
        rep.caveats = caveats + ["Not enough history for a walk-forward backtest; signal weight set to 0."]
        rep.lam_recommended = 0.0
        rep.base_rate_hat = fit_calibration(P, max(last_label, 0))[0] if last_label >= MIN_HIST else None
        return rep
    R = pd.concat(preds, ignore_index=True)
    rep.origins = [str(o) for o in R["origin"].unique()]
    rep.n_origins = len(rep.origins)
    rep.n = len(R)
    rep.brier_model = brier(R["p"], R["y"])
    rep.brier_const = brier(R["b"], R["y"])
    rep.bss_vs_coin = 1 - rep.brier_model / 0.25
    rep.base_rate_hat = float(R["y"].mean())
    _information_coefficients(rep, R)
    rep.reliability = _reliability(R)
    ci = _bootstrap_ci90(R, cfg.seed)
    if ci is not None:
        rep.brier_diff_ci90 = ci
    lam_rec = _recommended_lam(rep)
    rep.lam_recommended = lam_rec
    rep.brier_model_at_recommended = (
        brier(_predict(R["S"], R["b"], R["c"], lam_rec, cfg), R["y"]) if lam_rec != lam else rep.brier_model
    )
    if rep.brier_diff_ci90 and rep.brier_diff_ci90[0] <= 0 <= rep.brier_diff_ci90[1]:
        caveats.append("The 90% bootstrap interval for (model - constant base rate) Brier includes 0: no demonstrated edge.")
    rep.challenger = run_challenger(P, _origins(len(P.px), H), H, cfg, training_positions, PURGE_EXTRA)
    rep.caveats = caveats
    return rep


MIN_CS_TEST = 5
_CACHE: dict[str, BacktestReport] = {}


def run_backtest(corpus, cfg: Config) -> BacktestReport:
    """Backtest for the current corpus, cached by data fingerprint."""
    P = get_panels(corpus, cfg)
    if P.fingerprint not in _CACHE:
        if len(_CACHE) > 8:
            _CACHE.clear()
        _CACHE[P.fingerprint] = _compute(corpus, cfg)
    return _CACHE[P.fingerprint].model_copy(deep=True)


def _f(x, nd=4):
    return "n/a" if x is None else f"{x:.{nd}f}"


def to_markdown(r: BacktestReport) -> str:
    """The backtest report as Markdown for outputs/calibration_backtest.md."""
    lines = [
        f"### Walk-forward backtest (as of {r.as_of}, horizon {r.horizon_days} trading days)",
        "",
        f"- Non-overlapping origins: **{r.n_origins}**, forecasts scored: **{r.n}**",
        f"- Brier, model (lam={r.lam_used}): **{_f(r.brier_model)}** | constant base rate: **{_f(r.brier_const)}** | always 50%: **{_f(r.brier_coin)}**",
        f"- Brier skill vs 50%: {_f(r.bss_vs_coin)}; 90% date-block bootstrap CI of (model - constant) Brier: "
        + (f"[{r.brier_diff_ci90[0]:+.4f}, {r.brier_diff_ci90[1]:+.4f}]" if r.brier_diff_ci90 else "n/a"),
        f"- Mean per-date rank IC: {_f(r.ic_mean, 3)} (t = {_f(r.ic_t, 2)})",
        f"- Historical share of names beating the equal-weight index: {_f(r.base_rate_hat, 3)}",
        f"- Signal weight lam chosen from this backtest: **{r.lam_recommended}** (rule: 0.5; 0.3 if IC t < 1; 0 if model Brier >= constant-base Brier)"
        + (f"; Brier at that lam: {_f(r.brier_model_at_recommended)}" if r.brier_model_at_recommended is not None else ""),
        "",
        "| p bin | n | mean p | observed frequency |",
        "|---|---|---|---|",
    ]
    for b in r.reliability:
        lines.append(f"| {b.lo:.2f}-{b.hi:.2f} | {b.n} | {_f(b.mean_p, 3)} | {_f(b.freq, 3)} |")
    ch = r.challenger
    if ch is not None and ch.brier is not None:
        ci = f"[{ch.brier_diff_ci90[0]:+.4f}, {ch.brier_diff_ci90[1]:+.4f}]" if ch.brier_diff_ci90 else "n/a"
        lines += [
            "",
            "**Learned challenger** (same origins, same purge)",
            "",
            f"- {ch.model}; features: {', '.join(ch.features)}",
            f"- Brier: **{_f(ch.brier)}** vs constant base rate {_f(ch.brier_const)}; 90% CI of the difference: {ci}; "
            f"direction accuracy {_f(ch.accuracy, 3)} over {ch.n} forecasts",
            "- Mean learned weights: " + ", ".join(f"{k} {v:+.3f}" for k, v in ch.mean_weights.items()),
            f"- {ch.verdict}",
        ]
    lines += ["", "**Caveats**", ""] + [f"- {c}" for c in r.caveats]
    return "\n".join(lines)
