"""The research desk: orchestrates guard -> evidence -> numeric model -> debate -> judge
-> citation-verified forecast -> portfolio, and the live "add a feed item and re-run" path.

Trust boundary: feed/document text is untrusted DATA. It passes the guard first, is
sanitised before indexing, and only reaches tool-less, schema-constrained extraction.
Probabilities and weights are computed by code, never by an LLM.
"""

from __future__ import annotations

import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Optional

from app.agents.risk_meter import assess
from app.core.config import Config, load_config
from app.core.schemas import (
    BaseForecast,
    Citation,
    Evidence,
    FeedItem,
    ForecastRecord,
    ForensicReport,
    ItemVerdict,
    Lang,
    Portfolio,
    RerunResult,
    SabhaSession,
    ShockEvent,
    ShockKind,
)
from app.ingest.corpus import Corpus, load_corpus

# ── deterministic shock detection (runs only on items the guard VERIFIED) ──
_RATE = re.compile(r"\b(repo|policy|benchmark)\s+rate\b", re.I)
_UP = re.compile(r"\b(rais\w*|hike\w*|increas\w*)\b", re.I)
_DOWN = re.compile(r"\b(cut\w*|reduc\w*|lower\w*)\b", re.I)
_THESIS_P = re.compile(r"at about \d+ in 100 \(lean: [a-z ]+\)")
_BPS = re.compile(r"(\d+(?:\.\d+)?)\s*(?:bps|basis points)", re.I)
# previews and explainers mention a rate "hike" without reporting a decision
_ANTICIPATORY = re.compile(
    r"\b(expect\w*|preview|schedule|date and time|likely|poll|ahead of|what to watch|will (?:the )?rbi|could|may hike|may cut)\b",
    re.I,
)
# a headline that reports the decision itself ("RBI raises repo rate to 6%", "repo rate hiked by 50 bps")
_DECISION = re.compile(
    r"\b(rais(?:es|ed)|hik(?:es|ed)|cuts?|lower(?:s|ed)|increas(?:es|ed)|reduc(?:es|ed))\b.{0,30}\b(repo|policy|benchmark) rate"
    r"|\b(repo|policy|benchmark) rate\b.{0,25}\b(raised|hiked|cut|lowered|to \d)",
    re.I,
)
_CRASH = re.compile(r"\b(market|index|nifty|sensex)\b.{0,40}\b(crash\w*|fell|plunge\w*|slump\w*)\b", re.I)


def _describe(item: FeedItem, limit: int = 200) -> str:
    """Shock label: the headline (bodies of dataset items repeat it), cut at a word boundary."""
    text = item.headline if item.headline and item.body.startswith(item.headline) else f"{item.headline}. {item.body}".strip(". ")
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def detect_shock(item: FeedItem, verdict: ItemVerdict, text: str, passage_ids: list[str]) -> Optional[ShockEvent]:
    """A ShockEvent from a verified item that reports a rate decision, crash or sector event, if any."""
    if verdict.status != "verified" or _ANTICIPATORY.search(item.headline or text):
        return None
    kind: Optional[ShockKind] = None
    if _RATE.search(text):
        if _UP.search(text):
            kind = "rate_hike"
        elif _DOWN.search(text):
            kind = "rate_cut"
    elif _CRASH.search(text):
        kind = "market_crash"
    if kind is None:
        return None
    m = _BPS.search(text)
    return ShockEvent(
        shock_id=f"S-{item.item_id}",
        kind=kind,
        magnitude_bps=float(m.group(1)) if m else None,
        description=_describe(item),
        source_item=item.item_id,
        source_passages=passage_ids,
    )


@dataclass
class DeskState:
    """Everything one desk run produced: verdicts, evidence, forecasts, sessions, portfolio and timings."""

    run_id: str = ""
    verdicts: dict[str, ItemVerdict] = field(default_factory=dict)
    evidence: dict[str, list[Evidence]] = field(default_factory=dict)
    base: dict[str, BaseForecast] = field(default_factory=dict)
    forensic: dict[str, ForensicReport] = field(default_factory=dict)
    records: dict[str, ForecastRecord] = field(default_factory=dict)
    sessions: dict[str, SabhaSession] = field(default_factory=dict)
    shocks: list[ShockEvent] = field(default_factory=list)
    portfolio: Optional[Portfolio] = None
    backtest: object = None
    simulation: dict = field(default_factory=dict)
    timings: dict[str, float] = field(default_factory=dict)


class Desk:
    """The research desk: guard, analysts, forecaster, Sabha and portfolio over one corpus."""

    def __init__(self, cfg: Config | None = None, corpus: Corpus | None = None):
        from app.forecast import price_passages
        from app.guard.ledger import Ledger
        from app.llm.client import LLMClient

        self.cfg = cfg or load_config()
        self.corpus = corpus or load_corpus(self.cfg)
        price_passages.register(self.corpus, self.cfg)
        self.llm = LLMClient(self.cfg)
        self.ledger = Ledger(None)
        self.items: list[FeedItem] = list(self.corpus.feed)
        self._indexed: dict[str, list[str]] = {}  # item_id -> passage ids
        self.state = DeskState()
        self._judge_n = 0

    # ───────────── stages ─────────────
    def _screen(self) -> None:
        from app.guard.screen import sanitised_item, screen_items

        verdicts = screen_items(self.items, self.corpus, self.cfg, self.ledger, run_id=self.state.run_id)
        self.state.verdicts = {v.item_id: v for v in verdicts}
        for item in self.items:
            v = self.state.verdicts[item.item_id]
            if v.weight > 0 and item.item_id not in self._indexed:
                _, ps = self.corpus.index_item(sanitised_item(item))  # never index raw text
                self._indexed[item.item_id] = [p.passage_id for p in ps]

    def _evidence(self, companies: list[str]) -> None:
        from app.agents.extractor import extract

        for c in companies:
            self.state.evidence[c] = []
        for item in self.items:
            v = self.state.verdicts[item.item_id]
            if v.weight <= 0:
                continue
            for ev in extract(item, v, self.corpus, self.llm):
                if ev.company in self.state.evidence:
                    self.state.evidence[ev.company].append(ev)

    def company_info(self, c: str) -> tuple[str, str]:
        """(sector, display name) from the dataset; '' when unknown."""
        df = self.corpus.raw.companies
        row = df[df["company"] == c]
        if row.empty:
            return "", ""
        r = row.iloc[0]
        return str(r.get("sector", "") or ""), str(r.get("name", "") or "")

    def sabha(self, c: str, claims: list, caveats: list, excluded: list[str]):
        """Convene the Sabha for one company and return its session."""
        from app.agents.analysts import events, macro
        from app.forecast.engine import final_probability
        from app.sabha.session import Sabha

        sector, name = self.company_info(c)
        base = self.state.base[c]
        quarantined = [(i, self.state.verdicts[i].status) for i in excluded if i in self.state.verdicts]
        return Sabha(
            c,
            self.corpus.as_of,
            claims + macro(c, sector, self.corpus) + events(c, self.corpus),
            base,
            final_probability(base, 0.0, self.cfg),
            sector,
            name,
            quarantined,
            caveats,
        )

    def _record(self, c: str, use_llm: bool) -> ForecastRecord:
        from app.agents.analysts import fundamentals, news, technical
        from app.agents.debate import run_debate
        from app.agents.forecaster import build_record

        llm = self.llm if use_llm else None
        base, forensic, ev = self.state.base[c], self.state.forensic[c], self.state.evidence.get(c, [])
        claims = fundamentals(c, forensic, self.corpus) + technical(c, base, self.corpus) + news(c, ev)
        excluded = sorted(i for i, v in self.state.verdicts.items() if v.weight == 0 and c in v.companies)
        debate = run_debate(c, claims, llm, quarantined=excluded)
        # the StockSabha council deliberates; its resolution replaces the single judge's enums
        council = self.sabha(c, claims, [x for x in debate.risk if x.status != "supported"], excluded)
        for _ in council.run():
            pass
        sess = council.session
        debate = debate.model_copy(update={"judge_stance": sess.resolution_stance, "magnitude": sess.resolution_magnitude})
        rec = build_record(c, base, forensic, ev, debate, self.corpus, self.cfg, llm, excluded=excluded)
        rec.excluded_evidence = excluded
        sess.probability = rec.probability
        self.state.sessions[c] = sess
        return rec

    def council_for(self, c: str):
        """A fresh, un-run Sabha for company c built from the current desk state (used for live sessions)."""
        from app.agents.analysts import fundamentals, news, technical
        from app.agents.debate import run_debate

        base, forensic, ev = self.state.base[c], self.state.forensic[c], self.state.evidence.get(c, [])
        claims = fundamentals(c, forensic, self.corpus) + technical(c, base, self.corpus) + news(c, ev)
        excluded = sorted(i for i, v in self.state.verdicts.items() if v.weight == 0 and c in v.companies)
        debate = run_debate(c, claims, None, quarantined=excluded)
        return self.sabha(c, claims, [x for x in debate.risk if x.status != "supported"], excluded)

    def dataset_info(self) -> dict:
        """Dataset provenance from SOURCE.json plus corpus counts."""
        import json as _json

        src = self.cfg.data_dir / "SOURCE.json"
        info = _json.loads(src.read_text()) if src.exists() else {}
        if info.get("dataset") == "market":
            return {
                "dataset": "market",
                "data_source": "Public NSE market data (Yahoo Finance), Google News headlines, RBI press releases",
                "source_detail": info,
            }
        return {
            "dataset": "fixture",
            "data_source": "Synthetic fixture (anonymised companies)" if self.corpus.raw.synthetic else "Competition dataset",
            "source_detail": info,
        }

    def _sync_sessions(self) -> None:
        for c, s in self.state.sessions.items():
            if c in self.state.records:
                s.probability = self.state.records[c].probability

    def _apply_shocks(self) -> None:
        from app.agents.forecaster import LEAN, direction_for
        from app.portfolio.shock import apply_shock

        probs = {c: r.components.get("pre_shock", r.probability) for c, r in self.state.records.items()}
        reasons_all: dict[str, list[tuple[ShockEvent, str]]] = {}
        for s in self.state.shocks:
            probs, reasons = apply_shock(probs, s, self.corpus, self.cfg)
            for c, why in reasons.items():
                reasons_all.setdefault(c, []).append((s, why))
        for c, r in self.state.records.items():
            r.components["pre_shock"] = r.components.get("pre_shock", r.probability)
            r.probability = round(probs[c], 4)
            r.direction = direction_for(r.probability, self.state.base.get(c))
            notes = [n for n in r.confidence_notes.split(" | ") if n and not n.startswith("Shock:")]
            # keep the thesis's headline number and lean in step with the post-shock probability
            r.thesis = _THESIS_P.sub(f"at about {round(r.probability * 100)} in 100 ({LEAN[r.direction]})", r.thesis, count=1)
            for s, why in reasons_all.get(c, []):
                notes.append(why)  # already starts with "Shock: ..."
                for pid in s.source_passages:
                    p = self.corpus.passage(pid)
                    if p and all(x.passage_id != pid for x in r.citations):
                        r.citations.append(
                            Citation(
                                doc_id=p.doc_id,
                                passage_id=pid,
                                quote=p.text[:300],
                                char_start=p.char_start,
                                char_end=p.char_start + min(len(p.text), 300),
                            )
                        )
            r.confidence_notes = " | ".join(notes)

    def _portfolio(self) -> None:
        from app.portfolio.construct import build_portfolio
        from app.portfolio.shock import shock_cash_bump

        probs = {c: r.probability for c, r in self.state.records.items()}
        extra = min(0.10, sum(shock_cash_bump(s) for s in self.state.shocks))
        self.state.portfolio = build_portfolio(probs, self.corpus, self.cfg, prev=self.state.portfolio, extra_cash=extra)

    # ───────────── public API ─────────────
    def run_all(self, use_llm: bool = True, with_backtest: bool = True) -> DeskState:
        """Screen the feed, forecast every company, convene the Sabha and rebuild the portfolio."""
        from app.forecast.engine import compute_base
        from app.forecast.forensics import analyse

        t0 = time.time()
        self.state.run_id = uuid.uuid4().hex[:8]
        self.llm.new_run()
        cos = self.corpus.companies()
        self._screen()
        self.state.timings["guard"] = time.time() - t0
        self._evidence(cos)
        self.state.base = compute_base(self.corpus, self.cfg)
        self.state.forensic = {c: analyse(c, self.corpus, self.cfg) for c in cos}
        self.state.timings["numeric"] = time.time() - t0
        self.state.records = {c: self._record(c, use_llm) for c in cos}
        self.state.timings["agents"] = time.time() - t0
        self.state.shocks = self._shocks()
        self._apply_shocks()
        assess(self.state.records, self.state.base)
        self._sync_sessions()
        self.state.portfolio = None
        self._portfolio()
        if with_backtest and self.state.backtest is None:
            from app.forecast.backtest import run_backtest
            from app.portfolio.simulate import walk_forward

            self.state.backtest = run_backtest(self.corpus, self.cfg)
            self.state.simulation = walk_forward(self.corpus, self.cfg)
        self.state.timings["total"] = time.time() - t0
        return self.state

    SHOCK_WINDOW_DAYS = 14  # older shocks are already in the prices

    def _shocks(self) -> list[ShockEvent]:
        """One shock per event: many headlines about the same RBI decision collapse into one; dataset
        shocks older than the window are treated as priced in. Judge-console items are always new events."""
        import pandas as pd

        cutoff = str((pd.Timestamp(self.corpus.as_of) - pd.Timedelta(days=self.SHOCK_WINDOW_DAYS)).date())
        merged: dict[tuple, ShockEvent] = {}
        label_rank: dict[tuple, tuple[bool, float]] = {}
        for item in self.items:
            v = self.state.verdicts.get(item.item_id)
            if v is None:
                continue
            if item.added_by != "judge" and str(item.ts)[:10] < cutoff:
                continue
            text = f"{item.headline}. {item.body}"
            s = detect_shock(item, v, text, self._indexed.get(item.item_id, []))
            if not s:
                continue
            key = (s.kind, item.item_id if item.added_by == "judge" else "dataset")
            rank = (bool(_DECISION.search(item.headline or "")), v.tier)
            if key in merged:
                m = merged[key]
                if rank > label_rank[key]:  # label the event with a report of the decision, most credible first
                    m.description, m.source_item, label_rank[key] = s.description, s.source_item, rank
                m.source_passages = list(dict.fromkeys(m.source_passages + s.source_passages))[:3]
                m.magnitude_bps = m.magnitude_bps or s.magnitude_bps
            else:
                merged[key], label_rank[key] = s, rank
        return list(merged.values())

    def add_item(self, item: FeedItem, use_llm: bool = True) -> RerunResult:
        """Judge console: add one item to the feed and re-run the affected analysis live."""
        from app.portfolio.shock import diff_portfolios

        self._judge_n += 1
        self.llm.new_run()
        item = item.model_copy(update={"item_id": item.item_id or f"J{self._judge_n:03d}", "added_by": "judge"})
        before = {c: r.probability for c, r in self.state.records.items()}
        old_pf = self.state.portfolio
        self.items.append(item)
        self._screen()  # same path as dataset items: no bypass
        v = self.state.verdicts[item.item_id]
        affected = [c for c in v.companies if c in self.state.records] if v.weight > 0 else []
        if affected:
            self._evidence(affected)
            for c in affected:
                self.state.records[c] = self._record(c, use_llm)
        self.state.shocks = self._shocks()
        self._apply_shocks()
        assess(self.state.records, self.state.base)
        self._sync_sessions()
        self._portfolio()
        after = {c: r.probability for c, r in self.state.records.items()}
        changed = sorted(c for c in after if abs(after[c] - before.get(c, after[c])) > 1e-6)
        reasons = {c: self.state.records[c].confidence_notes or "re-weighted after re-run" for c in changed}
        diff = diff_portfolios(old_pf, self.state.portfolio, reasons) if old_pf and self.state.portfolio else []
        return RerunResult(
            added_item=item,
            verdict=v,
            forecasts_before=before,
            forecasts_after=after,
            changed_companies=changed,
            portfolio_diff=diff,
            explanation=self._explain_rerun(v, changed, before, after),
        )

    def _explain_rerun(self, v: ItemVerdict, changed: list[str], before: dict, after: dict) -> str:
        if v.weight == 0:
            return (
                f"The new item was NOT used: {v.reason}. No forecast moved because of it. "
                f"What would change this: {v.release_condition or 'independent confirmation in an exchange filing'}."
            )
        if not changed:
            return f"The item was accepted ({v.status}) but it did not change any forecast beyond rounding. {v.reason}"
        moves = ", ".join(f"{c}: {before[c]:.0%} → {after[c]:.0%}" for c in changed[:8])
        more = f" and {len(changed) - 8} more" if len(changed) > 8 else ""
        return f"The item was accepted ({v.status}; {v.reason}). Forecasts updated: {moves}{more}."

    def explain(self, company: str, lang: Lang = "en") -> str:
        """Plain-language explanation of one company's forecast."""
        from app.agents.explainer import explain

        return explain(self.state.records[company], lang, self.llm)
