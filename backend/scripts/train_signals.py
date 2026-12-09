"""Train and honestly test price/volume/delivery signals on real NSE data (walk-forward, purged).

    python scripts/fetch_market_data.py --wide --out data/market_wide      # prices, 2012-today
    python scripts/fetch_delivery.py                                        # NSE delivery %, 2023-today
    python scripts/train_signals.py                                         # -> report + json

Event (same as the desk): does the stock beat the equal-weight average of the universe over the
next 20 trading days? Origins every 20 days (non-overlapping), expanding-window refit with a 20-day
purge, so every score below is out of sample. Models: L2 logistic regression on cross-sectional
z-scores, and a shallow gradient-boosted tree model, both compared with the constant base rate.
A feature "earns" weight only if its out-of-sample rank IC has t >= 2 over the test origins.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

H = 20
SECTOR_INDEX = {
    "Financials": "^NSEBANK",
    "IT": "^CNXIT",
    "FMCG": "^CNXFMCG",
    "Pharma": "^CNXPHARMA",
    "Autos": "^CNXAUTO",
    "Metals": "^CNXMETAL",
    "Realty": "^CNXREALTY",
    "Energy": "^CNXENERGY",
    "Industrials": "^CNXINFRA",
}


def sector_indices(path: Path, start: str) -> pd.DataFrame:
    if path.exists():
        return pd.read_csv(path, index_col=0, parse_dates=True)
    import yfinance as yf

    px = yf.download(sorted(set(SECTOR_INDEX.values())), start=start, progress=False, auto_adjust=True)["Close"]
    px.to_csv(path)
    return px


def zcs(df: pd.DataFrame) -> pd.DataFrame:
    """Cross-sectional z-score per date, winsorised at 3."""
    m, s = df.mean(axis=1), df.std(axis=1).replace(0, np.nan)
    return df.sub(m, axis=0).div(s, axis=0).clip(-3, 3)


def build(data: Path, start: str):
    pr = pd.read_csv(data / "prices.csv", parse_dates=["date"])
    cos = pd.read_csv(data / "companies.csv")
    px = pr.pivot(index="date", columns="company", values="close").sort_index()
    vol = pr.pivot(index="date", columns="company", values="volume").reindex_like(px)
    px = px[px.index >= start]
    vol = vol.reindex(px.index)
    sec = dict(zip(cos["company"], cos["sector"]))
    ret = px.pct_change(fill_method=None)
    ew = ret.mean(axis=1)
    F: dict[str, pd.DataFrame] = {}
    F["mom12_1"] = px.shift(21) / px.shift(252) - 1
    F["mom3"] = px / px.shift(63) - 1
    F["rev1w"] = -(px / px.shift(5) - 1)
    F["vol60"] = ret.rolling(60).std() * np.sqrt(252)
    F["d52"] = px / px.rolling(252).max() - 1
    cov = ret.rolling(120).cov(ew) if False else ret.apply(lambda s: s.rolling(120).cov(ew))
    F["beta"] = cov.div(ew.rolling(120).var(), axis=0)
    F["volume_surprise"] = np.log((vol.rolling(5).mean() + 1) / (vol.rolling(60).mean() + 1))
    si = sector_indices(data / "sector_index.csv", start)
    si = si.reindex(px.index).ffill()
    s20 = pd.DataFrame(
        {
            c: (si[SECTOR_INDEX[sec[c]]] / si[SECTOR_INDEX[sec[c]]].shift(20) - 1) if sec.get(c) in SECTOR_INDEX else np.nan
            for c in px.columns
        },
        index=px.index,
    )
    s63 = pd.DataFrame(
        {
            c: (si[SECTOR_INDEX[sec[c]]] / si[SECTOR_INDEX[sec[c]]].shift(63) - 1) if sec.get(c) in SECTOR_INDEX else np.nan
            for c in px.columns
        },
        index=px.index,
    )
    F["sector_rel20"] = (px / px.shift(20) - 1) - s20
    F["sector_mom3"] = s63
    dpath = data / "delivery.csv"
    if dpath.exists():
        dv = pd.read_csv(dpath, parse_dates=["date"]).pivot(index="date", columns="company", values="deliv_pct")
        dv = dv.reindex(px.index).reindex(columns=px.columns)
        F["deliv_surprise"] = dv.rolling(5, min_periods=3).mean() - dv.rolling(60, min_periods=30).mean()
    fwd = px.shift(-H) / px - 1
    y = fwd.gt(fwd.mean(axis=1), axis=0).astype(float).where(fwd.notna())
    Z = {k: zcs(v) for k, v in F.items()}
    return px, Z, y, fwd


def long_rows(Z, y, fwd, dates, feats):
    rows = []
    for d in dates:
        df = pd.DataFrame({k: Z[k].loc[d] for k in feats})
        df["y"], df["fwd"], df["date"] = y.loc[d], fwd.loc[d], d
        rows.append(df.dropna(subset=["y"]))
    return pd.concat(rows) if rows else pd.DataFrame()


def brier(p, y):
    return float(np.mean((np.asarray(p) - np.asarray(y)) ** 2))


def walk_forward(Z, y, fwd, idx, feats, test_start, min_train=24):
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.linear_model import LogisticRegression

    origins = idx[252::H]
    origins = [d for d in origins if d <= idx[-H - 1]]
    out = []
    for i, t0 in enumerate(origins):
        if t0 < pd.Timestamp(test_start):
            continue
        train_dates = [d for d in origins[:i] if d <= idx[max(0, idx.get_loc(t0) - H - 1)]]
        if len(train_dates) < min_train:
            continue
        tr = long_rows(Z, y, fwd, train_dates, feats).fillna(0.0)
        te = long_rows(Z, y, fwd, [t0], feats).fillna(0.0)
        if te.empty:
            continue
        b = float(tr["y"].mean())
        lr = LogisticRegression(C=0.05, max_iter=500).fit(tr[feats], tr["y"])
        gb = HistGradientBoostingClassifier(
            max_depth=3, max_iter=150, learning_rate=0.05, l2_regularization=1.0, min_samples_leaf=200
        ).fit(tr[feats], tr["y"])
        te = te.assign(p_lr=lr.predict_proba(te[feats])[:, 1], p_gb=gb.predict_proba(te[feats])[:, 1], b=b)
        out.append(te)
    return pd.concat(out) if out else pd.DataFrame()


def ic_table(R: pd.DataFrame, feats):
    tab = {}
    for f in feats + ["p_lr", "p_gb"]:
        ics = R.groupby("date").apply(lambda g, f=f: g[f].rank().corr(g["fwd"].rank()) if g[f].std() > 0 else np.nan).dropna()
        tab[f] = {
            "ic_mean": float(ics.mean()),
            "ic_t": float(ics.mean() / (ics.std() / np.sqrt(len(ics)))) if len(ics) > 2 else 0.0,
            "n_origins": len(ics),
        }
    return tab


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/market_wide")
    ap.add_argument("--start", default="2012-01-01")
    ap.add_argument("--test-start", default="2020-01-01")
    ap.add_argument("--out", default="data/priors/signal_research.json")
    ap.add_argument("--report", default="../outputs/signal_research.md")
    a = ap.parse_args()
    data = Path(a.data)
    px, Z, y, fwd = build(data, a.start)
    base_feats = ["mom12_1", "mom3", "rev1w", "vol60", "d52", "beta", "volume_surprise", "sector_rel20", "sector_mom3"]
    res = {}
    R = walk_forward(Z, y, fwd, px.index, base_feats, a.test_start)
    res["price_features"] = {
        "n": len(R),
        "origins": int(R["date"].nunique()),
        "brier_constant": brier(R["b"], R["y"]),
        "brier_logistic": brier(R["p_lr"], R["y"]),
        "brier_boosted": brier(R["p_gb"], R["y"]),
        "ic": ic_table(R, base_feats),
        "test_start": a.test_start,
    }
    if "deliv_surprise" in Z:
        feats = base_feats + ["deliv_surprise"]
        first = Z["deliv_surprise"].dropna(how="all").index.min()
        ts = str((first + pd.Timedelta(days=200)).date())
        Rd = walk_forward(Z, y, fwd, px.index, feats, ts, min_train=6)
        if not Rd.empty:
            res["with_delivery"] = {
                "n": len(Rd),
                "origins": int(Rd["date"].nunique()),
                "brier_constant": brier(Rd["b"], Rd["y"]),
                "brier_logistic": brier(Rd["p_lr"], Rd["y"]),
                "brier_boosted": brier(Rd["p_gb"], Rd["y"]),
                "ic": ic_table(Rd, feats),
                "test_start": ts,
            }
    earned = {k: v for k, v in res["price_features"]["ic"].items() if k in base_feats and abs(v["ic_t"]) >= 2}
    res["earned_features"] = earned
    res["universe"] = {
        "companies": int(px.shape[1]),
        "first_date": str(px.index.min().date()),
        "last_date": str(px.index.max().date()),
    }
    Path(a.out).write_text(json.dumps(res, indent=2))

    lines = [
        "# Signal research: real NSE data, walk-forward and purged",
        "",
        f"Universe: {px.shape[1]} NSE stocks, {px.index.min().date()} to {px.index.max().date()}. Event: beat the equal-weight "
        "average over the next 20 trading days. Every number below is out of sample (expanding-window refit, 20-day purge).",
        "",
    ]
    for key, title in (("price_features", "Price, volume and sector features"), ("with_delivery", "Adding NSE delivery %")):
        if key not in res:
            continue
        r = res[key]
        lines += [
            f"## {title}",
            "",
            f"Test from {r['test_start']}: {r['origins']} origins, {r['n']:,} forecasts.",
            "",
            "| Model | Brier (lower is better) |",
            "|---|---|",
            f"| Constant base rate | {r['brier_constant']:.4f} |",
            f"| Logistic (L2) | {r['brier_logistic']:.4f} |",
            f"| Gradient-boosted trees | {r['brier_boosted']:.4f} |",
            "",
            "| Feature / model | Mean rank IC | t-stat | Origins |",
            "|---|---|---|---|",
        ]
        lines += [f"| {k} | {v['ic_mean']:+.4f} | {v['ic_t']:+.2f} | {v['n_origins']} |" for k, v in r["ic"].items()]
        lines.append("")
    lines += [
        "## Verdict",
        "",
        ("Features with |t| >= 2: " + ", ".join(f"{k} (t={v['ic_t']:+.2f})" for k, v in earned.items()))
        if earned
        else "No single feature clears |t| >= 2 out of sample; the desk keeps forecasts shrunk toward the base rate.",
        "",
    ]
    Path(a.report).write_text("\n".join(lines))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
