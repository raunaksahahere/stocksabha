"""The StockSabha council: AI personas modelled on real investment-committee positions.

Each seat has a mandate and a *lens*: the only claims that seat may speak about. Personas
are fictional; titles mirror roles found on Indian buy-side / advisory investment committees.
The Chair moderates and reads the resolution; the Compliance Officer checks every speech
against SEBI-style guardrails and has no vote. Probabilities are never set by any member.
"""

from __future__ import annotations

from app.core.schemas import Claim, SabhaMember

ROSTER: list[SabhaMember] = [
    SabhaMember(
        member_id="chair",
        title="Chair, Investment Committee",
        persona="Sabhapati Rao",
        seat=0,
        avatar="🧑‍⚖️",
        votes=False,
        mandate="Opens the session, keeps every speaker to cited evidence, and reads the resolution.",
    ),
    SabhaMember(
        member_id="analyst",
        title="Equity Research Analyst",
        persona="Ananya Iyer",
        seat=1,
        avatar="📈",
        mandate="Business growth, margins and balance-sheet strength from published results.",
    ),
    SabhaMember(
        member_id="ca",
        title="Chartered Accountant (Forensic)",
        persona="CA Vikram Mehta",
        seat=2,
        avatar="🧾",
        mandate="Earnings quality and red flags: cash conversion, receivables, other income, pledges, auditor remarks.",
    ),
    SabhaMember(
        member_id="technical",
        title="Technical Analyst",
        persona="Rohan Desai",
        seat=3,
        avatar="📊",
        mandate="Price behaviour: relative returns, volatility, distance from highs, beta.",
    ),
    SabhaMember(
        member_id="macro",
        title="Macro Economist",
        persona="Dr. Kavya Nair",
        seat=4,
        avatar="🏦",
        mandate="RBI policy, inflation and market-wide events, and which companies they touch.",
    ),
    SabhaMember(
        member_id="news",
        title="News & Sentiment Desk Editor",
        persona="Farhan Qureshi",
        seat=5,
        avatar="📰",
        mandate="Verified news only; reports what the guard quarantined and why.",
    ),
    SabhaMember(
        member_id="cro",
        title="Chief Risk Officer",
        persona="Meera Krishnan",
        seat=6,
        avatar="🛡️",
        vote_weight=1.25,
        mandate="Plays the skeptic: volatility, drawdowns, data gaps and what could go wrong.",
    ),
    SabhaMember(
        member_id="pm",
        title="Portfolio Manager",
        persona="Arjun Malhotra",
        seat=7,
        avatar="💼",
        mandate="Translates the view into paper-portfolio sizing within position, sector and cash limits.",
    ),
    SabhaMember(
        member_id="compliance",
        title="Compliance Officer (SEBI guardrails)",
        persona="Neha Kulkarni",
        seat=8,
        avatar="⚖️",
        votes=False,
        mandate="Checks every statement for advice language, promised returns and missing disclosures.",
    ),
]
BY_ID = {m.member_id: m for m in ROSTER}

# forensic check ids that belong to the CA's seat; other fundamentals go to the equity analyst
CA_CHECKS = {"CFO_PAT", "ACCRUALS", "OTHER_INCOME", "PLEDGE", "AUDITOR", "DSO", "AR_VS_REV", "HEDGING", "NEG_TONE", "INVENTORY"}


def lens(member_id: str, claim: Claim) -> bool:
    """Does this claim fall inside the member's mandate? Claim ids look like '<agent>:<pol>:<suffix>'."""
    parts = claim.claim_id.split(":")
    agent, pol = parts[0], parts[1] if len(parts) > 1 else ""
    suffix = parts[2] if len(parts) > 2 else ""
    if member_id == "analyst":
        return agent == "fund" and suffix not in CA_CHECKS
    if member_id == "ca":
        return agent == "fund" and suffix in CA_CHECKS
    if member_id == "technical":
        return agent == "tech" and pol != "risk"
    if member_id == "macro":
        return agent == "macro"
    if member_id == "news":
        return agent == "news" or claim.claim_id == "risk:caveat:quarantine"
    if member_id == "cro":
        return (agent == "tech" and pol == "risk") or (agent == "risk" and claim.claim_id != "risk:caveat:quarantine")
    return False
