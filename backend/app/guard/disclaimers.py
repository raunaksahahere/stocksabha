"""User-facing compliance text (India / SEBI aware). Every user-facing surface carries DISCLAIMER."""
from __future__ import annotations

from app.core.schemas import DISCLAIMER

FOOTER = (
    f"{DISCLAIMER} Not a SEBI-registered research analyst or investment adviser. "
    "Companies are anonymised dataset codes; probabilities are uncertain estimates."
)

RISK_DISCLOSURE = (
    "This desk is for education only: it is not investment advice and not a recommendation to buy or sell any security. "
    "It is not operated by a SEBI-registered research analyst or investment adviser. "
    "All portfolios and trades are paper trading only on an anonymised dataset; no real money is involved. "
    "Probabilities are uncertain estimates, and past patterns do not guarantee future results. "
    "No returns are promised or implied; please consult a SEBI-registered investment adviser before making any investment decision."
)

FIRST_VISIT = (
    "Welcome to the research desk. Before you continue, please note: this is educational research, not investment advice, "
    "and every portfolio here is paper trading only. Forecasts are calibrated probabilities, not predictions or promises, "
    "and unverified or manipulative news is quarantined rather than used. " + RISK_DISCLOSURE
)

__all__ = ["DISCLAIMER", "FOOTER", "RISK_DISCLOSURE", "FIRST_VISIT"]
