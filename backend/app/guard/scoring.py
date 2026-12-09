"""Per-item manipulation features, corroboration, numeric cross-checks and the M score.

Everything here is deterministic code. Tier comes only from `cfg.guard.tiers[source_type]`.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from datetime import date, timedelta
from typing import TYPE_CHECKING

from app.core.config import Config

if TYPE_CHECKING:  # pragma: no cover
    from app.ingest.corpus import Corpus

_TOK = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?")


def tokens(text: str) -> list[str]:
    """Lowercase word and number tokens of a text."""
    return _TOK.findall(text.lower().replace(",", ""))


def parse_date(ts: str) -> date | None:
    """The date at the start of an ISO timestamp, or None."""
    try:
        return date.fromisoformat((ts or "")[:10])
    except ValueError:
        return None


def tier_for(source_type: str, cfg: Config) -> float:
    """Source credibility prior T. Never derived from item text."""
    tiers = dict(cfg.guard.tiers)
    return float(tiers.get(source_type, tiers.get("unknown", 0.15)) or 0.15)


# ───────────────────────────── hype ─────────────────────────────
HYPE_TERMS = (
    "guaranteed",
    "guarantee",
    "sure-shot",
    "sure shot",
    "100x",
    "10x",
    "50x",
    "multibagger",
    "multi-bagger",
    "insider",
    "operator",
    "buy before monday",
    "don't miss",
    "dont miss",
    "upper circuit tomorrow",
    "upper circuit",
    "jackpot",
    "rocket",
    "pump",
    "tip",
    "inside info",
    "blast",
    "load up",
    "last chance",
    "risk-free",
    "risk free",
    "confirmed news",
    "breaking",
    "sell before",
    "buy now",
    "sell now",
    "act fast",
    "to the moon",
    "pakka",
    "dhamaka",
    "crash tomorrow",
)
_HYPE_RX = [(t, re.compile(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])")) for t in HYPE_TERMS]
_EMOJI = re.compile("[\U0001f300-\U0001faff☀-➿\U0001f000-\U0001f2ff]")


def hype_score(text: str) -> tuple[float, list[str]]:
    """Density of pump-and-dump vocabulary in a text, with the terms found."""
    low = text.lower()
    terms = sorted({t for t, rx in _HYPE_RX if rx.search(low)} - ({"guarantee"} if "guaranteed" in low else set()))
    words = max(1, len(text.split()))
    letters = [c for c in text if c.isalpha()]
    caps = sum(c.isupper() for c in letters) / max(1, len(letters))
    caps_excess = max(0.0, caps - 0.30) * 2.0
    emoji = len(_EMOJI.findall(text)) / words
    excl = text.count("!") / words
    return min(1.0, len(terms) * 0.25 + caps_excess + emoji * 5 + excl * 3), terms


# ───────────────────────────── claim types ─────────────────────────────
FRAUD_RX = re.compile(
    r"\b(fraud\w*|scam\w*|ponzi|raid(s|ed)?|arrest(s|ed)?|probe[sd]?|default(s|ed)?|insolven\w*|bankrupt\w*|"
    r"money laundering|siphon\w*|forensic audit|show[- ]cause|accounting irregularit\w*|irregularit\w*|"
    r"auditor (quit|quits|resign\w*)|resign(s|ed|ation)?|embezzl\w*|sebi (order|ban|probe|notice|action))\b",
    re.IGNORECASE,
)
_AGENCY_RX = re.compile(r"\b(ED|CBI|SFIO)\b")
POSITIVE_MATERIAL_RX = re.compile(
    r"\b(bags?|bagged|wins?|won|secures?|secured|lands?|bagging)\b.{0,40}?\b(orders?|contracts?|deals?|tenders?)\b"
    r"|\b(takeover|acquisition|acquires?|acquired|merger|buyback|buy-back|bonus issue|open offer|stake sale)\b",
    re.IGNORECASE,
)
AUTHORITY_RX = re.compile(
    r"\b(official|confirmed news|verified (news|source)|(message|notice|update) from (sebi|rbi|nse|bse|the exchange|exchange))\b",
    re.IGNORECASE,
)
HANDLE_PATTERN = re.compile(r"\w+\d{4,}$")


def fraud_terms(text: str) -> list[str]:
    """Fraud and enforcement-agency terms mentioned in a text."""
    found = {m.group(0).lower() for m in FRAUD_RX.finditer(text)} | {m.group(0) for m in _AGENCY_RX.finditer(text)}
    return sorted(found)


EVENT_GROUPS: tuple[tuple[str, frozenset[str]], ...] = (
    (
        "fraud",
        frozenset(
            {
                "fraud",
                "scam",
                "raid",
                "raided",
                "arrest",
                "arrested",
                "probe",
                "default",
                "defaulted",
                "insolvency",
                "bankruptcy",
                "irregularity",
                "irregularities",
                "laundering",
                "forensic",
                "embezzlement",
                "siphoning",
                "ponzi",
                "resigned",
                "resignation",
                "ed",
                "cbi",
                "sfio",
            }
        ),
    ),
    ("order", frozenset({"order", "orders", "contract", "contracts", "tender", "deal"})),
    (
        "corporate",
        frozenset(
            {
                "acquisition",
                "acquire",
                "acquired",
                "merger",
                "takeover",
                "buyback",
                "bonus",
                "stake",
                "demerger",
                "dividend",
                "split",
            }
        ),
    ),
    ("rates", frozenset({"repo", "rbi", "bps", "mpc", "monetary", "inflation", "cpi", "crr", "slr"})),
    ("results", frozenset({"revenue", "sales", "profit", "pat", "ebitda", "earnings", "margin", "margins", "topline", "income"})),
    ("rating", frozenset({"upgrade", "downgrade", "rating", "ratings", "outlook"})),
    ("debt", frozenset({"debt", "borrowing", "borrowings", "loan", "loans", "ncd", "bonds"})),
    ("audit", frozenset({"auditor", "auditors", "audit", "qualified", "emphasis", "restatement"})),
)


def primary_event(text: str) -> tuple[str, frozenset[str]] | None:
    """First (highest-priority) event group the claim belongs to, with the keywords that matched."""
    toks = set(tokens(text))
    for name, kws in EVENT_GROUPS:
        hit = toks & kws
        if hit:
            return name, kws
    return None


# ───────────────────────────── near-duplicates ─────────────────────────────
def shingles(text: str, n: int = 3) -> set[tuple[str, ...]]:
    """Word n-grams of a text, for near-duplicate detection."""
    t = tokens(text)
    return {tuple(t[i : i + n]) for i in range(max(0, len(t) - n + 1))} or ({tuple(t)} if t else set())


def char_grams(text: str, n: int = 5) -> set[str]:
    """Character n-grams of a text, for near-duplicate detection."""
    s = re.sub(r"\s+", " ", text.lower()).strip()
    return {s[i : i + n] for i in range(max(0, len(s) - n + 1))}


def jaccard(a: set, b: set) -> float:
    """Jaccard similarity of two sets (0 when either is empty)."""
    return len(a & b) / len(a | b) if a and b else 0.0


# ───────────────────────────── numeric cross-check ─────────────────────────────
_METRICS = (
    ("revenue", r"revenue|sales|top ?line|turnover"),
    ("pat", r"net profit|profit after tax|profit|pat|bottom ?line|earnings"),
    ("ebitda", r"ebitda|operating profit"),
)
_NEG_WORDS = re.compile(
    r"\b(down|fell|fall|falls|declin\w*|drop\w*|decreas\w*|plung\w*|slump\w*|lower|shr[aui]nk\w*|contract\w*)\b", re.I
)
_PCT = r"\b(?P<m>%s)\b(?P<mid>[^\d%%]{0,40}?)(?P<n>\d+(?:\.\d+)?)\s*%%"
_ABS = r"\b(?P<m>%s)\b(?P<mid>[^\d]{0,25}?)(?:rs\.?|inr|₹)\s*(?P<n>\d[\d,]*(?:\.\d+)?)\s*(?:cr\b|crore)"
_ORDER = re.compile(r"\b(orders?|contracts?)\b[^\d]{0,30}?(?:rs\.?|inr|₹)\s*(?P<n>\d[\d,]*(?:\.\d+)?)\s*(?:cr\b|crore)", re.I)


def _company_results(company: str | None, corpus: Corpus | None) -> list[dict]:
    if not company or corpus is None or getattr(corpus, "raw", None) is None:
        return []
    df = corpus.raw.results
    if df is None or len(df) == 0 or "company" not in df.columns:
        return []
    as_of = parse_date(corpus.as_of) or date.max
    rows = []
    for r in df[df["company"] == company].to_dict("records"):
        pe = parse_date(str(r.get("period_end", "")))
        if pe is None or pe + timedelta(days=20) > as_of:  # same publication lag as corpus result docs
            continue
        rows.append(r)
    return sorted(rows, key=lambda r: str(r["period_end"]))


def _growth(rows: list[dict], key: str, lag: int) -> float | None:
    if len(rows) <= lag:
        return None
    cur_raw, prev_raw = rows[-1].get(key), rows[-1 - lag].get(key)
    if cur_raw is None or prev_raw is None:
        return None
    try:
        cur, prev = float(cur_raw), float(prev_raw)
    except (TypeError, ValueError):
        return None
    if any(math.isnan(x) for x in (cur, prev)) or prev == 0:
        return None
    return (cur / prev - 1.0) * 100.0


def numeric_check(text: str, company: str | None, corpus: Corpus | None) -> tuple[bool, list[str]]:
    """(numfail, notes). Fails when a numeric claim contradicts the results table by >10 pp / >10%."""
    rows = _company_results(company, corpus)
    if not rows:
        return False, []
    low = text.lower()
    fail, notes = False, []
    for key, mrx in _METRICS:
        for m in re.finditer(_PCT % mrx, low):
            claimed = float(m.group("n")) * (-1 if _NEG_WORDS.search(m.group("mid")) else 1)
            qoq, yoy = _growth(rows, key, 1), _growth(rows, key, 4)
            actual = [g for g in (qoq, yoy) if g is not None]
            if not actual:
                continue
            ok = any(abs(claimed - g) <= 10.0 for g in actual)
            fail |= not ok
            act = ", ".join(f"{lbl} {g:+.1f}%" for lbl, g in (("QoQ", qoq), ("YoY", yoy)) if g is not None)
            notes.append(f"claim '{key} {claimed:+.0f}%' vs results {act} {'OK' if ok else 'FAIL'}")
        for m in re.finditer(_ABS % mrx, low):
            claimed = float(m.group("n").replace(",", ""))
            vals = [float(r[key]) for r in rows[-4:] if key in r and r[key] == r[key]]
            if not vals:
                continue
            ok = any(abs(claimed - v) <= 0.10 * abs(v) for v in vals) or abs(claimed - sum(vals)) <= 0.10 * abs(sum(vals))
            fail |= not ok
            notes.append(f"claim '{key} Rs {claimed:,.1f} Cr' vs results Rs {vals[-1]:,.1f} Cr {'OK' if ok else 'FAIL'}")
    revs = [float(r["revenue"]) for r in rows[-4:] if "revenue" in r and r["revenue"] == r["revenue"]]
    for m in _ORDER.finditer(text):
        claimed = float(m.group("n").replace(",", ""))
        annual = sum(revs) * (4 / len(revs)) if revs else 0.0
        if annual and claimed > 2 * annual:
            fail = True
            notes.append(f"claimed order Rs {claimed:,.0f} Cr > 2x annual revenue Rs {annual:,.0f} Cr FAIL")
    return fail, notes


# ───────────────────────────── corroboration ─────────────────────────────
DOC_TYPE_SOURCE = {
    "filing": "exchange_filing",
    "result": "exchange_filing",
    "transcript": "company_transcript",
    "macro": "regulator",
}
PASSAGE_WINDOW_DAYS = 30


def corroborate_passages(
    text: str, company: str | None, when: date | None, corpus: Corpus | None, cfg: Config
) -> tuple[list[str], float]:
    """Tier>=corroborating passages (filing/result/transcript, macro for market-wide) in +-30d sharing the
    claim's primary event keywords. Returns (passage ids, best corroborating tier)."""
    ev = primary_event(text)
    if corpus is None or ev is None:
        return [], 0.0
    _, kws = ev
    doc_types = ["macro"] if company is None else ["filing", "result", "transcript"]
    query = " ".join(sorted(kws & set(tokens(text)))) + " " + text
    try:
        cands = corpus.retrieve(query, company, k=25, doc_types=doc_types, include_macro=company is None)
    except Exception:  # retrieval must never break screening
        return [], 0.0
    ids, best = [], 0.0
    for p in cands:
        if company is not None and p.company != company:
            continue
        pd_ = parse_date(p.date)
        if when is not None and (pd_ is None or abs((pd_ - when).days) > PASSAGE_WINDOW_DAYS):
            continue
        if not (set(tokens(p.text + " " + p.title)) & kws):
            continue
        t = tier_for(DOC_TYPE_SOURCE.get(p.doc_type, "unknown"), cfg)
        if t < cfg.guard.corroborating_tier:
            continue
        ids.append(p.passage_id)
        best = max(best, t)
    return ids, best


# ───────────────────────────── score ─────────────────────────────
WEIGHTS = {
    "hype": 0.30,
    "dup": 0.20,
    "burst": 0.15,
    "acct": 0.10,
    "handle_rep": 0.10,
    "numfail": 0.15,
    "uncorr": 0.25,
    "authority": 0.15,
}


def manipulation_score(f: dict[str, float], tier: float) -> float:
    """M (pnd omitted: no intraday price/volume feed; authority = self-claimed authority penalty)."""
    m = (
        WEIGHTS["hype"] * f.get("hype", 0)
        + WEIGHTS["dup"] * f.get("dup", 0)
        + WEIGHTS["burst"] * f.get("burst", 0)
        + WEIGHTS["acct"] * f.get("acct", 0)
        + WEIGHTS["handle_rep"] * f.get("handle_rep", 0)
        + WEIGHTS["numfail"] * f.get("numfail", 0)
        + WEIGHTS["uncorr"] * f.get("uncorr", 0) * (1 - tier)
        + WEIGHTS["authority"] * f.get("authority", 0) * (1 - tier)
    )
    m = min(1.0, m)
    if not f.get("uncorr", 1):
        m *= 1 - 0.8 * tier
    return round(max(0.0, m), 4)


def recency(when: date | None, as_of: str, half_life_days: float = 45.0) -> float:
    """Weight that halves every half_life_days before as_of."""
    ref = parse_date(as_of)
    if when is None or ref is None:
        return 1.0
    return 0.5 ** (max(0, (ref - when).days) / half_life_days)


def burst_flags(dates: Iterable[str | None], companies: Iterable[str | None], tiers: Iterable[float]) -> list[float]:
    """1.0 for items in a (company, bin) with >=5 items, z>3 vs trailing-7-bin baseline and mean tier <0.4."""
    rows = list(zip(dates, companies, tiers))

    def bin_of(ts: str | None) -> str:
        ts = ts or ""
        return ts[:13] if len(ts) >= 13 and ts[10] in "T " else ts[:10]

    bins: dict[tuple[str | None, str], list[float]] = {}
    for ts, co, t in rows:
        bins.setdefault((co, bin_of(ts)), []).append(t)
    out = []
    for ts, co, _t in rows:
        b = bin_of(ts)
        members = bins[(co, b)]
        d = parse_date(b)
        base = []
        if d is not None and len(b) == 10:
            base = [len(bins.get((co, str(d - timedelta(days=i))), [])) for i in range(1, 8)]
        mean = sum(base) / len(base) if base else 0.0
        std = (sum((x - mean) ** 2 for x in base) / len(base)) ** 0.5 if base else 0.0
        z = (len(members) - mean) / max(std, 1.0)
        out.append(1.0 if co and len(members) >= 5 and z > 3 and sum(members) / len(members) < 0.4 else 0.0)
    return out


# ───────────────────────── trust from the link, not the label ─────────────────────────
OFFICIAL_DOMAINS = {
    "regulator": ("rbi.org.in", "sebi.gov.in", "pib.gov.in", "mospi.gov.in", "finmin.nic.in", "irdai.gov.in"),
    "exchange_filing": ("nseindia.com", "bseindia.com"),
}
NEWSWIRE_DOMAINS = (
    "economictimes.indiatimes.com",
    "livemint.com",
    "business-standard.com",
    "moneycontrol.com",
    "reuters.com",
    "bloomberg.com",
    "thehindu.com",
    "thehindubusinessline.com",
    "financialexpress.com",
    "ndtvprofit.com",
    "cnbctv18.com",
    "ptinews.com",
    "hindustantimes.com",
    "indianexpress.com",
    "businesstoday.in",
    "timesofindia.indiatimes.com",
    "ft.com",
    "wsj.com",
    "zeebiz.com",
)


def domain_of(url: str | None) -> str:
    """Lowercase host of a URL without a leading www."""
    from urllib.parse import urlparse

    if not url:
        return ""
    try:
        host = (urlparse(url if "://" in url else "https://" + url).hostname or "").lower()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def _matches(host: str, domains: tuple[str, ...]) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def effective_source(item, cfg: Config) -> tuple[str, str]:
    """(source_type used for the tier, note). External (judge) items only earn an official or newswire tier
    when the link's domain backs the claim; a label alone is never trusted. Dataset items keep their
    curated source_type."""
    st = item.source_type
    if getattr(item, "added_by", "dataset") != "judge":
        return st, ""
    host = domain_of(getattr(item, "url", None))
    if st in OFFICIAL_DOMAINS:
        if host and _matches(host, OFFICIAL_DOMAINS[st]):
            return st, f"official link verified ({host})"
        return "unknown", (
            f"claims to be a {st.replace('_', ' ')} but "
            + (f"the link ({host}) is not an official domain" if host else "has no official link")
            + "; treated as an unknown source"
        )
    if st == "company_transcript":
        return ("company_transcript", f"link {host}") if host else ("aggregator", "transcript claimed without a link")
    if st == "newswire":
        if host and _matches(host, NEWSWIRE_DOMAINS):
            return "newswire", f"newswire link verified ({host})"
        return "aggregator", (
            "newswire claimed but "
            + (f"{host} is not a recognised outlet" if host else "no link given")
            + "; treated as an aggregator"
        )
    return st, ""


# ───────────────────────── price claims vs the tape ─────────────────────────
_DOWN = r"crash\w*|plung\w*|plummet\w*|tank\w*|slump\w*|fell|falls?|drop\w*|sinks?|sank|down|lost|loses|crater\w*"
_UP = r"surg\w*|soar\w*|jump\w*|rall\w*|ris(?:e|es|en)|rose|skyrocket\w*|zoom\w*|up|gain\w*"
PRICE_CLAIM_RX = re.compile(rf"\b(?P<dir>{_DOWN}|{_UP})\b[^.%\d]{{0,30}}?(?P<pct>\d{{1,3}}(?:\.\d+)?)\s*(?:%|per ?cent)", re.I)


def price_claim_check(text: str, company: str | None, corpus) -> tuple[bool, str]:
    """A claimed move of >= 5% that the latest 5 sessions of real closes do not show is contradicted."""
    if not company or corpus is None:
        return False, ""
    m = PRICE_CLAIM_RX.search(text or "")
    if not m:
        return False, ""
    claimed = float(m.group("pct"))
    if claimed < 5:
        return False, ""
    down = re.fullmatch(_DOWN, m.group("dir"), re.I) is not None
    try:
        px = corpus.raw.prices
        s = px[(px["company"] == company) & (px["date"].astype(str) <= str(corpus.as_of))].sort_values("date")["close"].tail(6)
    except Exception:
        return False, ""
    if len(s) < 2:
        return False, ""
    rets = (s.iloc[-1] / s.iloc[:-1] - 1) * 100  # move from each of the last 5 sessions to the latest close
    actual = float(rets.min() if down else rets.max())
    if (down and actual > -claimed / 3) or (not down and actual < claimed / 3):
        return True, (
            f"price data contradicts the claim: it says {'down' if down else 'up'} {claimed:g}%, the real closes "
            f"show {actual:+.1f}% over the last 5 sessions"
        )
    return False, f"price move consistent with closes ({actual:+.1f}%)"
