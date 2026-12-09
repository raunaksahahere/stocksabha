"""CA / forensic-accounting lens: ~15 checks, explainable 0-100 quality score.

Structured checks read `corpus.raw.results` rows already published at as_of; text checks scan
filing/transcript passages in the corpus (never news/social: rumours must not move a quality
score). Every Finding.text contains only numbers that appear verbatim in its cited passages:
result passages render money as "Rs 1,234.5 Cr" and pledge as "32.1%", so findings quote those
strings and keep derived ratios (CFO/PAT, receivable days...) in Finding.value / metric.
Missing columns => the check is NA and its weight drops out of the denominator.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np
import pandas as pd

from app.core.config import Config
from app.core.schemas import Finding, ForensicReport, Passage
from app.forecast.features import published_results

GROUP_WEIGHTS = {"earnings_quality": 30, "balance_sheet": 20, "governance": 25, "trend": 15, "mgmt_credibility": 10}
TIER1 = {"CFO_PAT", "ACCRUALS", "AUDITOR", "PLEDGE", "AR_VS_REV", "LEVERAGE"}
# (item, group, weight) for every check, used for the coverage denominator
CHECKS = [
    ("CFO_PAT", "earnings_quality", 5),
    ("ACCRUALS", "earnings_quality", 5),
    ("DSO", "earnings_quality", 4),
    ("INVENTORY", "earnings_quality", 4),
    ("OTHER_INCOME", "earnings_quality", 4),
    ("LEVERAGE", "balance_sheet", 5),
    ("CONTINGENT", "balance_sheet", 4),
    ("AUDITOR", "governance", 5),
    ("PLEDGE", "governance", 5),
    ("RELATED_PARTY", "governance", 4),
    ("NEG_TONE", "governance", 3),
    ("AR_VS_REV", "trend", 5),
    ("MARGIN", "trend", 4),
    ("GROWTH", "trend", 2),
    ("HEDGING", "mgmt_credibility", 3),
]
_GROUP = {k: g for k, g, _ in CHECKS}
_WEIGHT = {k: w for k, _, w in CHECKS}
SCORE_PASS, SCORE_BULL = 70.0, 85.0
SCORE_BEAR = {1: 55.0, 2: 45.0, 3: 30.0, 4: 15.0, 5: 0.0}

RX_AUDITOR = [
    (re.compile(r"auditor.{0,30}resign|resignation of .{0,40}auditor", re.I), 5, "the auditor has resigned"),
    (re.compile(r"disclaimer of opinion|adverse opinion", re.I), 5, "the auditor issued an adverse opinion or disclaimer"),
    (re.compile(r"material uncertainty|going concern", re.I), 5, "the auditor flags a going-concern uncertainty"),
    (re.compile(r"qualified opinion|except for the (?:possible )?effects", re.I), 4, "the auditor's opinion is qualified"),
    (re.compile(r"emphasis of matter", re.I), 2, "the auditors have drawn attention to an Emphasis of Matter"),
]
RX_PLEDGE_PCT = re.compile(r"pledg\w*[^.%]{0,60}?(\d+(?:\.\d+)?)%", re.I)
RX_PLEDGE_INVOKE = re.compile(r"invocation of pledge|pledge.{0,30}invoked|lenders?.{0,20}invoked", re.I)
RX_RPT = re.compile(r"related part(?:y|ies)|promoter (?:group|entit)|loans? and advances to|not on arm.?s length", re.I)
RX_CONTINGENT = re.compile(
    r"contingent liabilit|claims against the company not acknowledged|disputed (?:tax|demand)|show.?cause notice|demand notice",
    re.I,
)
RX_NEG_SEV5 = re.compile(r"\b(?:fraud|insolvency|NCLT|IBC|forensic audit|siphon\w*|diversion of funds)\b", re.I)
RX_NEG = re.compile(
    r"\b(?:whistle.?blower|irregularit\w+|misstatement|round[- ]tripping|channel stuffing|default(?:ed)?|moratorium)\b", re.I
)
HEDGES = [
    "cautiously optimistic",
    "subject to market conditions",
    "cannot commit",
    "difficult to predict",
    "difficult to say",
    "too early to say",
    "not in a position",
    "visibility remains",
    "headwinds",
    "took longer than we would like",
    "will not be able to comment",
    "can't comment",
    "cannot comment",
]
RX_HEDGE = re.compile("|".join(re.escape(h) for h in HEDGES), re.I)
RX_NEGATED = re.compile(r"\b(?:no|not|nil|negligible|unmodified|without)\b", re.I)
RX_DEBTOR_DAYS = re.compile(r"[Dd]ebtor days (?:were|was|of|at) (\d+)")


def cr(x: float) -> str:
    """Money in crores, formatted exactly as result passages render it."""
    return f"Rs {x:,.1f} Cr"


def pct1(x: float) -> str:
    """A percentage with one decimal, as result passages render it."""
    return f"{x:.1f}%"


@dataclass
class _Item:
    item_id: str
    score: float
    finding: Finding | None = None


def _num(row, k):
    if k not in row.index:
        return None
    v = row[k]
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if np.isfinite(v) else None


def _result_passages(corpus, company: str) -> dict[str, list[Passage]]:
    """period_end -> result passages for this company."""
    out: dict[str, list[Passage]] = {}
    rx = re.compile(r"period ending (\d{4}-\d{2}-\d{2})")
    for p in corpus.passages.values():
        if p.company != company or p.doc_type != "result" or p.date > corpus.as_of:
            continue
        doc = corpus.doc(p.doc_id)
        m = rx.search(doc.text if doc else p.text)
        if m:
            out.setdefault(m.group(1), []).append(p)
    return out


def _pid_with(passages: list[Passage], *needles: str) -> list[str]:
    """Passage ids (from one result row's passages) that together contain all needles."""
    ids = []
    for n in needles:
        hit = next((p for p in passages if n in p.text), None)
        if hit is None:
            return []
        if hit.passage_id not in ids:
            ids.append(hit.passage_id)
    return ids


def _text_passages(corpus, company: str, types=("filing", "transcript")) -> list[Passage]:
    ps = [
        p
        for p in corpus.passages.values()
        if p.company == company and p.doc_type in types and p.date <= corpus.as_of and not p.derived
    ]
    return sorted(ps, key=lambda p: (p.date, p.passage_id))


def _sentence(text: str, start: int, end: int) -> str:
    s = max(text.rfind(". ", 0, start) + 2, 0) if text.rfind(". ", 0, start) >= 0 else 0
    e = text.find(". ", end)
    return text[s : (e + 1 if e >= 0 else len(text))].strip()


def _f(item_id, company, metric, text, pids, severity=1, direction="neutral", value=None, conf=0.7) -> Finding:
    return Finding(
        item_id=item_id,
        company=company,
        metric=metric,
        value=None if value is None else round(float(value), 4),
        severity=int(severity),
        direction=direction,
        text=text,
        passage_ids=pids,
        confidence=conf,
    )


# ───────────────────────────── structured checks ─────────────────────────────
@dataclass
class _Ctx:
    """One company's latest result row (L), the row a year earlier (Y) and their source passages."""

    company: str
    res: pd.DataFrame
    L: pd.Series
    Lp: list[Passage]
    Y: pd.Series | None
    Yp: list[Passage]
    last4: pd.DataFrame
    rp: dict[str, list[Passage]]
    pat: float | None
    cfo: float | None
    pat4: float | None
    cfo4: float | None
    rev: float | None


def _sumcol(df: pd.DataFrame, k: str) -> float | None:
    if k not in df.columns or df[k].isna().any():
        return None
    return float(df[k].astype(float).sum())


def _bear(company: str, item: str, metric: str, text: str, pids: list[str], sev: int, value, conf: float = 0.7) -> _Item:
    """A red flag: score from the severity table, bearish finding quoting the cited passages."""
    return _Item(item, SCORE_BEAR[sev], _f(item, company, metric, text, pids, sev, "bearish", value, conf))


def _bull(company: str, item: str, metric: str, text: str, pids: list[str], value, conf: float = 0.7) -> _Item:
    """A clear positive: bullish finding at severity 1."""
    return _Item(item, SCORE_BULL, _f(item, company, metric, text, pids, 1, "bullish", value, conf))


def _check_cash_conversion(c: _Ctx) -> list[_Item]:
    """1. CFO / PAT cash conversion and 2. Sloan accruals, both on trailing four quarters."""
    pat, cfo, pat4, cfo4 = c.pat, c.cfo, c.pat4, c.cfo4
    if pat is None or cfo is None or pat4 is None or cfo4 is None:
        return []
    items: list[_Item] = []
    pids = _pid_with(c.Lp, cr(cfo), cr(pat))
    if pat4 > 0:
        ratio = cfo4 / pat4
        q_ratio = cfo / pat if pat > 0 else None
        if ratio < 0.7 or cfo < 0:
            sev = 4 if (ratio < 0.4 or cfo < 0) else 3
            text = (
                f"Cash flow from operations ({cr(cfo)}) was well below PAT ({cr(pat)}) in the latest quarter, "
                f"and trailing four-quarter cash conversion is weak."
            )
            items.append(_bear(c.company, "CFO_PAT", "cfo_to_pat_ttm", text, pids, sev, ratio))
        elif ratio > 0.9 and (q_ratio is None or q_ratio > 0.8):
            text = (
                f"Cash flow from operations ({cr(cfo)}) was {'above' if cfo >= pat else 'broadly in line with'} "
                f"PAT ({cr(pat)}) in the latest quarter, a sign that reported profit is backed by cash."
            )
            items.append(_bull(c.company, "CFO_PAT", "cfo_to_pat_ttm", text, pids, ratio))
        else:
            items.append(_Item("CFO_PAT", SCORE_PASS))
    # Sloan accruals: (PAT - CFO) / (net worth + debt) as an asset proxy
    nw, debt = _num(c.L, "net_worth"), _num(c.L, "total_debt")
    if nw is not None and debt is not None and nw + debt > 0:
        acc = (pat4 - cfo4) / (nw + debt)
        if acc > 0.04:
            sev = 3 if acc > 0.10 else 2
            pids4: list[str] = []
            for _, r in c.last4.iterrows():
                hits = _pid_with(c.rp.get(str(r["period_end"]), []), cr(float(r["pat"])))
                pids4 += [p for p in hits if p not in pids4]
            text = (
                "Reported profit has run ahead of operating cash flow over the last four quarters, "
                "so accruals are building up on the balance sheet."
            )
            items.append(_bear(c.company, "ACCRUALS", "accruals_to_capital_ttm", text, pids4, sev, acc, 0.6))
        else:
            items.append(_Item("ACCRUALS", SCORE_BULL if acc < -0.05 else SCORE_PASS))
    return items


def _check_receivables(c: _Ctx) -> list[_Item]:
    """5. receivables growth vs revenue growth (YoY) and 7. receivable days."""
    rev, rec = c.rev, _num(c.L, "receivables")
    if c.Y is None or not rev or rec is None:
        return []
    rev_y, rec_y = _num(c.Y, "revenue"), _num(c.Y, "receivables")
    if not rev_y or not rec_y:
        return []
    items: list[_Item] = []
    gap = (rec / rec_y - 1) - (rev / rev_y - 1)
    pids = _pid_with(c.Yp, cr(rec_y), cr(rev_y)) + _pid_with(c.Lp, cr(rec), cr(rev))
    if gap > 0.15:
        text = (
            f"Receivables rose from {cr(rec_y)} to {cr(rec)} year on year while revenue moved from "
            f"{cr(rev_y)} to {cr(rev)}, so receivables grew much faster than sales."
        )
        metric = "receivables_growth_minus_revenue_growth_yoy"
        items.append(_bear(c.company, "AR_VS_REV", metric, text, pids, 4 if gap > 0.30 else 3, gap))
    else:
        items.append(_Item("AR_VS_REV", SCORE_BULL if gap < -0.10 else SCORE_PASS))
    dso, dso_y = rec / rev * 90, rec_y / rev_y * 90
    d = dso - dso_y
    if d > 15 or (dso_y > 0 and dso / dso_y > 1.2):
        text = (
            f"Receivables ({cr(rec)}) are large relative to quarterly revenue ({cr(rev)}) and receivable days "
            f"have lengthened versus a year ago."
        )
        lp = _pid_with(c.Lp, cr(rec), cr(rev))
        items.append(_bear(c.company, "DSO", "receivable_days_change_yoy", text, lp, 3 if d > 15 else 2, d))
    else:
        items.append(_Item("DSO", SCORE_PASS))
    return items


def _check_inventory(c: _Ctx) -> list[_Item]:
    """8. inventory vs revenue growth (inventory is not rendered in result passages: no numbers in text)."""
    inv = _num(c.L, "inventory")
    if c.Y is None or not c.rev or inv is None:
        return []
    inv_y, rev_y = _num(c.Y, "inventory"), _num(c.Y, "revenue")
    if not inv_y or not rev_y:
        return []
    gap = (inv / inv_y - 1) - (c.rev / rev_y - 1)
    if gap <= 0.20:
        return [_Item("INVENTORY", SCORE_PASS)]
    text = "Inventory in the results data grew much faster than revenue over the past year."
    metric = "inventory_growth_minus_revenue_growth_yoy"
    return [_bear(c.company, "INVENTORY", metric, text, _pid_with(c.Lp, cr(c.rev)), 2, gap, 0.4)]


def _check_other_income(c: _Ctx) -> list[_Item]:
    """9. other income as a share of estimated PBT, and whether that share is rising."""
    oi, pat = _num(c.L, "other_income"), c.pat
    if oi is None or pat is None or pat <= 0:
        return []
    share = oi / (pat / 0.75)  # PBT not in the data: PAT grossed up at ~25% tax, labelled as an estimate
    rising = False
    oi_y, pat_y = (_num(c.Y, "other_income"), _num(c.Y, "pat")) if c.Y is not None else (None, None)
    if oi_y is not None and pat_y:
        rising = share - oi_y / (pat_y / 0.75) > 0.10
    if share <= 0.25:
        return [_Item("OTHER_INCOME", SCORE_PASS)]
    sev = 4 if (share > 0.5 or (rising and share > 0.35)) else 2
    text = (
        f"Other income ({cr(oi)}) was a large share of profit (PAT {cr(pat)}) in the latest quarter, "
        f"so part of earnings is non-core" + (" and that share has risen versus a year ago." if rising else ".")
    )
    return [_bear(c.company, "OTHER_INCOME", "other_income_to_pbt_est", text, _pid_with(c.Lp, cr(oi), cr(pat)), sev, share)]


def _check_leverage(c: _Ctx) -> list[_Item]:
    """6. leverage: total debt / net worth."""
    nw, debt = _num(c.L, "net_worth"), _num(c.L, "total_debt")
    if nw is None or debt is None or nw <= 0:
        return []
    de = debt / nw
    pids = _pid_with(c.Lp, cr(debt))
    if de > 1.5:
        text = f"Total debt of {cr(debt)} is high relative to the company's net worth."
        return [_bear(c.company, "LEVERAGE", "debt_to_equity", text, pids, 4 if de > 2.5 else 3, de)]
    if de < 0.3:
        text = f"Total debt of {cr(debt)} is modest relative to the company's net worth."
        return [_bull(c.company, "LEVERAGE", "debt_to_equity", text, pids, de, 0.6)]
    return [_Item("LEVERAGE", SCORE_PASS)]


def _check_pledge(c: _Ctx) -> list[_Item]:
    """4. promoter pledge level and its quarter-on-quarter jump."""
    pl = _num(c.L, "promoter_pledge_pct")
    if pl is None:
        return []
    prev = _num(c.res.iloc[-2], "promoter_pledge_pct") if len(c.res) >= 2 else None
    if pl > 25 or (prev is not None and pl - prev > 5):
        sev = 5 if pl > 50 else (4 if pl > 25 else 3)
        text = f"Promoter pledge stood at {pct1(pl)} in the latest results, a governance and forced-selling risk."
        pids = _pid_with(c.Lp, f"Promoter pledge: {pct1(pl)}")
        return [_bear(c.company, "PLEDGE", "promoter_pledge_pct", text, pids, sev, pl, 0.8)]
    return [_Item("PLEDGE", SCORE_PASS if pl > 5 else SCORE_BULL)]


def _margin_item(c: _Ctx, eb: float, rev: float, eb_y: float, rev_y: float) -> _Item:
    """16. EBITDA margin change YoY, read together with cash conversion."""
    dm = eb / rev - eb_y / rev_y
    pids = _pid_with(c.Yp, cr(eb_y), cr(rev_y)) + _pid_with(c.Lp, cr(eb), cr(rev))
    nums = f"EBITDA was {cr(eb)} on revenue of {cr(rev)} in the latest quarter versus {cr(eb_y)} on {cr(rev_y)} a year earlier"
    conv = c.cfo4 / c.pat4 if (c.pat4 and c.cfo4 is not None and c.pat4 > 0) else None
    metric = "ebitda_margin_change_yoy"
    if dm < -0.02:
        return _bear(c.company, "MARGIN", metric, nums + ", a lower margin.", pids, 2, dm)
    if dm > 0.02 and conv is not None and conv < 0.5:
        return _bear(c.company, "MARGIN", metric, nums + "; the higher margin is not matched by cash flow.", pids, 2, dm)
    if dm > 0.02 and conv is not None and conv > 0.8:
        return _bull(c.company, "MARGIN", metric, nums + ", a higher margin backed by cash flow.", pids, dm, 0.6)
    return _Item("MARGIN", SCORE_PASS)


def _growth_item(c: _Ctx, rev: float, rev_y: float) -> _Item:
    """11. revenue growth YoY, bullish only when profit grew too."""
    assert c.Y is not None
    g = rev / rev_y - 1
    pat, pat_y = c.pat, _num(c.Y, "pat")
    if g > 0.05 and pat is not None and pat_y and pat > pat_y:
        text = f"Revenue grew from {cr(rev_y)} to {cr(rev)} year on year and PAT rose from {cr(pat_y)} to {cr(pat)}."
        pids = _pid_with(c.Yp, cr(rev_y), cr(pat_y)) + _pid_with(c.Lp, cr(rev), cr(pat))
        return _bull(c.company, "GROWTH", "revenue_growth_yoy", text, pids, g, 0.6)
    if g < -0.05:
        text = f"Revenue fell from {cr(rev_y)} to {cr(rev)} year on year."
        pids = _pid_with(c.Yp, cr(rev_y)) + _pid_with(c.Lp, cr(rev))
        return _bear(c.company, "GROWTH", "revenue_growth_yoy", text, pids, 2, g, 0.6)
    return _Item("GROWTH", SCORE_PASS)


def _check_margin_and_growth(c: _Ctx) -> list[_Item]:
    """Margin and growth both need this year's and last year's revenue and EBITDA."""
    eb, rev = _num(c.L, "ebitda"), c.rev
    if c.Y is None or not rev or eb is None:
        return []
    eb_y, rev_y = _num(c.Y, "ebitda"), _num(c.Y, "revenue")
    items: list[_Item] = []
    if eb_y is not None and rev_y:
        items.append(_margin_item(c, eb, rev, eb_y, rev_y))
    if rev_y:
        items.append(_growth_item(c, rev, rev_y))
    return items


STRUCTURED_CHECKS = (
    _check_cash_conversion,
    _check_receivables,
    _check_inventory,
    _check_other_income,
    _check_leverage,
    _check_pledge,
    _check_margin_and_growth,
)


def _structured(company: str, res: pd.DataFrame, rp: dict[str, list[Passage]]) -> list[_Item]:
    """Run every structured check on the latest published results; checks with missing inputs return nothing."""
    if len(res) == 0:
        return []
    L = res.iloc[-1]
    Y = res.iloc[-5] if len(res) >= 5 else None
    last4 = res.iloc[-4:]
    c = _Ctx(
        company=company,
        res=res,
        L=L,
        Lp=rp.get(str(L["period_end"]), []),
        Y=Y,
        Yp=rp.get(str(Y["period_end"]), []) if Y is not None else [],
        last4=last4,
        rp=rp,
        pat=_num(L, "pat"),
        cfo=_num(L, "cfo"),
        pat4=_sumcol(last4, "pat"),
        cfo4=_sumcol(last4, "cfo"),
        rev=_num(L, "revenue"),
    )
    return [item for check in STRUCTURED_CHECKS for item in check(c)]


# ───────────────────────────── text checks ─────────────────────────────
def _check_auditor(company: str, filings: list[Passage], transcripts: list[Passage]) -> list[_Item]:
    """3. the most severe auditor warning in filings or call transcripts."""
    hit = None
    for p in filings + transcripts:
        for rx, sev, label in RX_AUDITOR:
            if rx.search(p.text) and (hit is None or sev > hit[1]):
                hit = (p, sev, label)
    if hit:
        p, sev, label = hit
        return [_bear(company, "AUDITOR", "auditor_flag", f"The filing says {label}.", [p.passage_id], sev, None, 0.85)]
    return [_Item("AUDITOR", SCORE_PASS)] if filings else []


def _corroborate(finding: Finding, p: Passage) -> None:
    """Add a passage to an existing finding when it contains every number the finding quotes."""
    if p.passage_id not in finding.passage_ids and all(n in p.text for n in re.findall(r"\d[\d,]*\.?\d*", finding.text)):
        finding.passage_ids.append(p.passage_id)


def _check_pledge_text(company: str, gov: list[Passage], done: dict[str, _Item]) -> list[_Item]:
    """4. pledge in text: an invocation is always severe; a disclosed % corroborates or stands in for the structured check."""
    for p in gov:
        mp = RX_PLEDGE_PCT.search(p.text)
        if RX_PLEDGE_INVOKE.search(p.text):
            text = "The filing reports that pledged promoter shares were invoked."
            return [_bear(company, "PLEDGE", "pledge_invocation", text, [p.passage_id], 5, None, 0.85)]
        if mp and not RX_NEGATED.search(_sentence(p.text, mp.start(), mp.end())):
            ex = done.get("PLEDGE")
            if ex and ex.finding is not None:
                _corroborate(ex.finding, p)
            elif not ex and float(mp.group(1)) > 25:
                pv = float(mp.group(1))
                text = f"The filing discloses promoter shares pledged at {mp.group(1)}%."
                return [_bear(company, "PLEDGE", "promoter_pledge_pct", text, [p.passage_id], 5 if pv > 50 else 4, pv, 0.75)]
            return []
    return []


def _check_disclosures(company: str, gov: list[Passage], has_filings: bool) -> list[_Item]:
    """12. related parties and 13. contingent liabilities mentioned in company documents."""
    items: list[_Item] = []
    for item, rx, label in (
        ("RELATED_PARTY", RX_RPT, "related-party dealings"),
        ("CONTINGENT", RX_CONTINGENT, "contingent liabilities or disputed claims"),
    ):
        hit = next((p for p in gov if rx.search(p.text)), None)
        if hit:
            text = f"Company documents mention {label}, which deserve a closer read."
            items.append(_bear(company, item, item.lower(), text, [hit.passage_id], 3, None, 0.6))
        elif has_filings:
            items.append(_Item(item, SCORE_PASS))
    return items


def _check_negative_tone(company: str, gov: list[Passage]) -> list[_Item]:
    """23. fraud/insolvency terms (severity 5) or other governance warning words (severity 3)."""
    hit5 = next((p for p in gov if RX_NEG_SEV5.search(p.text)), None)
    hit = hit5 or next((p for p in gov if RX_NEG.search(p.text)), None)
    m = (RX_NEG_SEV5 if hit5 else RX_NEG).search(hit.text) if hit else None
    if not hit or not m:
        return [_Item("NEG_TONE", SCORE_PASS)]
    text = f'A company filing or call uses the term "{m.group(0)}", a serious governance warning sign.'
    return [_bear(company, "NEG_TONE", "negative_keywords", text, [hit.passage_id], 5 if hit5 else 3, None, 0.6)]


def _check_hedging(company: str, transcripts: list[Passage]) -> list[_Item]:
    """21. distinct hedging phrases used by management on the earnings call."""
    found: list[str] = []
    pids: list[str] = []
    for p in transcripts:
        for m in RX_HEDGE.finditer(p.text):
            ph = m.group(0)
            if ph.lower() not in [f.lower() for f in found]:
                found.append(ph)
                if p.passage_id not in pids:
                    pids.append(p.passage_id)
    if len(found) >= 2:
        quoted = ", ".join(f'"{h}"' for h in found[:3])
        text = f"Management used hedging language on the earnings call ({quoted})."
        return [_bear(company, "HEDGING", "hedge_phrases", text, pids, 3 if len(found) >= 3 else 2, float(len(found)), 0.6)]
    return [_Item("HEDGING", SCORE_BEAR[1] if found else SCORE_PASS)]


def _corroborate_debtor_days(transcripts: list[Passage], done: dict[str, _Item]) -> None:
    """Debtor days stated on the call corroborate the structured DSO finding."""
    dso = done.get("DSO")
    if not dso or dso.finding is None:
        return
    for p in transcripts:
        m = RX_DEBTOR_DAYS.search(p.text)
        if m:
            dso.finding.text += f" On the call management said debtor days were {m.group(1)} this quarter."
            dso.finding.passage_ids.append(p.passage_id)
            return


def _text_checks(company: str, corpus, done: dict[str, _Item]) -> list[_Item]:
    """Checks that read filings and call transcripts (never news or social posts)."""
    filings = _text_passages(corpus, company, ("filing",))
    transcripts = _text_passages(corpus, company, ("transcript",))
    gov = filings + transcripts
    items: list[_Item] = []
    if gov:
        items += _check_auditor(company, filings, transcripts)
        items += _check_pledge_text(company, gov, done)
        items += _check_disclosures(company, gov, bool(filings))
        items += _check_negative_tone(company, gov)
    if transcripts:
        items += _check_hedging(company, transcripts)
        _corroborate_debtor_days(transcripts, done)
    return items


def _merge(items: list[_Item]) -> dict[str, _Item]:
    """Keep the worst-scoring item per check id (structured and text versions can both exist)."""
    out: dict[str, _Item] = {}
    for it in items:
        cur = out.get(it.item_id)
        if cur is None or it.score < cur.score or (it.score == cur.score and cur.finding is None and it.finding is not None):
            out[it.item_id] = it
    return out


def analyse(company: str, corpus, cfg: Config | None = None) -> ForensicReport:
    """Forensic report for one company: structured and text checks merged into a 0-100 quality score."""
    res_all = published_results(corpus)
    res = res_all[res_all["company"] == company] if len(res_all) else res_all
    rp = _result_passages(corpus, company)
    structured = _structured(company, res, rp)
    merged = _merge(structured)
    text_items = _text_checks(company, corpus, merged)
    merged = _merge(list(merged.values()) + text_items)

    w_all = sum(_WEIGHT.values())
    w_av = sum(_WEIGHT[k] for k in merged)
    coverage = w_av / w_all if w_all else 0.0
    findings = [it.finding for it in merged.values() if it.finding is not None]
    findings = [f for f in findings if f.passage_ids]  # nothing shown without a citation
    findings.sort(key=lambda f: (f.direction != "bearish", -f.severity, f.item_id))
    if not merged:
        return ForensicReport(company=company, quality_score=None, subscores={}, findings=findings, data_coverage=0.0)

    subs: dict[str, float] = {}
    for g in GROUP_WEIGHTS:
        its = [(it, _WEIGHT[k]) for k, it in merged.items() if _GROUP[k] == g]
        if its:
            subs[g] = round(sum(it.score * w for it, w in its) / sum(w for _, w in its), 1)
    q = sum(GROUP_WEIGHTS[g] * s for g, s in subs.items()) / sum(GROUP_WEIGHTS[g] for g in subs)
    bears = [(it.item_id, it.finding) for it in merged.values() if it.finding is not None and it.finding.direction == "bearish"]
    if any(f.severity >= 5 for _, f in bears):
        q = min(q, 40.0)
    if sum(1 for iid, f in bears if iid in TIER1 and f.severity >= 3) >= 2:
        q = min(q, 55.0)
    if coverage < 0.5:
        q = 50 + coverage * (q - 50)
    return ForensicReport(
        company=company, quality_score=round(float(q), 1), subscores=subs, findings=findings, data_coverage=round(coverage, 3)
    )
