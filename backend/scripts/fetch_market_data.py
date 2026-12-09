"""Download public daily NSE prices (via yfinance) for ~50 large caps into the same layout
the desk's FixtureAdapter reads, so the whole pipeline can learn from and run on real data.

    python scripts/fetch_market_data.py [--start 2012-01-01] [--end 2025-12-31] [--out data/market]

Writes companies.csv (ticker + sector), prices.csv, and empty results/documents/feed files.
The organisers confirmed that live/public market data is allowed. The anonymised competition
dataset is never matched against this data: no de-anonymisation is attempted anywhere.
Downloaded data is NOT committed (see .gitignore); this script reproduces it.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

UNIVERSE = {
    "Financials": ["HDFCBANK", "ICICIBANK", "KOTAKBANK", "AXISBANK", "SBIN", "BAJFINANCE", "INDUSINDBK", "BAJAJFINSV"],
    "IT": ["TCS", "INFY", "WIPRO", "HCLTECH", "TECHM"],
    "FMCG": ["HINDUNILVR", "ITC", "NESTLEIND", "BRITANNIA", "DABUR", "MARICO", "TATACONSUM"],
    "Pharma": ["SUNPHARMA", "DRREDDY", "CIPLA", "LUPIN", "DIVISLAB"],
    "Autos": ["MARUTI", "M&M", "TATAMOTORS", "BAJAJ-AUTO", "HEROMOTOCO", "EICHERMOT"],
    "Energy": ["RELIANCE", "ONGC", "BPCL", "IOC", "NTPC", "POWERGRID", "GAIL"],
    "Realty": ["DLF", "GODREJPROP", "OBEROIRLTY"],
    "Metals": ["TATASTEEL", "HINDALCO", "JSWSTEEL", "VEDL", "COALINDIA", "NMDC"],
    "Industrials": ["LT", "ULTRACEMCO", "ASIANPAINT", "TITAN", "BHARTIARTL", "ADANIPORTS", "GRASIM"],
}


# wider universe for training (Nifty 100 + liquid midcaps); used with --wide
EXTRA = {
    "Financials": [
        "BANKBARODA",
        "PNB",
        "CANBK",
        "IDFCFIRSTB",
        "FEDERALBNK",
        "AUBANK",
        "CHOLAFIN",
        "SHRIRAMFIN",
        "MUTHOOTFIN",
        "HDFCLIFE",
        "SBILIFE",
        "ICICIPRULI",
        "ICICIGI",
        "LICHSGFIN",
        "PFC",
        "RECLTD",
        "M&MFIN",
        "BANDHANBNK",
    ],
    "IT": ["LTIM", "MPHASIS", "PERSISTENT", "COFORGE", "OFSS", "TATAELXSI"],
    "FMCG": ["GODREJCP", "COLPAL", "VBL", "UBL", "EMAMILTD", "JUBLFOOD", "TRENT", "DMART", "PAGEIND"],
    "Pharma": ["TORNTPHARM", "ZYDUSLIFE", "AUROPHARMA", "ALKEM", "BIOCON", "GLENMARK", "APOLLOHOSP", "IPCALAB"],
    "Autos": ["TVSMOTOR", "ASHOKLEY", "BOSCHLTD", "MOTHERSON", "BHARATFORG", "MRF", "BALKRISIND", "ESCORTS", "EXIDEIND"],
    "Energy": ["TATAPOWER", "ADANIGREEN", "ADANIENSOL", "PETRONET", "IGL", "HINDPETRO", "TORNTPOWER", "NHPC", "OIL"],
    "Realty": ["PRESTIGE", "PHOENIXLTD", "BRIGADE", "SOBHA"],
    "Metals": ["SAIL", "JINDALSTEL", "HINDZINC", "NATIONALUM", "APLAPOLLO"],
    "Industrials": [
        "SIEMENS",
        "ABB",
        "HAVELLS",
        "PIDILITIND",
        "BERGEPAINT",
        "SHREECEM",
        "AMBUJACEM",
        "ACC",
        "BEL",
        "HAL",
        "BHEL",
        "CUMMINSIND",
        "POLYCAB",
        "VOLTAS",
        "INDIGO",
        "CONCOR",
        "DIXON",
        "ADANIENT",
        "SRF",
        "UPL",
        "PIIND",
        "IDEA",
        "INDUSTOWER",
    ],
}


def main() -> None:
    import yfinance as yf

    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2012-01-01")
    ap.add_argument("--end", default="2025-12-31")
    ap.add_argument("--out", default="data/market")
    ap.add_argument("--wide", action="store_true", help="add ~100 more liquid NSE names for training")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    sector = {t: s for s, ts in UNIVERSE.items() for t in ts}
    if a.wide:
        sector.update({t: s for s, ts in EXTRA.items() for t in ts})
    syms = [t + ".NS" for t in sector]
    raw = yf.download(syms, start=a.start, end=a.end, progress=False, auto_adjust=True, group_by="column", threads=True)
    close, vol = raw["Close"], raw["Volume"]
    close = close.dropna(axis=1, thresh=int(0.8 * len(close)))
    rows = []
    for sym in close.columns:
        t = sym.replace(".NS", "")
        s = close[sym].dropna()
        v = vol[sym].reindex(s.index).fillna(0)
        rows += [(d.date().isoformat(), t, round(float(p), 2), int(x)) for d, p, x in zip(s.index, s.values, v.values)]
    prices = pd.DataFrame(rows, columns=["date", "company", "close", "volume"])
    prices.to_csv(out / "prices.csv", index=False)
    cos = sorted(prices["company"].unique())
    pd.DataFrame({"company": cos, "sector": [sector[c] for c in cos]}).to_csv(out / "companies.csv", index=False)
    pd.DataFrame(columns=["company", "quarter", "period_end", "revenue", "pat", "cfo"]).to_csv(out / "results.csv", index=False)
    (out / "documents.jsonl").write_text("")
    (out / "feed.jsonl").write_text("")
    (out / "SOURCE.json").write_text(
        json.dumps(
            {
                "source": "Yahoo Finance via yfinance (public daily prices)",
                "start": a.start,
                "end": a.end,
                "n_companies": len(cos),
                "n_rows": len(prices),
            },
            indent=2,
        )
    )
    print(f"wrote {len(prices)} rows for {len(cos)} companies to {out}")


if __name__ == "__main__":
    main()
