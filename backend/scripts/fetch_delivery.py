"""Download NSE's public daily bhavcopy ("sec_bhavdata_full") and keep delivery data for our universe.

    python scripts/fetch_delivery.py --start 2023-06-01 --companies data/market_wide/companies.csv \
        --out data/market_wide/delivery.csv

Delivery % = share of traded quantity that was actually delivered (not squared off intraday); a
classic Indian-market measure of conviction buying. Source: NSE archives, one public CSV per trading
day. Requests are spaced ~0.7 s apart; holidays return 404 and are skipped. Resumable: dates already
in --out are not fetched again.
"""

from __future__ import annotations

import argparse
import io
import sys
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

import pandas as pd

URL = "https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{d}.csv"
UA = {"User-Agent": "Mozilla/5.0 (StockSabha research script)"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2023-06-01")
    ap.add_argument("--end", default=date.today().isoformat())
    ap.add_argument("--companies", default="data/market_wide/companies.csv")
    ap.add_argument("--out", default="data/market_wide/delivery.csv")
    ap.add_argument("--sleep", type=float, default=0.7)
    a = ap.parse_args()
    universe = set(pd.read_csv(a.companies)["company"])
    out = Path(a.out)
    have = set(pd.read_csv(out)["date"]) if out.exists() else set()
    frames = [pd.read_csv(out)] if out.exists() else []
    days = [d for d in pd.bdate_range(a.start, a.end) if d.date().isoformat() not in have]
    print(f"{len(days)} business days to fetch for {len(universe)} companies", flush=True)
    for i, d in enumerate(days):
        url = URL.format(d=d.strftime("%d%m%Y"))
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25) as r:
                raw = r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code != 404:
                print(f"  {d.date()} HTTP {e.code}", flush=True)
            time.sleep(a.sleep)
            continue
        except Exception as e:  # network blip: skip, the run is resumable
            print(f"  {d.date()} {type(e).__name__}", flush=True)
            time.sleep(a.sleep * 3)
            continue
        df = pd.read_csv(io.StringIO(raw), skipinitialspace=True)
        df.columns = [c.strip() for c in df.columns]
        df = df[(df["SERIES"].str.strip() == "EQ") & (df["SYMBOL"].str.strip().isin(universe))]
        frames.append(
            pd.DataFrame(
                {
                    "date": d.date().isoformat(),
                    "company": df["SYMBOL"].str.strip(),
                    "deliv_pct": pd.to_numeric(df["DELIV_PER"], errors="coerce"),
                    "deliv_qty": pd.to_numeric(df["DELIV_QTY"], errors="coerce"),
                    "trades": pd.to_numeric(df["NO_OF_TRADES"], errors="coerce"),
                }
            )
        )
        if i % 50 == 0:
            print(f"  {i}/{len(days)} {d.date()}", flush=True)
            pd.concat(frames).to_csv(out, index=False)  # checkpoint
        time.sleep(a.sleep)
    res = pd.concat(frames).drop_duplicates(["date", "company"]).sort_values(["date", "company"]) if frames else pd.DataFrame()
    res.to_csv(out, index=False)
    print(f"wrote {len(res)} rows, {res['date'].nunique() if len(res) else 0} days to {out}")


if __name__ == "__main__":
    sys.exit(main())
