"""Build the desk's REAL dataset from public internet sources, in the layout FixtureAdapter reads.

    python scripts/fetch_real_data.py [--out data/real] [--start 2023-01-01] [--news-days 60]

Sources (all public, no login, no paid feed, nothing confidential):
  * Daily NSE prices + volumes, quarterly income / cash-flow / balance-sheet lines and company profiles:
    Yahoo Finance via the open-source `yfinance` library.
  * Company and market headlines: Google News RSS search (headline, outlet, date only; we do not
    scrape article bodies).
  * RBI press releases: the Reserve Bank of India's official RSS feed.
  * Macro series: Nifty 50, India VIX, USD/INR, Brent crude (Yahoo Finance).

The organisers confirmed that public market data is allowed; only improper access to confidential
company information is forbidden. The output is a small, dated snapshot (see SOURCE.json); re-run
this script to refresh it. Outlet → source tier mapping lives in OUTLET_TIERS below.
"""

from __future__ import annotations

import argparse
import email.utils
import hashlib
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd
from defusedxml import ElementTree as ET  # untrusted RSS: no entity expansion / external entities

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.fetch_market_data import UNIVERSE

UA = {"User-Agent": "Mozilla/5.0 (StockSabha research script)"}
MACRO_TICKERS = {"^NSEI": "Nifty 50", "^INDIAVIX": "India VIX", "USDINR=X": "USD/INR", "BZ=F": "Brent crude (USD/bbl)"}

# outlet substring (lower-case) -> source_type used by the guard's tier table
OUTLET_TIERS = {
    "exchange_filing": ["bseindia", "nseindia", "bse ", "nse "],
    "regulator": ["reserve bank of india", "rbi.org", "sebi.gov", "pib", "press information bureau"],
    "newswire": [
        "economic times",
        "economictimes",
        "livemint",
        "mint",
        "business standard",
        "moneycontrol",
        "reuters",
        "bloomberg",
        "the hindu",
        "businessline",
        "financial express",
        "ndtv",
        "cnbc",
        "pti",
        "press trust",
        "times of india",
        "hindustan times",
        "indian express",
        "business today",
        "zee business",
        "fortune india",
        "outlook",
        "dd news",
        "et now",
        "the print",
        "theprint",
        "deccan herald",
        "news18",
        "forbes india",
        "india today",
        "firstpost",
        "scroll",
        "the wire",
        "financial times",
        "wall street journal",
        "nikkei",
    ],
    "social": ["linkedin", "twitter", "x.com", "reddit", "youtube", "facebook", "instagram", "telegram", "quora", "medium"],
}

# short search names; the longName from Yahoo is too formal for headline search
SEARCH_NAME = {
    "HDFCBANK": "HDFC Bank",
    "ICICIBANK": "ICICI Bank",
    "KOTAKBANK": "Kotak Mahindra Bank",
    "AXISBANK": "Axis Bank",
    "SBIN": "State Bank of India",
    "BAJFINANCE": "Bajaj Finance",
    "INDUSINDBK": "IndusInd Bank",
    "BAJAJFINSV": "Bajaj Finserv",
    "TCS": "TCS",
    "INFY": "Infosys",
    "WIPRO": "Wipro",
    "HCLTECH": "HCLTech",
    "TECHM": "Tech Mahindra",
    "HINDUNILVR": "Hindustan Unilever",
    "ITC": "ITC",
    "NESTLEIND": "Nestle India",
    "BRITANNIA": "Britannia",
    "DABUR": "Dabur",
    "MARICO": "Marico",
    "TATACONSUM": "Tata Consumer",
    "SUNPHARMA": "Sun Pharma",
    "DRREDDY": "Dr Reddy's",
    "CIPLA": "Cipla",
    "LUPIN": "Lupin",
    "DIVISLAB": "Divi's Laboratories",
    "MARUTI": "Maruti Suzuki",
    "M&M": "Mahindra & Mahindra",
    "TATAMOTORS": "Tata Motors",
    "BAJAJ-AUTO": "Bajaj Auto",
    "HEROMOTOCO": "Hero MotoCorp",
    "EICHERMOT": "Eicher Motors",
    "RELIANCE": "Reliance Industries",
    "ONGC": "ONGC",
    "BPCL": "BPCL",
    "IOC": "Indian Oil",
    "NTPC": "NTPC",
    "POWERGRID": "Power Grid",
    "GAIL": "GAIL",
    "DLF": "DLF",
    "GODREJPROP": "Godrej Properties",
    "OBEROIRLTY": "Oberoi Realty",
    "TATASTEEL": "Tata Steel",
    "HINDALCO": "Hindalco",
    "JSWSTEEL": "JSW Steel",
    "VEDL": "Vedanta",
    "COALINDIA": "Coal India",
    "NMDC": "NMDC",
    "LT": "Larsen & Toubro",
    "ULTRACEMCO": "UltraTech Cement",
    "ASIANPAINT": "Asian Paints",
    "TITAN": "Titan",
    "BHARTIARTL": "Bharti Airtel",
    "ADANIPORTS": "Adani Ports",
    "GRASIM": "Grasim",
}


def log(msg: str) -> None:
    print(msg, file=sys.stderr)


def tier_for(outlet: str) -> str:
    o = (outlet or "").lower()
    for t, keys in OUTLET_TIERS.items():
        if any(k in o for k in keys):
            return t
    return "aggregator"


def _get(url: str, timeout: int = 25) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def gnews(query: str, days: int) -> list[dict]:
    q = urllib.parse.quote(f"{query} when:{days}d")
    url = f"https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en"
    try:
        root = ET.fromstring(_get(url))
    except Exception as e:  # network hiccup: skip this query
        print(f"  ! news query failed ({query}): {e}")
        return []
    out = []
    for it in root.iter("item"):
        title = html.unescape(it.findtext("title") or "")
        outlet = (it.findtext("source") or "").strip()
        if outlet and title.endswith(" - " + outlet):
            title = title[: -len(outlet) - 3]
        try:
            ts = email.utils.parsedate_to_datetime(it.findtext("pubDate") or "").astimezone(UTC)
        except (TypeError, ValueError):  # undated item: cannot be placed before as_of, so skip it
            continue
        out.append({"headline": title.strip(), "source": outlet, "ts": ts.date().isoformat(), "link": it.findtext("link") or ""})
    return out


def _cr(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(f) else round(f / 1e7, 1)  # INR -> Rs crore


def _row(df: pd.DataFrame, names: list[str], col) -> float | None:
    for n in names:
        if n in df.index and col in df.columns:
            v = _cr(df.at[n, col])
            if v is not None:
                return v
    return None


def _fy_quarter(d: pd.Timestamp) -> str:
    fy = d.year + 1 if d.month > 3 else d.year
    q = {6: 1, 9: 2, 12: 3, 3: 4}.get(d.month, (d.month - 4) % 12 // 3 + 1)
    return f"Q{q} FY{fy % 100:02d}"


MONEY_FIELDS = ("revenue", "ebitda", "pat", "cfo", "receivables", "inventory", "total_debt", "net_worth", "other_income")


def fx_to_inr(currency: str | None, macro: pd.DataFrame | None):
    """Converter for one company's statements: identity for INR, else multiply by USD/INR at the period end.

    Some NSE listings (Infosys, for example) report to Yahoo in US dollars; without this their crore figures
    would be about 85x too small."""
    if not currency or currency.upper() == "INR":
        return lambda value, period_end: value
    if currency.upper() != "USD" or macro is None or "USDINR=X" not in macro.columns:
        raise ValueError(f"cannot convert {currency} statements to INR")
    rate = macro["USDINR=X"].dropna()

    def convert(value, period_end):
        if value is None:
            return None
        prior = rate[rate.index <= str(period_end)]
        return round(value * float(prior.iloc[-1] if len(prior) else rate.iloc[0]), 1)

    return convert


def fundamentals(tk, ticker: str, to_inr=None) -> list[dict]:
    """Quarterly results in Rs crore from Yahoo's statements (converted to INR when reported in another currency)."""
    to_inr = to_inr or (lambda value, period_end: value)
    try:
        inc, cf, bs = tk.quarterly_income_stmt, tk.quarterly_cashflow, tk.quarterly_balance_sheet
    except Exception as e:
        print(f"  ! fundamentals failed for {ticker}: {e}")
        return []
    rows = []
    for col in sorted(inc.columns):
        rev = _row(inc, ["Total Revenue", "Operating Revenue"], col)
        pat = _row(inc, ["Net Income", "Net Income Common Stockholders"], col)
        if rev is None or pat is None:
            continue
        rows.append(
            dict(
                company=ticker,
                quarter=_fy_quarter(pd.Timestamp(col)),
                period_end=pd.Timestamp(col).date().isoformat(),
                revenue=rev,
                ebitda=_row(inc, ["EBITDA", "Normalized EBITDA"], col),
                pat=pat,
                cfo=_row(cf, ["Operating Cash Flow", "Cash Flow From Continuing Operating Activities"], col),
                receivables=_row(bs, ["Accounts Receivable", "Receivables"], col),
                inventory=_row(bs, ["Inventory"], col),
                total_debt=_row(bs, ["Total Debt"], col),
                net_worth=_row(bs, ["Stockholders Equity", "Common Stock Equity"], col),
                other_income=_row(inc, ["Other Non Operating Income Expenses", "Other Income Expense"], col),
                promoter_pledge_pct=None,
            )
        )
    for r in rows:
        for k in MONEY_FIELDS:
            r[k] = to_inr(r[k], r["period_end"])
    return rows


WB_SERIES = {
    "FP.CPI.TOTL.ZG": "CPI inflation (annual %)",
    "NY.GDP.MKTP.KD.ZG": "real GDP growth (annual %)",
    "FR.INR.LEND": "bank lending rate (%)",
}


def official_docs(as_of: str, names: dict[str, str]) -> list[dict]:
    """SEBI press releases/orders (official RSS) and World Bank India macro series."""
    docs: list[dict] = []
    try:
        root = ET.fromstring(_get("https://www.sebi.gov.in/sebirss.xml"))
        for it in root.iter("item"):
            title = html.unescape(it.findtext("title") or "").strip()
            raw_d = (it.findtext("pubDate") or "").strip()
            try:
                d = datetime.strptime(raw_d[:12].strip(), "%d %b, %Y").date().isoformat()
            except ValueError:
                continue
            if not title or d > as_of:
                continue
            low = title.lower()
            co = next((t for t, n in names.items() if len(n) > 4 and n.split(" Limited")[0].lower() in low), None)
            docs.append(
                dict(
                    doc_type="filing" if co else "macro",
                    company=co,
                    date=d,
                    title=f"SEBI: {title[:120]}",
                    source="Securities and Exchange Board of India (official RSS)",
                    text=f"SEBI published on {d}: {title}. Link: {it.findtext('link') or ''}",
                )
            )
    except Exception as e:
        print(f"  ! SEBI feed failed: {e}")
    bits = []
    for code, label in WB_SERIES.items():
        try:
            js = json.loads(_get(f"https://api.worldbank.org/v2/country/IND/indicator/{code}?format=json&per_page=6"))
            pts = [(r["date"], r["value"]) for r in js[1] if r.get("value") is not None][:3]
            if pts:
                bits.append(f"India {label}: " + ", ".join(f"{v:.1f} in {y}" for y, v in pts))
        except Exception as e:
            print(f"  ! World Bank {code} failed: {e}")
    if bits:
        docs.append(
            dict(
                doc_type="macro",
                company=None,
                date=as_of,
                title="India macro indicators (World Bank)",
                source="World Bank Open Data API",
                text="; ".join(bits) + ".",
            )
        )
    return docs


def company_events(tk, t: str, name: str, as_of: str) -> list[dict]:
    """Upcoming results date + consensus, dividends paid in the last year, and analyst rating counts
    (worded as positive/neutral/negative so no advice language enters the corpus)."""
    docs: list[dict] = []
    try:
        cal = tk.calendar or {}
        ed = cal.get("Earnings Date")
        ed = ed[0] if isinstance(ed, list) and ed else ed
        if ed:
            bits = [f"{name} is next scheduled to report results on {ed}"]
            if cal.get("Revenue Average"):
                bits.append(f"the analyst consensus for quarterly revenue is Rs {cal['Revenue Average'] / 1e7:,.0f} Cr")
            docs.append(
                dict(
                    doc_type="filing",
                    company=t,
                    date=as_of,
                    title=f"{t}: results calendar",
                    source="Yahoo Finance earnings calendar",
                    text="; ".join(bits) + ".",
                )
            )
    except Exception as e:  # yfinance calendar is best-effort
        log(f"  {t}: no results calendar ({type(e).__name__})")
    try:
        dv = tk.dividends
        if dv is not None and len(dv):
            dv.index = dv.index.tz_localize(None)
            last = dv[dv.index > pd.Timestamp(as_of) - pd.Timedelta(days=365)]
            if len(last):
                docs.append(
                    dict(
                        doc_type="filing",
                        company=t,
                        date=as_of,
                        title=f"{t}: dividends",
                        source="Yahoo Finance corporate actions",
                        text=f"{name} paid dividends totalling Rs {last.sum():,.2f} per share over the last 12 months "
                        f"({len(last)} payment(s), latest on {last.index.max().date()}).",
                    )
                )
    except Exception as e:
        log(f"  {t}: no dividend history ({type(e).__name__})")
    try:
        rec = tk.recommendations
        if rec is not None and len(rec):
            r = rec.iloc[0]
            pos, neu, neg = (
                int(r.get("strongBuy", 0) + r.get("buy", 0)),
                int(r.get("hold", 0)),
                int(r.get("sell", 0) + r.get("strongSell", 0)),
            )
            if pos + neu + neg:
                docs.append(
                    dict(
                        doc_type="news",
                        company=t,
                        date=as_of,
                        title=f"{t}: analyst ratings summary",
                        source="Yahoo Finance analyst ratings (aggregated)",
                        text=f"Of {pos + neu + neg} sell-side analysts covering {name}, {pos} have positive ratings, "
                        f"{neu} neutral and {neg} negative (current month).",
                    )
                )
    except Exception as e:
        log(f"  {t}: no analyst ratings ({type(e).__name__})")
    return docs


def _did(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode(), usedforsecurity=False).hexdigest()[:8]


def fetch_prices(yf, out: Path, start: str, end: str, sector: dict[str, str]) -> tuple[pd.DataFrame, str, pd.DataFrame]:
    """Adjusted closes and volumes; writes prices.csv and macro.csv. Returns (prices, as_of, macro)."""
    print("prices …")
    raw = yf.download(
        [t + ".NS" for t in sector] + list(MACRO_TICKERS),
        start=start,
        end=end,
        progress=False,
        auto_adjust=True,
        group_by="column",
        threads=True,
    )
    close, vol = raw["Close"], raw["Volume"]
    rows = []
    for sym in close.columns:
        if sym in MACRO_TICKERS:
            continue
        s = close[sym].dropna()
        if len(s) < 0.8 * close[sym].shape[0] * 0.9:
            print(f"  ! dropping {sym}: too few prices")
            continue
        v = vol[sym].reindex(s.index).fillna(0)
        rows += [
            (d.date().isoformat(), sym.replace(".NS", ""), round(float(p), 2), int(x))
            for d, p, x in zip(s.index, s.values, v.values, strict=True)
        ]
    prices = pd.DataFrame(rows, columns=["date", "company", "close", "volume"])
    # keep only dates where most names traded (drops a partial last bar)
    counts = prices.groupby("date")["company"].count()
    prices = prices[prices["date"].isin(counts[counts >= 0.9 * counts.max()].index)]
    prices.to_csv(out / "prices.csv", index=False)
    macro = close[[c for c in MACRO_TICKERS if c in close.columns]].dropna(how="all")
    macro.index = [d.date().isoformat() for d in macro.index]
    macro.rename(columns=MACRO_TICKERS).round(2).to_csv(out / "macro.csv", index_label="date")
    return prices, str(prices["date"].max()), macro


def fetch_companies(yf, out: Path, cos: list[str], sector: dict[str, str], as_of: str, macro: pd.DataFrame | None = None):
    """Names, business profiles, quarterly fundamentals and corporate events; writes companies.csv and results.csv."""
    print("profiles + fundamentals …")
    names, docs, results = {}, [], []
    for t in cos:
        tk = yf.Ticker(t + ".NS")
        try:
            info = tk.info or {}
        except Exception:
            info = {}
        names[t] = info.get("longName") or SEARCH_NAME.get(t, t)
        summ = (info.get("longBusinessSummary") or "").strip()
        if summ:
            docs.append(
                dict(
                    doc_type="profile",
                    company=t,
                    date=as_of,
                    title=f"{names[t]}: business profile",
                    source="Yahoo Finance company profile",
                    text=summ[:1500],
                )
            )
        results += fundamentals(tk, t, fx_to_inr(info.get("financialCurrency"), macro))
        docs += company_events(tk, t, names[t], as_of)
        time.sleep(0.3)
    pd.DataFrame({"company": cos, "sector": [sector[c] for c in cos], "name": [names[c] for c in cos]}).to_csv(
        out / "companies.csv", index=False
    )
    res = pd.DataFrame(results)
    res.to_csv(out / "results.csv", index=False)
    return names, docs, res


def market_snapshot(macro: pd.DataFrame, as_of: str) -> list[dict]:
    """One code-written document with each macro series and its 20-day change."""
    m = macro.rename(columns=MACRO_TICKERS).ffill()
    m = m[m.index <= as_of]
    if len(m) <= 21:
        return []
    last, prev = m.iloc[-1], m.iloc[-21]
    bits = [
        f"{col} at {last[col]:,.2f} ({(last[col] / prev[col] - 1) * 100:+.1f}% over 20 trading days)"
        for col in m.columns
        if pd.notna(last[col]) and pd.notna(prev[col]) and prev[col]
    ]
    text = f"Market snapshot as of {as_of}: " + "; ".join(bits) + "."
    return [
        dict(doc_type="macro", company=None, date=as_of, title="Market snapshot", source="Yahoo Finance market data", text=text)
    ]


def rbi_press_releases(as_of: str) -> list[dict]:
    """Recent RBI press releases from the official RSS feed, up to as_of."""
    docs: list[dict] = []
    try:
        root = ET.fromstring(_get("https://www.rbi.org.in/pressreleases_rss.xml"))
    except Exception as e:
        print(f"  ! RBI feed failed: {e}")
        return docs
    for it in list(root.iter("item"))[:40]:
        title = html.unescape(it.findtext("title") or "").strip()
        desc = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(it.findtext("description") or ""))).strip()
        try:
            d = email.utils.parsedate_to_datetime(it.findtext("pubDate") or "").date().isoformat()
        except (TypeError, ValueError):
            continue
        if d <= as_of:
            docs.append(
                dict(
                    doc_type="macro",
                    company=None,
                    date=d,
                    title=f"RBI: {title}",
                    source="Reserve Bank of India press release",
                    text=f"{title}. {desc[:900]}",
                )
            )
    return docs


MACRO_QUERIES = ["RBI repo rate monetary policy", "India CPI inflation", "Sensex Nifty market today", "FPI flows India equities"]


def _feed_item(n: dict, company: str | None) -> dict:
    return dict(
        item_id=f"N{_did(n['headline'], n['source'])}",
        ts=n["ts"],
        source_type=tier_for(n["source"]),
        source=n["source"] or "unknown outlet",
        company=company,
        headline=n["headline"],
        body=f"{n['headline']} (reported by {n['source'] or 'unknown outlet'} on {n['ts']}).",
        added_by="dataset",
    )


def fetch_news(cos: list[str], names: dict[str, str], as_of: str, days: int) -> list[dict]:
    """Macro and per-company headlines (headline, outlet, date only), de-duplicated, none after as_of."""
    print("news …")
    feed: list[dict] = []
    seen: set[str] = set()

    def add(items, company):
        for n in items:
            key = re.sub(r"\W+", " ", n["headline"].lower()).strip()
            if n["headline"] and key not in seen and n["ts"] <= as_of:
                seen.add(key)
                feed.append(_feed_item(n, company))

    for q in MACRO_QUERIES:
        add(gnews(q, days)[:12], None)
        time.sleep(1.0)
    for t in cos:
        nm = SEARCH_NAME.get(t, names[t])
        toks = {w.lower() for w in re.findall(r"[A-Za-z&']{3,}", nm)} | {t.lower()}
        items = [n for n in gnews(f'"{nm}" shares', days) if any(w in n["headline"].lower() for w in toks)][:10]
        add(items, t)
        time.sleep(1.0)
    return feed


def write_jsonl(path: Path, rows: list[dict]) -> None:
    with open(path, "w") as f:
        for x in rows:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")


def source_manifest(as_of: str, start: str, counts: dict[str, int]) -> dict:
    return {
        "dataset": "market",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "as_of": as_of,
        "price_start": start,
        **counts,
        "sources": {
            "prices, fundamentals, profiles, macro series": "Yahoo Finance via yfinance (public)",
            "headlines": "Google News RSS search (headline, outlet and date only)",
            "rbi": "Reserve Bank of India press-release RSS (official)",
            "sebi": "SEBI press releases and orders RSS (official)",
            "world_bank": "World Bank Open Data API (India CPI, GDP growth, lending rate)",
        },
        "notes": "Snapshot of public data for an educational demo. Not investment advice. Prices are adjusted closes.",
    }


def main() -> None:
    """Fetch the public snapshot: prices, fundamentals, documents and headlines, then write data/real."""
    import yfinance as yf

    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/real")
    ap.add_argument("--start", default="2023-01-01")
    ap.add_argument("--news-days", type=int, default=60)
    ap.add_argument("--skip-news", action="store_true")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    end = (date.today() + timedelta(days=1)).isoformat()
    sector = {t: s for s, ts in UNIVERSE.items() for t in ts}

    prices, as_of, macro = fetch_prices(yf, out, a.start, end, sector)
    cos = sorted(prices["company"].unique())
    names, docs, res = fetch_companies(yf, out, cos, sector, as_of, macro)
    print("macro …")
    docs += market_snapshot(macro, as_of) + rbi_press_releases(as_of) + official_docs(as_of, names)
    feed = [] if a.skip_news else fetch_news(cos, names, as_of, a.news_days)
    write_jsonl(out / "feed.jsonl", sorted(feed, key=lambda x: (x["ts"], x["item_id"])))
    write_jsonl(out / "documents.jsonl", docs)
    counts = {
        "n_companies": len(cos),
        "n_price_rows": len(prices),
        "n_result_rows": len(res),
        "n_documents": len(docs),
        "n_feed_items": len(feed),
    }
    src = source_manifest(as_of, a.start, counts)
    (out / "SOURCE.json").write_text(json.dumps(src, indent=2))
    print(json.dumps(src, indent=2))


if __name__ == "__main__":
    main()
