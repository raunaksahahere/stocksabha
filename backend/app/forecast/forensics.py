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
    return f"Rs {x:,.1f} Cr"


def pct1(x: float) -> str:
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
def _structured(company: str, res: pd.DataFrame, rp: dict[str, list[Passage]]) -> list[_Item]:
    items: list[_Item] = []
    if len(res) == 0:
        return items
    L = res.iloc[-1]
    Lp = rp.get(str(L["period_end"]), [])
    Y = res.iloc[-5] if len(res) >= 5 else None
    Yp = rp.get(str(Y["period_end"]), []) if Y is not None else []
    last4 = res.iloc[-4:]

    def sumcol(df, k):
        if k not in df.columns or df[k].isna().any():
            return None
        return float(df[k].astype(float).sum())

    pat, cfo = _num(L, "pat"), _num(L, "cfo")
    # 1. CFO / PAT (cash conversion)
    pat4, cfo4 = sumcol(last4, "pat"), sumcol(last4, "cfo")
    if pat is not None and cfo is not None and pat4 is not None and cfo4 is not None:
        pids = _pid_with(Lp, cr(cfo), cr(pat))
        if pat4 > 0:
            ratio = cfo4 / pat4
            q_ratio = cfo / pat if pat > 0 else None
            if ratio < 0.7 or cfo < 0:
                sev = 4 if (ratio < 0.4 or cfo < 0) else 3
                items.append(
                    _Item(
                        "CFO_PAT",
                        SCORE_BEAR[sev],
                        _f(
                            "CFO_PAT",
                            company,
                            "cfo_to_pat_ttm",
                            f"Cash flow from operations ({cr(cfo)}) was well below PAT ({cr(pat)}) in the latest quarter, "
                            f"and trailing four-quarter cash conversion is weak.",
                            pids,
                            sev,
                            "bearish",
                            ratio,
                        ),
                    )
                )
            elif ratio > 0.9 and (q_ratio is None or q_ratio > 0.8):
                items.append(
                    _Item(
                        "CFO_PAT",
                        SCORE_BULL,
                        _f(
                            "CFO_PAT",
                            company,
                            "cfo_to_pat_ttm",
                            f"Cash flow from operations ({cr(cfo)}) was {'above' if cfo >= pat else 'broadly in line with'} PAT ({cr(pat)}) in the latest quarter, "
                            f"a sign that reported profit is backed by cash.",
                            pids,
                            1,
                            "bullish",
                            ratio,
                        ),
                    )
                )
            else:
                items.append(_Item("CFO_PAT", SCORE_PASS))
        # 2. Sloan accruals: (PAT - CFO) / (net worth + debt) as an asset proxy
        nw, debt = _num(L, "net_worth"), _num(L, "total_debt")
        if nw is not None and debt is not None and nw + debt > 0:
            acc = (pat4 - cfo4) / (nw + debt)
            if acc > 0.04:
                sev = 3 if acc > 0.10 else 2
                pids4 = []
                for _, r in last4.iterrows():
                    pids4 += [p for p in _pid_with(rp.get(str(r["period_end"]), []), cr(float(r["pat"]))) if p not in pids4]
                items.append(
                    _Item(
                        "ACCRUALS",
                        SCORE_BEAR[sev],
                        _f(
                            "ACCRUALS",
                            company,
                            "accruals_to_capital_ttm",
                            "Reported profit has run ahead of operating cash flow over the last four quarters, "
                            "so accruals are building up on the balance sheet.",
                            pids4,
                            sev,
                            "bearish",
                            acc,
                            0.6,
                        ),
                    )
                )
            elif acc < -0.05:
                items.append(_Item("ACCRUALS", SCORE_BULL))
            else:
                items.append(_Item("ACCRUALS", SCORE_PASS))

    rev = _num(L, "revenue")
    rec = _num(L, "receivables")
    # 5. receivables growth vs revenue growth (YoY)  and 7. receivable days
    if Y is not None and rev and rec is not None:
        rev_y, rec_y = _num(Y, "revenue"), _num(Y, "receivables")
        if rev_y and rec_y:
            gap = (rec / rec_y - 1) - (rev / rev_y - 1)
            pids = _pid_with(Yp, cr(rec_y), cr(rev_y)) + _pid_with(Lp, cr(rec), cr(rev))
            if gap > 0.15:
                sev = 4 if gap > 0.30 else 3
                items.append(
                    _Item(
                        "AR_VS_REV",
                        SCORE_BEAR[sev],
                        _f(
                            "AR_VS_REV",
                            company,
                            "receivables_growth_minus_revenue_growth_yoy",
                            f"Receivables rose from {cr(rec_y)} to {cr(rec)} year on year while revenue moved from "
                            f"{cr(rev_y)} to {cr(rev)}, so receivables grew much faster than sales.",
                            pids,
                            sev,
                            "bearish",
                            gap,
                        ),
                    )
                )
            elif gap < -0.10:
                items.append(_Item("AR_VS_REV", SCORE_BULL))
            else:
                items.append(_Item("AR_VS_REV", SCORE_PASS))
            dso, dso_y = rec / rev * 90, rec_y / rev_y * 90
            d = dso - dso_y
            if d > 15 or (dso_y > 0 and dso / dso_y > 1.2):
                sev = 3 if d > 15 else 2
                txt = (
                    f"Receivables ({cr(rec)}) are large relative to quarterly revenue ({cr(rev)}) and receivable days "
                    f"have lengthened versus a year ago."
                )
                lp = _pid_with(Lp, cr(rec), cr(rev))
                items.append(
                    _Item("DSO", SCORE_BEAR[sev], _f("DSO", company, "receivable_days_change_yoy", txt, lp, sev, "bearish", d))
                )
            else:
                items.append(_Item("DSO", SCORE_PASS))

    # 8. inventory vs revenue (inventory is not rendered in result passages: no numbers in text)
    inv = _num(L, "inventory")
    if Y is not None and rev and inv is not None:
        inv_y, rev_y = _num(Y, "inventory"), _num(Y, "revenue")
        if inv_y and rev_y:
            gap = (inv / inv_y - 1) - (rev / rev_y - 1)
            if gap > 0.20:
                items.append(
                    _Item(
                        "INVENTORY",
                        SCORE_BEAR[2],
                        _f(
                            "INVENTORY",
                            company,
                            "inventory_growth_minus_revenue_growth_yoy",
                            "Inventory in the results data grew much faster than revenue over the past year.",
                            _pid_with(Lp, cr(rev)),
                            2,
                            "bearish",
                            gap,
                            0.4,
                        ),
                    )
                )
            else:
                items.append(_Item("INVENTORY", SCORE_PASS))

    # 9. other income share of (estimated) PBT
    oi = _num(L, "other_income")
    if oi is not None and pat is not None and pat > 0:
        pbt = pat / 0.75  # PBT not in the data: PAT grossed up at ~25% tax, labelled as an estimate
        share = oi / pbt
        rising = False
        if Y is not None and _num(Y, "other_income") is not None and _num(Y, "pat"):
            share_y = _num(Y, "other_income") / (_num(Y, "pat") / 0.75)
            rising = share - share_y > 0.10
        if share > 0.25:
            sev = 4 if (share > 0.5 or (rising and share > 0.35)) else 2
            items.append(
                _Item(
                    "OTHER_INCOME",
                    SCORE_BEAR[sev],
                    _f(
                        "OTHER_INCOME",
                        company,
                        "other_income_to_pbt_est",
                        f"Other income ({cr(oi)}) was a large share of profit (PAT {cr(pat)}) in the latest quarter, "
                        f"so part of earnings is non-core" + (" and that share has risen versus a year ago." if rising else "."),
                        _pid_with(Lp, cr(oi), cr(pat)),
                        sev,
                        "bearish",
                        share,
                    ),
                )
            )
        else:
            items.append(_Item("OTHER_INCOME", SCORE_PASS))

    # 6. leverage: debt / net worth
    nw, debt = _num(L, "net_worth"), _num(L, "total_debt")
    if nw is not None and debt is not None and nw > 0:
        de = debt / nw
        if de > 1.5:
            sev = 4 if de > 2.5 else 3
            items.append(
                _Item(
                    "LEVERAGE",
                    SCORE_BEAR[sev],
                    _f(
                        "LEVERAGE",
                        company,
                        "debt_to_equity",
                        f"Total debt of {cr(debt)} is high relative to the company's net worth.",
                        _pid_with(Lp, cr(debt)),
                        sev,
                        "bearish",
                        de,
                    ),
                )
            )
        elif de < 0.3:
            items.append(
                _Item(
                    "LEVERAGE",
                    SCORE_BULL,
                    _f(
                        "LEVERAGE",
                        company,
                        "debt_to_equity",
                        f"Total debt of {cr(debt)} is modest relative to the company's net worth.",
                        _pid_with(Lp, cr(debt)),
                        1,
                        "bullish",
                        de,
                        0.6,
                    ),
                )
            )
        else:
            items.append(_Item("LEVERAGE", SCORE_PASS))

    # 4. promoter pledge (structured)
    pl = _num(L, "promoter_pledge_pct")
    if pl is not None:
        prev = _num(res.iloc[-2], "promoter_pledge_pct") if len(res) >= 2 else None
        pids = _pid_with(Lp, f"Promoter pledge: {pct1(pl)}")
        if pl > 25 or (prev is not None and pl - prev > 5):
            sev = 5 if pl > 50 else (4 if pl > 25 else 3)
            items.append(
                _Item(
                    "PLEDGE",
                    SCORE_BEAR[sev],
                    _f(
                        "PLEDGE",
                        company,
                        "promoter_pledge_pct",
                        f"Promoter pledge stood at {pct1(pl)} in the latest results, a governance and forced-selling risk.",
                        pids,
                        sev,
                        "bearish",
                        pl,
                        0.8,
                    ),
                )
            )
        else:
            items.append(_Item("PLEDGE", SCORE_PASS if pl > 5 else SCORE_BULL))

    # 16. EBITDA margin trend (YoY) and 11. growth
    eb = _num(L, "ebitda")
    if Y is not None and rev and eb is not None:
        eb_y, rev_y = _num(Y, "ebitda"), _num(Y, "revenue")
        if eb_y is not None and rev_y:
            dm = eb / rev - eb_y / rev_y
            pids = _pid_with(Yp, cr(eb_y), cr(rev_y)) + _pid_with(Lp, cr(eb), cr(rev))
            txt_nums = f"EBITDA was {cr(eb)} on revenue of {cr(rev)} in the latest quarter versus {cr(eb_y)} on {cr(rev_y)} a year earlier"
            cash_ok = pat4 and cfo4 is not None and pat4 > 0 and cfo4 / pat4 > 0.8
            if dm < -0.02:
                items.append(
                    _Item(
                        "MARGIN",
                        SCORE_BEAR[2],
                        _f("MARGIN", company, "ebitda_margin_change_yoy", txt_nums + ", a lower margin.", pids, 2, "bearish", dm),
                    )
                )
            elif dm > 0.02 and pat4 and cfo4 is not None and pat4 > 0 and cfo4 / pat4 < 0.5:
                items.append(
                    _Item(
                        "MARGIN",
                        SCORE_BEAR[2],
                        _f(
                            "MARGIN",
                            company,
                            "ebitda_margin_change_yoy",
                            txt_nums + "; the higher margin is not matched by cash flow.",
                            pids,
                            2,
                            "bearish",
                            dm,
                        ),
                    )
                )
            elif dm > 0.02 and cash_ok:
                items.append(
                    _Item(
                        "MARGIN",
                        SCORE_BULL,
                        _f(
                            "MARGIN",
                            company,
                            "ebitda_margin_change_yoy",
                            txt_nums + ", a higher margin backed by cash flow.",
                            pids,
                            1,
                            "bullish",
                            dm,
                            0.6,
                        ),
                    )
                )
            else:
                items.append(_Item("MARGIN", SCORE_PASS))
        if rev_y:
            g = rev / rev_y - 1
            pat_y = _num(Y, "pat")
            if g > 0.05 and pat is not None and pat_y and pat > pat_y:
                items.append(
                    _Item(
                        "GROWTH",
                        SCORE_BULL,
                        _f(
                            "GROWTH",
                            company,
                            "revenue_growth_yoy",
                            f"Revenue grew from {cr(rev_y)} to {cr(rev)} year on year and PAT rose from {cr(pat_y)} to {cr(pat)}.",
                            _pid_with(Yp, cr(rev_y), cr(pat_y)) + _pid_with(Lp, cr(rev), cr(pat)),
                            1,
                            "bullish",
                            g,
                            0.6,
                        ),
                    )
                )
            elif g < -0.05:
                items.append(
                    _Item(
                        "GROWTH",
                        SCORE_BEAR[2],
                        _f(
                            "GROWTH",
                            company,
                            "revenue_growth_yoy",
                            f"Revenue fell from {cr(rev_y)} to {cr(rev)} year on year.",
                            _pid_with(Yp, cr(rev_y)) + _pid_with(Lp, cr(rev)),
                            2,
                            "bearish",
                            g,
                            0.6,
                        ),
                    )
                )
            else:
                items.append(_Item("GROWTH", SCORE_PASS))
    return items


# ───────────────────────────── text checks ─────────────────────────────
def _text_checks(company: str, corpus, done: dict[str, _Item]) -> list[_Item]:
    filings = _text_passages(corpus, company, ("filing",))
    transcripts = _text_passages(corpus, company, ("transcript",))
    items: list[_Item] = []
    gov = filings + transcripts
    if gov:
        # 3. auditor
        hit = None
        for p in filings + transcripts:
            for rx, sev, label in RX_AUDITOR:
                m = rx.search(p.text)
                if m and (hit is None or sev > hit[1]):
                    hit = (p, sev, label)
        if hit:
            p, sev, label = hit
            items.append(
                _Item(
                    "AUDITOR",
                    SCORE_BEAR[sev],
                    _f(
                        "AUDITOR",
                        company,
                        "auditor_flag",
                        f"The filing says {label}.",
                        [p.passage_id],
                        sev,
                        "bearish",
                        None,
                        0.85,
                    ),
                )
            )
        elif filings:
            items.append(_Item("AUDITOR", SCORE_PASS))

        # 4. pledge in text: corroborate the structured finding or stand alone
        for p in gov:
            mi = RX_PLEDGE_INVOKE.search(p.text)
            mp = RX_PLEDGE_PCT.search(p.text)
            if mi:
                items.append(
                    _Item(
                        "PLEDGE",
                        SCORE_BEAR[5],
                        _f(
                            "PLEDGE",
                            company,
                            "pledge_invocation",
                            "The filing reports that pledged promoter shares were invoked.",
                            [p.passage_id],
                            5,
                            "bearish",
                            None,
                            0.85,
                        ),
                    )
                )
                break
            if mp and not RX_NEGATED.search(_sentence(p.text, mp.start(), mp.end())):
                ex = done.get("PLEDGE")
                if ex and ex.finding is not None:
                    if p.passage_id not in ex.finding.passage_ids and all(
                        n in p.text for n in re.findall(r"\d[\d,]*\.?\d*", ex.finding.text)
                    ):
                        ex.finding.passage_ids.append(p.passage_id)
                elif not ex:
                    pv = float(mp.group(1))
                    if pv > 25:
                        sev = 5 if pv > 50 else 4
                        items.append(
                            _Item(
                                "PLEDGE",
                                SCORE_BEAR[sev],
                                _f(
                                    "PLEDGE",
                                    company,
                                    "promoter_pledge_pct",
                                    f"The filing discloses promoter shares pledged at {mp.group(1)}%.",
                                    [p.passage_id],
                                    sev,
                                    "bearish",
                                    pv,
                                    0.75,
                                ),
                            )
                        )
                break

        # 12. related parties, 13. contingent liabilities, 23. negative tone
        for item, rx, sev, label in (
            ("RELATED_PARTY", RX_RPT, 3, "related-party dealings"),
            ("CONTINGENT", RX_CONTINGENT, 3, "contingent liabilities or disputed claims"),
        ):
            gov_hit = next((p for p in gov if rx.search(p.text)), None)
            if gov_hit:
                items.append(
                    _Item(
                        item,
                        SCORE_BEAR[sev],
                        _f(
                            item,
                            company,
                            item.lower(),
                            f"Company documents mention {label}, which deserve a closer read.",
                            [gov_hit.passage_id],
                            sev,
                            "bearish",
                            None,
                            0.6,
                        ),
                    )
                )
            elif filings:
                items.append(_Item(item, SCORE_PASS))
        hit5 = next((p for p in gov if RX_NEG_SEV5.search(p.text)), None)
        hit3 = next((p for p in gov if RX_NEG.search(p.text)), None)
        neg_hit = hit5 or hit3
        word_m = (RX_NEG_SEV5 if hit5 else RX_NEG).search(neg_hit.text) if neg_hit else None
        if neg_hit and word_m:
            p = neg_hit
            sev = 5 if hit5 else 3
            word = word_m.group(0)
            items.append(
                _Item(
                    "NEG_TONE",
                    SCORE_BEAR[sev],
                    _f(
                        "NEG_TONE",
                        company,
                        "negative_keywords",
                        f'A company filing or call uses the term "{word}", a serious governance warning sign.',
                        [p.passage_id],
                        sev,
                        "bearish",
                        None,
                        0.6,
                    ),
                )
            )
        else:
            items.append(_Item("NEG_TONE", SCORE_PASS))

    # 21. hedging language on the call
    if transcripts:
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
            sev = 3 if len(found) >= 3 else 2
            quoted = ", ".join(f'"{h}"' for h in found[:3])
            items.append(
                _Item(
                    "HEDGING",
                    SCORE_BEAR[sev],
                    _f(
                        "HEDGING",
                        company,
                        "hedge_phrases",
                        f"Management used hedging language on the earnings call ({quoted}).",
                        pids,
                        sev,
                        "bearish",
                        float(len(found)),
                        0.6,
                    ),
                )
            )
        elif len(found) == 1:
            items.append(_Item("HEDGING", SCORE_BEAR[1]))
        else:
            items.append(_Item("HEDGING", SCORE_PASS))
        # debtor days stated on the call corroborate the DSO finding
        dso = done.get("DSO")
        if dso and dso.finding is not None:
            for p in transcripts:
                m = RX_DEBTOR_DAYS.search(p.text)
                if m:
                    dso.finding.text += f" On the call management said debtor days were {m.group(1)} this quarter."
                    dso.finding.passage_ids.append(p.passage_id)
                    break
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
