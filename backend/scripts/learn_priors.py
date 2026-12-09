"""Learn real-market priors and report an honest out-of-sample test.

    python scripts/fetch_market_data.py          # public NSE prices -> data/market (not committed)
    python scripts/learn_priors.py               # -> data/priors/market_priors.json (+ report)

1. Train feature weights on the TRAIN window (default <= 2019-12-31).
2. Walk-forward test on the later window with the desk's own backtest code, comparing the
   learned-weight composite with the research-prior (+1/-1) composite and constant base rate.
3. Refit on the full history and save the priors used at run time.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["DESK_USE_PRIORS"] = "0"  # never let an existing priors file leak into its own fit

from dataclasses import replace  # noqa: E402

from app.core.config import load_config  # noqa: E402
from app.forecast import backtest as bt_mod  # noqa: E402
from app.forecast import features, priors  # noqa: E402
from app.ingest.corpus import load_corpus  # noqa: E402


def backtest_window(corpus, cfg, start: str, weights):
    """Walk-forward Brier on origins >= start using given composite weights (None = research signs)."""
    features.WEIGHT_OVERRIDE = weights
    features._CACHE.clear()
    bt_mod._CACHE.clear()
    rep = bt_mod._compute(corpus, cfg)
    keep = [o for o in rep.origins if o >= start]
    return rep, keep


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/market")
    ap.add_argument("--train-end", default="2019-12-31")
    ap.add_argument("--out", default="data/priors/market_priors.json")
    a = ap.parse_args()
    cfg = load_config()
    data = Path(a.data)

    # 1) train-window fit
    train_cfg = replace(cfg, as_of=a.train_end)
    train = load_corpus(train_cfg, data_dir=data)
    features.WEIGHT_OVERRIDE = None
    P_train = features.build_panels(train, train_cfg)
    pri_train = priors.learn(P_train)

    # 2) out-of-sample walk-forward on the full history, scored on origins after train_end
    full = load_corpus(cfg, data_dir=data)
    res = {}
    for name, w in (("research_signs", None), ("learned_weights", pri_train["weights"])):
        rep, _ = backtest_window(full, cfg, a.train_end, w)
        import pandas as pd
        P = features.get_panels(full, cfg)
        rows = []
        for t0s in rep.origins:
            if t0s <= a.train_end:
                continue
            t0 = list(P.px.index).index(t0s)
            upto = t0 - cfg.forecast.horizon_days - bt_mod.PURGE_EXTRA
            b_hat, b, c, ntr = bt_mod.fit_calibration(P, upto)
            te = bt_mod.long_rows(P, [t0])
            for lam in (0.3, 0.5):
                te = te.assign(**{f"p{lam}": bt_mod._predict(te["S"], b, c, lam, cfg)})
            rows.append(te.assign(b=b))
        R = pd.concat(rows)
        res[name] = {"n": int(len(R)), "origins": int(R["i"].nunique()),
                     "brier_lam0.5": bt_mod.brier(R["p0.5"], R["y"]), "brier_lam0.3": bt_mod.brier(R["p0.3"], R["y"]),
                     "brier_constant": bt_mod.brier(R["b"], R["y"]), "brier_coin": 0.25,
                     "ic_mean": float(R.groupby("i").apply(lambda g: g["S"].rank().corr(g["fwd"].rank())).mean())}
    oos = res["learned_weights"]
    edge = oos["brier_constant"] - oos["brier_lam0.5"]
    lam_prior = 0.5 if edge > 0.0005 else (0.3 if oos["brier_constant"] - oos["brier_lam0.3"] > 0 else 0.0)

    # 3) final fit on all history
    features.WEIGHT_OVERRIDE = None
    features._CACHE.clear()
    P_full = features.build_panels(full, cfg)
    pri = priors.learn(P_full)
    pri.update(lam_prior=lam_prior, train_end=a.train_end, data_source=json.loads((data / "SOURCE.json").read_text()),
               out_of_sample=res, train_window_weights=pri_train["weights"],
               note="Coefficients only. Learned from public NSE daily prices; used as priors for generic price features.")
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(pri, indent=2))
    print(json.dumps({k: pri[k] for k in ("weights", "platt_c", "lam_prior", "n_rows", "base_rate")}, indent=2))
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
