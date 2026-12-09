"""Forecast track: probability bounds, no lookahead, Brier, tilt caps, price passages, backtest."""

from __future__ import annotations

import itertools
import math
import re
import time
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from app.core.config import Config, ForecastCfg, load_config
from app.core.schemas import BaseForecast, Claim, Evidence
from app.forecast import backtest as bt_mod
from app.forecast import features as feat_mod
from app.forecast.backtest import brier, run_backtest, to_markdown
from app.forecast.engine import compute_base, final_probability
from app.forecast.features import build_panels, latest_features
from app.forecast.price_passages import build_price_documents, register
from app.forecast.tilt import evidence_tilt
from app.ingest.corpus import load_corpus

NUM = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


@pytest.fixture(scope="module")
def cfg():
    return load_config()


@pytest.fixture(scope="module")
def corpus(cfg):
    return load_corpus(cfg)


@pytest.fixture(scope="module")
def bases(corpus, cfg):
    return compute_base(corpus, cfg)


def _clear():
    feat_mod._CACHE.clear()
    bt_mod._CACHE.clear()


# ───────────── probability bounds ─────────────
def test_probabilities_within_floor_and_cap(bases, cfg):
    assert len(bases) == 50
    for b in bases.values():
        for tilt in (-10.0, -0.2, 0.0, 0.13, 10.0, float("inf"), float("-inf"), float("nan")):
            p = final_probability(b, tilt, cfg)
            assert cfg.forecast.prob_floor <= p <= cfg.forecast.prob_cap


def test_probability_bounds_extreme_inputs(cfg):
    rng = np.random.default_rng(0)
    for _ in range(500):
        b = BaseForecast(
            company="Company A1",
            base_logit=float(rng.normal(0, 5)),
            signal=float(rng.normal(0, 50)),
            signal_confidence=float(rng.uniform()),
            features={"lam": float(rng.uniform(0, 1))},
        )
        p = final_probability(b, float(rng.normal(0, 3)), cfg)
        assert cfg.forecast.prob_floor <= p <= cfg.forecast.prob_cap
    b = BaseForecast(company="Company A1", base_logit=float("nan"), signal=float("nan"), features={"lam": 0.5})
    assert cfg.forecast.prob_floor <= final_probability(b, 0.0, cfg) <= cfg.forecast.prob_cap


def test_tilt_moves_probability_by_at_most_cap(bases, cfg):
    b = next(iter(bases.values()))
    p0 = final_probability(b, 0.0, cfg)
    p_hi = final_probability(b, 5.0, cfg)
    p_cap = final_probability(b, cfg.forecast.text_tilt_cap_logit, cfg)
    assert p_hi == pytest.approx(p_cap)
    assert abs(p_hi - p0) <= 0.051


def test_base_forecast_fields(bases):
    for b in bases.values():
        assert 0.45 <= 1 / (1 + math.exp(-b.base_logit)) <= 0.52
        assert 0.0 <= b.signal_confidence <= 1.0
        assert b.feature_notes and all(isinstance(n, str) for n in b.feature_notes)
        assert "lam" in b.features and b.features["lam"] in (0.0, 0.3, 0.5)


# ───────────── no lookahead ─────────────
def _early_corpus():
    full = load_corpus(load_config())
    dates = sorted(full.raw.prices["date"].unique())
    as_of = dates[-80]
    cfg = Config(as_of=as_of)
    return cfg, load_corpus(cfg), as_of


def test_features_unchanged_when_future_rows_altered_or_appended():
    cfg, c, as_of = _early_corpus()
    _clear()
    P1 = build_panels(c, cfg)
    f1 = latest_features(c, cfg)
    base1 = compute_base(c, cfg)
    bt1 = run_backtest(c, cfg)
    assert P1.px.index.max() <= as_of

    # alter every future price row and append even more future rows
    pr = c.raw.prices.copy()
    fut = pr["date"] > as_of
    rng = np.random.default_rng(1)
    pr.loc[fut, "close"] = pr.loc[fut, "close"] * rng.uniform(0.3, 3.0, fut.sum())
    pr.loc[fut, "volume"] = 1
    extra = pr[pr["date"] == pr["date"].max()].copy()
    extra["date"] = "2099-01-01"
    extra["close"] *= 10
    c.raw.prices = pd.concat([pr, extra], ignore_index=True)
    # alter results published after as_of
    res = c.raw.results.copy()
    late = (pd.to_datetime(res["period_end"]) + pd.Timedelta(days=20)).dt.date.astype(str) > as_of
    assert late.any(), "fixture should contain results published after the early as_of"
    res.loc[late, ["pat", "cfo", "revenue"]] = res.loc[late, ["pat", "cfo", "revenue"]] * 7
    c.raw.results = res

    _clear()
    P2 = build_panels(c, cfg)
    f2 = latest_features(c, cfg)
    base2 = compute_base(c, cfg)
    bt2 = run_backtest(c, cfg)
    pd.testing.assert_frame_equal(P1.px, P2.px)
    pd.testing.assert_frame_equal(P1.S, P2.S)
    pd.testing.assert_frame_equal(P1.Y, P2.Y)  # labels only use data <= as_of
    assert f1 == f2
    for k in base1:
        assert base1[k].model_dump() == base2[k].model_dump()
    assert bt1.brier_model == bt2.brier_model and bt1.n == bt2.n
    _clear()


def test_labels_unknown_in_last_horizon(corpus, cfg):
    P = build_panels(corpus, cfg)
    H = cfg.forecast.horizon_days
    assert P.Y.iloc[-H:].isna().all().all()
    assert P.Y.iloc[-H - 1].notna().any()


# ───────────── Brier / backtest ─────────────
def test_brier_hand_example():
    assert brier([0.6, 0.4, 0.5], [1, 0, 1]) == pytest.approx((0.16 + 0.16 + 0.25) / 3)
    assert brier([0.5] * 4, [0, 1, 0, 1]) == pytest.approx(0.25)
    assert brier([1.0, 0.0], [1, 0]) == 0.0


def test_backtest_report_and_runtime(corpus, cfg):
    _clear()
    t = time.time()
    compute_base(corpus, cfg)
    r = run_backtest(corpus, cfg)
    assert time.time() - t < 30
    assert r.n_origins >= 5 and r.n >= 200
    assert r.brier_coin == 0.25
    assert 0.2 < r.brier_model < 0.3 and 0.2 < r.brier_const < 0.3
    assert len(r.reliability) == 5 and sum(b.n for b in r.reliability) == r.n
    assert r.lam_recommended in (0.0, 0.3, 0.5)
    if r.brier_model >= r.brier_const:
        assert r.lam_recommended == 0.0
    md = to_markdown(r)
    assert "Brier" in md and "sealed" in md.lower() and "0.01" in md
    if r.synthetic:
        assert "synthetic" in md.lower()
    # origins are non-overlapping
    P = build_panels(corpus, cfg)
    pos = [list(P.px.index).index(o) for o in r.origins]
    assert all(b - a >= cfg.forecast.horizon_days for a, b in itertools.pairwise(pos))


def test_lam_follows_backtest(corpus, cfg, bases):
    r = run_backtest(corpus, cfg)
    for b in bases.values():
        assert b.features["lam"] == r.lam_recommended


# ───────────── tilt ─────────────
def _ev(i, pol="positive", mag="high", cred=1.0, src=None):
    return Evidence(
        evidence_id=f"E{i}",
        company="Company A1",
        source_item=src,
        polarity=pol,
        magnitude=mag,
        credibility=cred,
        claim=Claim(claim_id=f"C{i}", text="x"),
    )


def test_tilt_single_items(cfg):
    assert evidence_tilt([], cfg) == 0.0
    assert evidence_tilt([_ev(1, mag="medium")], cfg) == pytest.approx(0.04)
    assert evidence_tilt([_ev(1, mag="high")], cfg) == pytest.approx(0.06)
    assert evidence_tilt([_ev(1, mag="low", pol="negative", cred=0.5)], cfg) == pytest.approx(-0.01)
    assert evidence_tilt([_ev(1, pol="neutral")], cfg) == 0.0
    assert evidence_tilt([_ev(1, cred=0.0)], cfg) == 0.0


def test_tilt_total_cap(cfg):
    pos = [_ev(i, src=f"F{i}") for i in range(20)]
    assert evidence_tilt(pos, cfg) == pytest.approx(cfg.forecast.text_tilt_cap_logit)
    neg = [_ev(i, pol="negative") for i in range(20)]
    assert evidence_tilt(neg, cfg) == pytest.approx(-cfg.forecast.text_tilt_cap_logit)


def test_tilt_per_item_cap():
    cfg = replace(Config(), forecast=ForecastCfg(per_item_tilt_cap_logit=0.03))
    assert evidence_tilt([_ev(1)], cfg) == pytest.approx(0.03)
    assert evidence_tilt([_ev(1), _ev(2, pol="negative", mag="low")], cfg) == pytest.approx(0.03 - 0.02)


def test_tilt_duplicates_counted_once(cfg):
    dup = [_ev(i, src="F0001") for i in range(5)]
    assert evidence_tilt(dup, cfg) == pytest.approx(0.06)
    assert evidence_tilt(dup + [_ev(9, src="F0002", mag="medium")], cfg) == pytest.approx(0.10)


def test_quarantined_fakes_have_no_effect(cfg):
    fakes = [_ev(i, pol="negative", mag="high", cred=0.0, src=f"F{i:04d}") for i in range(6)]
    assert evidence_tilt(fakes, cfg) == 0.0


# ───────────── price passages ─────────────
def test_price_documents_and_register(cfg):
    c = load_corpus(cfg)
    docs = build_price_documents(c, cfg)
    assert len(docs) == 50
    d = docs[0]
    assert d.doc_type == "price_summary" and d.source == "derived:prices.csv" and d.date == c.as_of
    assert re.search(
        r"price summary as of \d{4}-\d{2}-\d{2}: 20-day return -?\d+\.\d%, 60-day return -?\d+\.\d%, "
        r"60-day volatility \d+\.\d% annualised, (?:\d+\.\d% below its 52-week high|at its 52-week high), "
        r"20-day return versus equal-weight index -?\d+\.\d percentage points\.",
        d.text,
    )
    ps = register(c, cfg)
    assert ps and all(p.derived and p.doc_type == "price_summary" for p in ps)
    hits = c.retrieve("price summary 20-day return volatility", "Company A7", k=3, doc_types=["price_summary"])
    assert hits and hits[0].company == "Company A7"


def test_feature_note_numbers_appear_in_price_passage(cfg, bases):
    c = load_corpus(cfg)
    register(c, cfg)
    for co, b in bases.items():
        text = " ".join(p.text for p in c.passages.values() if p.company == co and p.doc_type == "price_summary")
        for note in b.feature_notes:
            for n in NUM.findall(note):
                assert n in text, (co, note, n)


def test_learned_challenger_is_scored_on_the_same_forecasts_and_only_adopted_with_evidence(corpus, cfg):
    r = run_backtest(corpus, cfg)
    ch = r.challenger
    assert ch is not None and ch.n == r.n  # same origins, same rows as the main model
    assert 0.2 < ch.brier < 0.3 and len(ch.brier_diff_ci90) == 2
    assert set(ch.mean_weights) == set(ch.features)
    assert ch.adopted == (ch.brier_diff_ci90[1] < 0)
    assert "Learned challenger" in to_markdown(r)
