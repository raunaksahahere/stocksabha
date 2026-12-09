"""Single source of truth for every data contract in the desk.

All tracks (guard, forecast, portfolio, agents, api) import from here. Changing a
field means changing it for everyone, so keep edits additive.

Company IDs are anonymised dataset codes such as "Company A17". Nothing in this
codebase tries to map them to real companies or dates.
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

DISCLAIMER = "Educational research, not investment advice. Paper trading only."

# ───────────────────────────── documents & passages ─────────────────────────────
DocType = Literal["filing", "transcript", "result", "macro", "news", "social", "price_summary", "profile"]


class Passage(BaseModel):
    """A citable slice of a source document."""

    passage_id: str  # "{doc_id}#p-0012"
    doc_id: str
    company: Optional[str] = None  # None => macro / market-wide
    doc_type: str
    date: str  # ISO yyyy-mm-dd (dataset-shifted date)
    title: str = ""
    section: str = ""
    speaker: str = ""
    char_start: int  # offsets into the document's canonical text
    char_end: int
    text: str
    derived: bool = False  # True for code-computed passages (e.g. price summaries)


class Document(BaseModel):
    """A source document: filing, transcript, result, news, macro release or derived price summary."""

    doc_id: str
    doc_type: str
    company: Optional[str] = None
    date: str
    title: str = ""
    source: str = ""  # publisher / handle / "exchange_filing" ...
    source_path: str = ""
    text: str  # canonical text, never re-normalised after storing


# ───────────────────────────── citations & claims ─────────────────────────────
class Citation(BaseModel):
    """A verbatim quote from a passage, attached by code with its character offsets."""

    doc_id: str
    passage_id: str
    quote: str  # verbatim slice of the passage text, attached by code
    char_start: int
    char_end: int


ClaimStatus = Literal["supported", "insufficient_evidence", "unverified"]
ClaimKind = Literal["fact", "numeric", "opinion", "inference"]
Polarity = Literal["positive", "negative", "neutral"]
Magnitude = Literal["low", "medium", "high"]
Direction = Literal["outperform", "underperform", "neutral"]
Confidence = Literal["low", "medium", "high"]
Conviction = Literal["low", "medium"]  # judge magnitude, seat conviction, resolution magnitude
JudgeStance = Literal["lean_outperform", "neutral", "lean_underperform"]
ShockKind = Literal["rate_hike", "rate_cut", "market_crash", "sector_shock", "company_event"]
Lang = Literal["en", "hi"]


class Claim(BaseModel):
    """One statement with the citations that support it."""

    claim_id: str
    text: str
    kind: ClaimKind = "fact"
    citations: list[Citation] = Field(default_factory=list)
    status: ClaimStatus = "unverified"


class LLMClaim(BaseModel):
    """What an LLM is allowed to emit: passage aliases only, never quotes or offsets."""

    claim: str = Field(max_length=300)
    passage_ids: list[str] = Field(min_length=1, max_length=3)


class LLMAnswer(BaseModel):
    """Schema the LLM must answer in: claims citing passage ids, or insufficient evidence."""

    claims: list[LLMClaim] = Field(default_factory=list)
    insufficient_evidence: bool = False


# ───────────────────────────── feed & manipulation ─────────────────────────────
SourceType = Literal["exchange_filing", "regulator", "company_transcript", "newswire", "aggregator", "social", "unknown"]


class FeedItem(BaseModel):
    """A news, social or filing item entering the desk; its text is untrusted."""

    item_id: str
    ts: str  # ISO date or datetime
    source_type: SourceType = "unknown"
    source: str = ""  # outlet name or @handle
    handle_age_days: Optional[int] = None
    followers: Optional[int] = None
    company: Optional[str] = None  # claimed company, if any
    headline: str = ""
    body: str = ""
    url: Optional[str] = None  # link to the original; official tiers for external items require an official domain
    added_by: Literal["dataset", "judge"] = "dataset"


ItemStatus = Literal["verified", "unverified", "suspicious", "manipulative"]
ItemAction = Literal["accept", "downweight", "quarantine", "drop", "sanitise", "pending_verification"]


class ItemVerdict(BaseModel):
    """The guard's decision on one feed item: status, action, weight and the reason."""

    item_id: str
    status: ItemStatus
    action: ItemAction
    tier: float  # source credibility prior T in [0,1]
    manipulation_score: float  # M in [0,1]
    weight: float  # effective forecast weight; 0 when quarantined
    features: dict[str, float] = Field(default_factory=dict)
    injection_hits: list[str] = Field(default_factory=list)
    corroborating_passages: list[str] = Field(default_factory=list)
    reason: str  # code-generated, human-readable
    release_condition: str = ""  # what would flip this item to verified
    companies: list[str] = Field(default_factory=list)


# ───────────────────────────── evidence & forecasts ─────────────────────────────
class Evidence(BaseModel):
    """A verified, cited signal about one company with its polarity and credibility."""

    evidence_id: str
    company: str
    source_item: Optional[str] = None  # feed item id, if from the feed
    polarity: Polarity
    magnitude: Magnitude
    credibility: float = Field(ge=0.0, le=1.0)
    claim: Claim


class ForecastRecord(BaseModel):
    """One company's four-week forecast with thesis, citations, risk meter and caveats."""

    company: str
    horizon_days: int = 20  # ~4 weeks of trading days
    event: Literal["outperform_index"] = "outperform_index"
    direction: Direction
    probability: float = Field(ge=0.0, le=1.0)  # P(event)
    confidence_label: Confidence = "low"
    thesis: str  # plain language
    bull_case: list[Claim] = Field(default_factory=list)
    bear_case: list[Claim] = Field(default_factory=list)
    risk_notes: list[Claim] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    excluded_evidence: list[str] = Field(default_factory=list)  # quarantined feed item ids
    what_would_change_my_mind: list[str] = Field(default_factory=list)
    confidence_notes: str = ""
    quality_score: Optional[float] = None  # CA-lens 0-100
    components: dict[str, float] = Field(default_factory=dict)  # base_rate, signal, text_tilt (logit)
    insufficient_evidence: bool = False
    risk_level: Optional[int] = Field(default=None, ge=1, le=5)  # beginner risk meter, relative to covered stocks
    risk_label: str = ""
    risk_factors: list[str] = Field(default_factory=list)
    why_not: list[str] = Field(default_factory=list)  # strongest verified points against the desk's own lean
    disclaimer: str = DISCLAIMER


# ───────────────────────────── portfolio ─────────────────────────────
class PortfolioPosition(BaseModel):
    """One paper-portfolio holding with its rationale and risk note."""

    company: str
    weight: float
    benchmark_weight: float
    sector: str = ""
    rationale: str = ""
    risk_note: str = ""


class Portfolio(BaseModel):
    """The paper portfolio: positions, cash, constraints, risk metrics, limit checks and stress results."""

    as_of: str
    cash_weight: float
    positions: list[PortfolioPosition]
    constraints: dict[str, float]
    risk: dict[str, float] = Field(default_factory=dict)  # projected vol, tracking error, VaR...
    stress: dict[str, float] = Field(default_factory=dict)  # scenario -> portfolio return
    limit_checks: dict[str, bool] = Field(default_factory=dict)
    sectors_inferred: bool = False
    disclaimer: str = DISCLAIMER


class TradeDiff(BaseModel):
    """A change in one holding's weight after a shock, with the reason."""

    company: str
    old_weight: float
    new_weight: float
    reason: str


class RerunResult(BaseModel):
    """What changed after a judge-submitted item: verdict, forecast moves and trades."""

    added_item: FeedItem
    verdict: ItemVerdict
    forecasts_before: dict[str, float]
    forecasts_after: dict[str, float]
    changed_companies: list[str]
    portfolio_diff: list[TradeDiff] = Field(default_factory=list)
    explanation: str
    disclaimer: str = DISCLAIMER


# ───────────────────────────── shocks, base forecasts, findings ─────────────────────────────
class ShockEvent(BaseModel):
    """A detected market shock (rate move, crash, sector or company event) and its source."""

    shock_id: str
    kind: ShockKind
    magnitude_bps: Optional[float] = None  # for rate moves
    sectors: list[str] = Field(default_factory=list)
    companies: list[str] = Field(default_factory=list)
    description: str = ""
    source_item: Optional[str] = None  # verified feed item / macro passage that justifies the shock
    source_passages: list[str] = Field(default_factory=list)


class BaseForecast(BaseModel):
    """Numeric-model output for one company BEFORE any text tilt."""

    company: str
    base_logit: float  # logit of shrunk base rate b
    signal: float  # composite z-score S (prior-signed features)
    signal_confidence: float = Field(ge=0.0, le=1.0, default=0.5)  # c
    features: dict[str, float] = Field(default_factory=dict)
    feature_notes: list[str] = Field(
        default_factory=list
    )  # plain-language drivers (derived, uncited numbers live in derived passages)


class Finding(BaseModel):
    """A CA/forensic-lens finding. Every number in `text` must appear in the cited passages."""

    item_id: str  # checklist id e.g. "CFO_PAT"
    company: str
    metric: str
    value: Optional[float] = None
    severity: int = Field(ge=1, le=5, default=1)
    direction: Literal["bullish", "bearish", "neutral"] = "neutral"
    text: str
    passage_ids: list[str] = Field(default_factory=list)
    confidence: float = 0.5


class ForensicReport(BaseModel):
    """Forensic accounting quality score with its cited findings and coverage."""

    company: str
    quality_score: Optional[float] = None  # 0-100; None if too little data
    subscores: dict[str, float] = Field(default_factory=dict)
    findings: list[Finding] = Field(default_factory=list)
    data_coverage: float = 0.0


# ───────────────────────────── the Sabha (advisory council session) ─────────────────────────────
Stance = Literal["lean_outperform", "neutral", "lean_underperform", "abstain"]


class SabhaMember(BaseModel):
    """An AI persona modelled on a real investment-committee position. Personas are fictional."""

    member_id: str
    title: str  # real-life position, e.g. "Chief Risk Officer"
    persona: str  # fictional display name
    mandate: str  # what this seat is responsible for
    avatar: str  # emoji
    seat: int  # 0 = chair; seats fan out left to right in the chamber
    votes: bool = True
    vote_weight: float = 1.0


class Speech(BaseModel):
    """One seat's statement in a Sabha session, with the claims it cites."""

    member_id: str
    stage: Literal["opening", "statement", "rebuttal", "compliance", "resolution"]
    text: str
    claim_ids: list[str] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    stance: Stance = "neutral"
    by_llm: bool = False


class Vote(BaseModel):
    """One seat's vote: stance, conviction and weight."""

    member_id: str
    stance: Stance
    conviction: Conviction = "low"
    weight: float = 1.0
    reason: str = ""


class SabhaSession(BaseModel):
    """A full council session for one company: agenda, speeches, votes and resolution."""

    session_id: str
    company: str
    as_of: str
    agenda: list[str]
    members: list[SabhaMember]
    speeches: list[Speech] = Field(default_factory=list)
    votes: list[Vote] = Field(default_factory=list)
    tally: dict[str, float] = Field(default_factory=dict)  # stance -> weighted votes
    resolution_stance: Stance = "neutral"
    resolution_magnitude: Conviction = "low"
    resolution: str = ""
    compliance_passed: bool = True
    compliance_notes: list[str] = Field(default_factory=list)
    probability: Optional[float] = None  # from the code-computed forecast, never from the council
    llm_used: bool = False
    llm_calls: int = 0
    disclaimer: str = DISCLAIMER
