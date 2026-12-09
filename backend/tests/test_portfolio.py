"""Portfolio track: limit table, breaker, no-lookahead, metrics, shocks, stress, walk-forward."""

from __future__ import annotations

import dataclasses
import math
import statistics

import numpy as np
import pandas as pd
import pytest

from app.core.config import load_config
from app.core.schemas import Portfolio, PortfolioPosition, ShockEvent
from app.ingest.adapters.base import RawDataset
from app.ingest.corpus import Corpus, load_corpus
from app.portfolio import metrics as M
from app.portfolio.construct import breaker_cash, build_portfolio
from app.portfolio.limits import check_limits, turnover
from app.portfolio.shock import MAX_DP, apply_shock, diff_portfolios
from app.portfolio.simulate import walk_forward
from app.portfolio.stress import run_stress

TOL = 1e-9


@pytest.fixture(scope="module")
def cfg():
    return load_config()


@pytest.fixture(scope="module")
def corpus(cfg):
    return load_corpus(cfg)


def _probs(names, seed=0, lo=0.40, hi=0.60):
    rng = np.random.default_rng(seed)
    return {c: float(rng.uniform(lo, hi)) for c in names}


def _with_pc(cfg, **kw):
    return dataclasses.replace(cfg, portfolio=dataclasses.replace(cfg.portfolio, **kw))


def _synthetic(sectors: list[str], n_days=320, seed=1, as_of=None) -> Corpus:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2023-01-02", periods=n_days).strftime("%Y-%m-%d")
    rows, comps = [], []
    mkt = rng.normal(0.0003, 0.01, n_days)
    for i, s in enumerate(sectors):
        c = f"Company Z{i + 1}"
        comps.append({"company": c, "sector": s})
        r = mkt * rng.uniform(0.6, 1.4) + rng.normal(0, 0.012, n_days)
        px = 100 * np.cumprod(1 + r)
        vol = rng.integers(50_000, 200_000, n_days)
        rows += [{"date": d, "company": c, "close": float(p), "volume": int(v)} for d, p, v in zip(dates, px, vol)]
    raw = RawDataset(companies=pd.DataFrame(comps), prices=pd.DataFrame(rows), results=pd.DataFrame())
    return Corpus(as_of=as_of or dates[-1], raw=raw)


def _sector_sums(p: Portfolio) -> dict[str, float]:
    out: dict[str, float] = {}
    for x in p.positions:
        out[x.sector] = out.get(x.sector, 0.0) + x.weight
    return out


# ───────────────────────────── limit table on the fixture ─────────────────────────────
def test_fixture_portfolio_passes_all_limits(corpus, cfg):
    p = build_portfolio(_probs(corpus.companies()), corpus, cfg)
    pc = cfg.portfolio
    assert all(p.limit_checks.values()), p.limit_checks
    assert max(x.weight for x in p.positions) <= pc.max_weight + TOL
    assert max(_sector_sums(p).values()) <= pc.max_sector + TOL
    assert sum(x.weight >= 0.005 for x in p.positions) >= pc.min_names
    assert all(x.weight >= 0 for x in p.positions) and p.cash_weight >= 0
    assert pc.cash_min - TOL <= p.cash_weight <= max(pc.cash_max, p.constraints.get("stress_cash", 0.0)) + TOL
    assert abs(sum(x.weight for x in p.positions) + p.cash_weight - 1) < 1e-9
    assert all(abs(x.weight - x.benchmark_weight) <= pc.max_abs_tilt + 1e-9 for x in p.positions)
    for k in ("projected_vol_ann", "tracking_error_ann", "var_4w_95_parametric"):
        assert math.isfinite(p.risk[k])
    assert p.risk["var_4w_95_parametric"] < 0 < p.risk["projected_vol_ann"]
    assert all("probability of beating the index" in x.rationale for x in p.positions)
    assert not p.sectors_inferred


def test_single_name_cap_binds():
    c = _synthetic(["A", "B", "C", "D", "A", "B", "C", "D", "A"])  # 9 names -> neutral ~10%
    cfg = load_config()
    probs = dict.fromkeys(c.companies(), 0.5)
    probs["Company Z1"] = 0.65
    p = build_portfolio(probs, c, cfg)
    assert max(x.weight for x in p.positions) <= cfg.portfolio.max_weight + TOL
    assert p.limit_checks["single_name"] and p.limit_checks["weights_sum_to_1"]


def test_sector_cap_binds_and_residual_is_redistributed():
    sectors = ["Big"] * 20 + ["S1"] * 4 + ["S2"] * 3 + ["S3"] * 3  # "Big" benchmark weight ~67%
    c = _synthetic(sectors, seed=3)
    cfg = load_config()
    p = build_portfolio(dict.fromkeys(c.companies(), 0.5), c, cfg)
    ss = _sector_sums(p)
    assert ss["Big"] <= cfg.portfolio.max_sector + TOL
    assert all(v <= cfg.portfolio.max_sector + TOL for v in ss.values())
    assert p.limit_checks["sector"] and p.limit_checks["single_name"]
    assert (
        p.cash_weight <= max(cfg.portfolio.cash_max, p.constraints.get("stress_cash", 0.0)) + TOL
    )  # residual went to other sectors, not all to cash


def test_limit_checker_flags_each_breach(cfg):
    def port(ws, cash, sectors=None):
        sectors = sectors or [f"S{i}" for i in range(len(ws))]
        return Portfolio(
            as_of="2025-01-01",
            cash_weight=cash,
            constraints={},
            positions=[
                PortfolioPosition(company=f"C{i}", weight=w, benchmark_weight=0.1, sector=s)
                for i, (w, s) in enumerate(zip(ws, sectors))
            ],
        )

    ok = port([0.09] * 10, 0.10)
    assert all(check_limits(ok, cfg).values())
    assert not check_limits(port([0.12] + [0.0875] * 8, 0.18), cfg)["single_name"]
    assert not check_limits(port([0.09] * 10, 0.10, ["X"] * 4 + [f"S{i}" for i in range(6)]), cfg)["sector"]
    assert not check_limits(port([0.30, 0.30, 0.30], 0.10), cfg)["min_names"]
    assert not check_limits(port([-0.01] + [0.10] * 9, 0.11), cfg)["long_only"]
    assert not check_limits(port([0.075] * 10, 0.25), cfg)["cash_band"]
    assert not check_limits(port([0.09] * 10, 0.05), cfg)["weights_sum_to_1"]
    prev = port([0.09] * 10, 0.10)
    moved = port([0.0] * 5 + [0.10] * 5 + [0.04] * 5, 0.30)
    assert turnover(moved, prev) > cfg.portfolio.max_turnover
    assert not check_limits(moved, cfg, prev)["turnover"]


def test_turnover_cap_vs_prev(corpus, cfg):
    tight = _with_pc(cfg, max_turnover=0.02)
    names = corpus.companies()
    p1 = build_portfolio(_probs(names, 1), corpus, tight)
    flipped = {c: 1.0 - v for c, v in _probs(names, 1).items()}
    free = build_portfolio(flipped, corpus, tight)
    assert turnover(free, p1) > 0.02  # the unconstrained move would breach the cap
    p2 = build_portfolio(flipped, corpus, tight, prev=p1)
    assert turnover(p2, p1) <= 0.02 + 1e-9
    assert p2.limit_checks["turnover"] and all(p2.limit_checks.values()), p2.limit_checks


def test_breaker_raises_cash(corpus, cfg):
    probs = _probs(corpus.companies(), 2)
    assert breaker_cash(-0.079, cfg) == 0.0 and breaker_cash(-0.08, cfg) == 0.30 and breaker_cash(-0.12, cfg) == 0.50
    base = build_portfolio(probs, corpus, cfg, drawdown=-0.079)
    b8 = build_portfolio(probs, corpus, cfg, drawdown=-0.08)
    b12 = build_portfolio(probs, corpus, cfg, drawdown=-0.12)
    assert base.cash_weight <= max(cfg.portfolio.cash_max, base.constraints.get("stress_cash", 0.0)) + TOL
    assert b8.cash_weight == pytest.approx(0.30, abs=1e-6)
    assert b12.cash_weight == pytest.approx(0.50, abs=1e-6)
    for p in (base, b8, b12):
        assert all(p.limit_checks.values()), p.limit_checks
    # breaker is exempt from the turnover cap (risk overrides cost) but is logged
    b8p = build_portfolio(probs, corpus, cfg, prev=base, drawdown=-0.08)
    assert b8p.constraints["turnover_exempt"] == 1.0 and b8p.limit_checks["turnover"]


def test_no_lookahead(cfg):
    c = _synthetic(["A", "B", "C", "D", "E"] * 4, n_days=300, seed=5)
    dates = sorted(c.raw.prices["date"].unique())
    as_of = dates[220]
    c1 = Corpus(as_of=as_of, raw=c.raw)
    future = c.raw.prices.copy()
    m = future["date"] > as_of
    future.loc[m, "close"] *= np.random.default_rng(9).uniform(0.2, 5.0, m.sum())
    future.loc[m, "volume"] = 1
    c2 = Corpus(as_of=as_of, raw=dataclasses.replace(c.raw, prices=future))
    probs = _probs(c.companies(), 4)
    p1, p2 = build_portfolio(probs, c1, cfg), build_portfolio(probs, c2, cfg)
    assert [(x.company, x.weight) for x in p1.positions] == [(x.company, x.weight) for x in p2.positions]
    assert p1.risk == p2.risk and p1.stress == p2.stress


def test_determinism_and_monotonic_tilt(corpus, cfg):
    probs = _probs(corpus.companies(), 6)
    a, b = build_portfolio(probs, corpus, cfg), build_portfolio(probs, corpus, cfg)
    assert a.model_dump() == b.model_dump()
    name = corpus.companies()[3]
    lo = build_portfolio({**probs, name: 0.45}, corpus, cfg)
    hi = build_portfolio({**probs, name: 0.58}, corpus, cfg)
    w = lambda p: next(x.weight for x in p.positions if x.company == name)  # noqa: E731
    assert w(hi) >= w(lo)


def test_inferred_sectors_when_missing(corpus, cfg):
    raw = dataclasses.replace(corpus.raw, companies=corpus.raw.companies.assign(sector=""))
    c = Corpus(as_of=corpus.as_of, raw=raw)
    p = build_portfolio(_probs(c.companies()), c, cfg)
    assert p.sectors_inferred
    assert all(x.sector.startswith("Inferred cluster") for x in p.positions)
    assert len({x.sector for x in p.positions}) >= 4
    assert all(p.limit_checks.values())
    assert math.isfinite(p.stress["rate_hike_proxy"])


# ───────────────────────────── metrics on hand examples ─────────────────────────────
def test_sharpe_hand_example():
    r = [0.01, -0.01, 0.02, 0.0]
    exp = statistics.mean(r) / statistics.stdev(r) * math.sqrt(252)
    assert M.sharpe(r, rf=0.0) == pytest.approx(exp)
    rf = 0.0252  # 0.0001 per day
    ex = [x - 0.0001 for x in r]
    assert M.sharpe(r, rf=rf, periods=252) == pytest.approx(statistics.mean(ex) / statistics.stdev(ex) * math.sqrt(252))
    assert M.sharpe([0.001] * 10, rf=0.0) == 0.0  # zero variance -> defined as 0


def test_max_drawdown_hand_example():
    assert M.max_drawdown([1.0, 1.1, 0.99, 1.2]) == pytest.approx(-0.10)
    assert M.max_drawdown([1, 1, 1, 1]) == 0.0
    assert M.max_drawdown([1, 2, 3]) == 0.0
    assert M.max_drawdown_from_returns([-0.10, 0.10]) == pytest.approx(-0.10)


def test_ledoit_wolf_psd():
    R = np.random.default_rng(0).normal(0, 0.01, (120, 30))
    C, k = M.ledoit_wolf(R)
    assert C.shape == (30, 30) and 0 <= k <= 1
    assert np.allclose(C, C.T) and np.linalg.eigvalsh(C).min() > 0
    assert M.var_4w(np.full(30, 1 / 30), C) < 0
    assert M.tracking_error(np.full(30, 1 / 30), np.full(30, 1 / 30), C) == 0.0


# ───────────────────────────── shocks & diffs ─────────────────────────────
SHOCKS = [
    ShockEvent(shock_id="s1", kind="rate_hike", magnitude_bps=100, description="RBI raises repo rate by 100 bps"),
    ShockEvent(shock_id="s2", kind="market_crash", description="Global sell-off"),
    ShockEvent(shock_id="s3", kind="sector_shock", sectors=["Metals"], description="Export duty on steel"),
    ShockEvent(shock_id="s4", kind="company_event", companies=["Company A17"], description="Plant shutdown"),
    ShockEvent(shock_id="s5", kind="rate_cut", magnitude_bps=50, description="Repo rate cut"),
]


@pytest.mark.parametrize("shock", SHOCKS, ids=lambda s: s.kind)
def test_shock_update_is_bounded(corpus, cfg, shock):
    probs = _probs(corpus.companies(), 7, cfg.forecast.prob_floor, cfg.forecast.prob_cap)
    new, reasons = apply_shock(probs, shock, corpus, cfg)
    assert set(new) == set(probs)
    for c in probs:
        assert abs(new[c] - probs[c]) <= MAX_DP + 1e-9
        assert cfg.forecast.prob_floor - 1e-9 <= new[c] <= cfg.forecast.prob_cap + 1e-9
        if abs(new[c] - probs[c]) > 1e-6:
            assert shock.description in reasons[c]
    assert reasons  # something moved


def test_rate_hike_hits_financials_more_than_it(corpus, cfg):
    probs = dict.fromkeys(corpus.companies(), 0.5)
    new, _ = apply_shock(probs, SHOCKS[0], corpus, cfg)
    sec = dict(zip(corpus.raw.companies["company"], corpus.raw.companies["sector"]))
    fin = np.mean([new[c] - 0.5 for c in probs if sec[c] == "Financials"])
    it = np.mean([new[c] - 0.5 for c in probs if sec[c] == "IT"])
    assert fin < 0 < it  # relative to an equal-weight index: exposed names fall, defensives hold up
    assert abs(np.mean([new[c] - 0.5 for c in probs])) < 0.01  # a market-wide shock is roughly zero-sum


def test_diff_sorted_and_explained(corpus, cfg):
    probs = _probs(corpus.companies(), 8)
    old = build_portfolio(probs, corpus, cfg)
    new_probs, reasons = apply_shock(probs, SHOCKS[0], corpus, cfg)
    new = build_portfolio(new_probs, corpus, cfg, prev=old, extra_cash=0.03)
    diff = diff_portfolios(old, new, reasons)
    assert diff
    mags = [abs(d.new_weight - d.old_weight) for d in diff]
    assert mags == sorted(mags, reverse=True)
    assert all(d.reason for d in diff)
    assert all(new.limit_checks.values()), new.limit_checks


# ───────────────────────────── stress & walk-forward ─────────────────────────────
def test_stress_table_finite(corpus, cfg):
    p = build_portfolio(_probs(corpus.companies()), corpus, cfg)
    s = run_stress(p, corpus, cfg)
    for k in (
        "worst_4w_replay",
        "market_-10pct",
        "market_-20pct",
        "sector_-15pct_largest",
        "rate_hike_proxy",
        "liquidity_max_days_to_exit",
    ):
        assert math.isfinite(s[k]), k
    assert s["market_-20pct"] < s["market_-10pct"] < 0
    assert s["rate_hike_proxy"] < 0 and s["worst_4w_replay"] <= s["p5_4w_replay"]


def test_walk_forward(corpus, cfg):
    r = walk_forward(corpus, cfg)
    assert r["n_rebalances"] >= 5 and r["end"] <= corpus.as_of
    for k in ("sharpe", "sharpe_rf0", "max_drawdown", "ann_vol", "avg_turnover"):
        assert math.isfinite(r["strategy"][k])
    assert r["strategy"]["max_drawdown"] <= 0 and r["benchmark_equal_weight"]["max_drawdown"] <= 0
    assert r["strategy"]["avg_turnover"] <= 1.0
    assert r["caveats"]


def test_stress_budget_scales_book_into_cash(corpus, cfg):
    tight = _with_pc(cfg, stress_budget=-0.05)
    p = build_portfolio(_probs(corpus.companies()), corpus, tight)
    worst = min(
        v
        for k, v in p.stress.items()
        if k
        in ("worst_4w_replay", "market_-10pct", "market_-20pct", "sector_-15pct_largest", "rate_hike_proxy", "gap_top3_5sigma")
    )
    assert worst >= -0.05 - 1e-9
    assert p.constraints["stress_scaled_by"] < 1.0 and p.limit_checks["stress_budget"] and p.limit_checks["cash_band"]
    assert abs(sum(x.weight for x in p.positions) + p.cash_weight - 1) < 1e-9
