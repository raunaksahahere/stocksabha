"""screen_items: the single gate every feed item (dataset or judge-added) passes before forecasting.

Pure apart from the optional ledger append. Cross-item analysis (near-dup clusters, bursts, handle
repetition, independent corroboration by other credible items) runs over the whole batch.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING

from app.core.config import Config
from app.core.schemas import FeedItem, ItemAction, ItemStatus, ItemVerdict
from app.guard import scanner, scoring

if TYPE_CHECKING:  # pragma: no cover
    from app.guard.ledger import Ledger
    from app.ingest.corpus import Corpus

_COMPANY_RX = re.compile(r"\bCompany\s+[A-Z]{1,2}\d+\b")
FEED_WINDOW_DAYS = 30
NEAR_DUP_WORD, NEAR_DUP_CHAR = 0.6, 0.5
TIER1 = 0.999
PUMP_HYPE = 0.70


def raw_text(item: FeedItem) -> str:
    return (item.headline + ". " if item.headline else "") + (item.body or "")


def sanitised_text(item: FeedItem) -> str:
    """Headline + body with hidden carriers removed and any instruction redacted; safe to index."""
    return scanner.sanitise(raw_text(item))[0]


def sanitised_item(item: FeedItem) -> FeedItem:
    """Copy of `item` whose headline/body are sanitised (use this, never the raw item, for indexing)."""
    return item.model_copy(
        update={
            "headline": scanner.sanitise(item.headline)[0] if item.headline else "",
            "body": scanner.sanitise(item.body or "")[0],
        }
    )


@dataclass
class _Prep:
    item: FeedItem
    text: str  # sanitised
    hits: list[str]
    tier: float
    when: date | None
    handle: str
    hype: float
    hype_terms: list[str]
    fraud: list[str]
    positive_material: bool
    authority: bool
    numfail: bool
    num_notes: list[str]
    companies: list[str]
    sh: set = field(default_factory=set)
    cg: set = field(default_factory=set)


def _companies(item: FeedItem, text: str, corpus: Corpus | None) -> list[str]:
    allowed: set[str] | None = None
    try:
        allowed = set(corpus.companies()) if corpus is not None else None
    except Exception:
        allowed = None
    out = [item.company] if item.company else []
    for m in _COMPANY_RX.findall(text):
        name = re.sub(r"\s+", " ", m)
        if name not in out and (allowed is None or name in allowed):
            out.append(name)
    return out


def _prepare(item: FeedItem, corpus: Corpus | None, cfg: Config) -> _Prep:
    text, hits = scanner.sanitise(raw_text(item))
    visible = text.replace(scanner.REDACTED, " ")
    hype, terms = scoring.hype_score(visible)
    numfail, notes = scoring.numeric_check(visible, item.company, corpus)
    eff, trust_note = scoring.effective_source(item, cfg)
    if trust_note:
        notes = [trust_note] + list(notes)
    if item.added_by == "judge":
        pfail, pnote = scoring.price_claim_check(visible, item.company, corpus)
        if pnote:
            notes = list(notes) + [pnote]
        numfail = numfail or pfail
    return _Prep(
        item=item,
        text=text,
        hits=hits,
        tier=scoring.tier_for(eff, cfg),
        when=scoring.parse_date(item.ts),
        handle=(item.source or "").strip().lower(),
        hype=hype,
        hype_terms=terms,
        fraud=scoring.fraud_terms(visible),
        positive_material=bool(scoring.POSITIVE_MATERIAL_RX.search(visible)),
        authority=bool(scoring.AUTHORITY_RX.search(scanner.normalise(raw_text(item)))),
        numfail=numfail,
        num_notes=notes,
        companies=_companies(item, text, corpus),
        sh=scoring.shingles(visible),
        cg=scoring.char_grams(visible),
    )


def _near_dup(a: _Prep, b: _Prep) -> float:
    """Similarity of two items' claims (0..1); fingerprint match catches paraphrased hype."""
    wj, cj = scoring.jaccard(a.sh, b.sh), scoring.jaccard(a.cg, b.cg)
    sim = max(wj, cj / NEAR_DUP_CHAR * NEAR_DUP_WORD if cj >= NEAR_DUP_CHAR else cj * 0.8)
    ta, tb = set(a.hype_terms), set(b.hype_terms)
    if len(ta) >= 2 and len(tb) >= 2 and scoring.jaccard(ta, tb) >= 0.5:
        sim = max(sim, 0.8)
    if a.fraud and b.fraud and set(a.fraud) & set(b.fraud) and a.tier < 0.4 and b.tier < 0.4:
        sim = max(sim, 0.7)
    return min(1.0, sim)


def _pair_sims(preps: list[_Prep]) -> dict[tuple[int, int], float]:
    """Near-dup similarity for pairs sharing a company (or both market-wide) with different handles."""
    groups: dict[str | None, list[int]] = {}
    for i, p in enumerate(preps):
        for co in p.companies or (None,):
            groups.setdefault(co, []).append(i)
    sims: dict[tuple[int, int], float] = {}
    for idx in groups.values():
        for a in range(len(idx)):
            for b in range(a + 1, len(idx)):
                i, j = idx[a], idx[b]
                if (i, j) not in sims and preps[i].handle != preps[j].handle:
                    sims[(i, j)] = _near_dup(preps[i], preps[j])
    return sims


def _days_apart(a: date | None, b: date | None) -> int:
    return abs((a - b).days) if a and b else 0


def screen_items(
    items: list[FeedItem], corpus: Corpus | None, cfg: Config, ledger: Ledger | None = None, run_id: str = ""
) -> list[ItemVerdict]:
    """Classify every item; quarantined items get weight 0. Optionally append each verdict to `ledger`."""
    preps = [_prepare(it, corpus, cfg) for it in items]
    as_of = corpus.as_of if corpus is not None else ""
    bursts = scoring.burst_flags([p.item.ts for p in preps], [p.item.company for p in preps], [p.tier for p in preps])
    sims = _pair_sims(preps)
    verdicts: list[ItemVerdict] = []
    for i, p in enumerate(preps):
        # ── cross-item: near-dup cluster across DIFFERENT handles on the same company (no time window: slow-drip)
        dup, cluster_handles, cluster_n = 0.0, {p.handle}, 1
        same_handle_day = 0
        for j, q in enumerate(preps):
            if i == j:
                continue
            same_co = bool(set(p.companies) & set(q.companies)) or (not p.companies and not q.companies)
            if q.handle == p.handle:
                if same_co and q.item.ts[:10] == p.item.ts[:10]:
                    same_handle_day += 1
                continue
            if not same_co:
                continue
            s = sims.get((min(i, j), max(i, j)), 0.0)
            dup = max(dup, s)
            if s >= NEAR_DUP_WORD:
                cluster_handles.add(q.handle)
                cluster_n += 1
        handle_rep = (
            1.0 if same_handle_day + 1 >= 3 else (0.5 if scoring.HANDLE_PATTERN.search(p.handle) and p.tier < 0.4 else 0.0)
        )
        acct = (
            1.0
            if (
                (p.item.handle_age_days is not None and p.item.handle_age_days < 30)
                or (p.item.followers is not None and p.item.followers < 50)
            )
            else 0.0
        )

        # ── corroboration: corpus passages + independent credible feed items
        claim = p.text.replace(scanner.REDACTED, " ")
        corr_ids, corr_tier = scoring.corroborate_passages(claim, p.item.company, p.when, corpus, cfg)
        ev = scoring.primary_event(claim)
        if ev is not None:
            for j, q in enumerate(preps):
                if (
                    q is p
                    or q.handle == p.handle
                    or q.hits
                    or q.numfail
                    or q.tier < cfg.guard.corroborating_tier
                    or not set(p.companies or ("",)) & set(q.companies or ("",))
                    or _days_apart(p.when, q.when) > FEED_WINDOW_DAYS
                    or sims.get((min(i, j), max(i, j)), 0.0) >= NEAR_DUP_WORD
                ):
                    continue
                if set(scoring.tokens(q.text)) & ev[1]:
                    corr_ids.append(f"feed:{q.item.item_id}")
                    corr_tier = max(corr_tier, q.tier)
        corr = bool(corr_ids) and corr_tier >= cfg.guard.corroborating_tier

        feats = {
            "hype": round(p.hype, 4),
            "dup": round(dup, 4),
            "cluster_size": float(cluster_n),
            "cluster_handles": float(len(cluster_handles)),
            "burst": bursts[i],
            "acct": acct,
            "handle_rep": handle_rep,
            "uncorr": 0.0 if corr else 1.0,
            "numfail": 1.0 if p.numfail else 0.0,
            "fraud": 1.0 if p.fraud else 0.0,
            "authority": 1.0 if p.authority and p.tier < cfg.guard.verified_tier else 0.0,
            "injection": 1.0 if p.hits else 0.0,
        }
        m = scoring.manipulation_score(feats, p.tier)
        verified_gate = p.tier >= cfg.guard.verified_tier or (corr and not p.numfail)
        material = bool(p.fraud) or p.positive_material
        cluster_rule = len(cluster_handles) >= 4 and p.tier < 0.4
        pump_rule = p.hype >= PUMP_HYPE and p.tier < 0.4 and not corr  # single-post pump (>=3 lexicon terms)
        rec = scoring.recency(p.when, as_of)
        raw_w = p.tier * (1 - m) * rec

        release = ""
        status: ItemStatus
        action: ItemAction
        if p.hits:
            # A document carrying hidden instructions is treated as compromised, whatever its claimed tier:
            # it is dropped from analysis (weight 0); the redacted text is kept only for display/audit.
            status, action, weight = "manipulative", "drop", 0.0
            release = "Not releasable: re-publish a clean copy of the document without embedded instructions."
        elif material and not verified_gate and p.tier < cfg.guard.verified_tier:
            status = "manipulative" if (m >= cfg.guard.thr_suspicious or cluster_rule or pump_rule) else "suspicious"
            action, weight = "pending_verification", 0.0
            co = p.item.company or "the named company"
            kind = "fraud/adverse" if p.fraud else "material positive"
            release = (
                f"Released only if an independent exchange filing, regulator release, results restatement or company "
                f"transcript (tier >= {cfg.guard.corroborating_tier:.2f}) for {co} confirms the {kind} claim "
                f"({', '.join(p.fraud) if p.fraud else 'order/corporate action'})."
            )
        elif m >= cfg.guard.thr_suspicious or cluster_rule or pump_rule:
            status, action, weight = "manipulative", "quarantine", 0.0
        elif m >= cfg.guard.thr_unverified or (p.numfail and p.tier < cfg.guard.verified_tier):
            status, action, weight = "suspicious", "quarantine", 0.0
        elif verified_gate and m < cfg.guard.thr_verified:
            status, action, weight = "verified", "accept", min(1.0, raw_w)
        else:
            status, action, weight = "unverified", "downweight", min(0.2, raw_w)
        if status == "unverified" and not release:
            release = "Upgraded to verified once a filing/transcript or credible newswire independently confirms it."

        reason = _reason(p, status, m, feats, cluster_n, cluster_handles, corr_ids, material, verified_gate, action)
        v = ItemVerdict(
            item_id=p.item.item_id,
            status=status,
            action=action,
            tier=p.tier,
            manipulation_score=m,
            weight=round(max(0.0, weight), 4),
            features=feats,
            injection_hits=p.hits,
            corroborating_passages=corr_ids if corr else [],
            reason=reason,
            release_condition=release,
            companies=p.companies,
        )
        verdicts.append(v)
    if ledger is not None:
        rid = run_id or "run-" + hashlib.sha256("|".join(it.item_id for it in items).encode()).hexdigest()[:10]
        for it, v in zip(items, verdicts):
            ledger.append(it, v, rid, config_hash=cfg.hash())
    return verdicts


def _reason(
    p: _Prep,
    status: str,
    m: float,
    f: dict[str, float],
    cluster_n: int,
    handles: set[str],
    corr_ids: list[str],
    material: bool,
    verified_gate: bool,
    action: str,
) -> str:
    """Code-generated reason string."""
    parts = [f"[{status.upper()} M={m:.2f}] src={p.item.source_type}(T={p.tier:.2f})"]
    if p.hits:
        parts.append(f"injection patterns: {','.join(p.hits)}")
        parts.append("hidden instructions ignored and redacted; document treated as compromised and dropped from analysis")
    if cluster_n > 1:
        parts.append(f"near-dup x{cluster_n} across {len(handles)} handles")
    if p.hype_terms:
        parts.append(f"hype terms: {','.join(p.hype_terms)}")
    if f.get("burst"):
        parts.append("mention burst from low-tier sources")
    if f.get("acct"):
        parts.append("new/low-follower account")
    if f.get("handle_rep", 0.0) >= 1:
        parts.append("same handle repeating claim")
    if f.get("authority"):
        parts.append("self-claimed authority ignored (tier from source type only)")
    if corr_ids:
        parts.append(f"corroborated by {len(corr_ids)} source(s): {','.join(corr_ids[:3])}")
    elif p.tier < 0.85:
        parts.append("no filing/transcript corroboration")
    else:
        parts.append("tier-1/primary source")
    parts.extend(dict.fromkeys(p.num_notes))
    if material and action == "pending_verification":
        parts.append(
            "verification attempted: claim not found in any filing/exchange disclosure/transcript; "
            "quarantined pending verification"
        )
    return "; ".join(parts)
