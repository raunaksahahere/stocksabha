from app.agents.risk_meter import assess, why_not
from app.core.schemas import BaseForecast, Claim, ForecastRecord


def _rec(c, direction="neutral", q=70.0, excluded=(), risk=(), bull=(), bear=()):
    return ForecastRecord(
        company=c,
        direction=direction,
        probability=0.5,
        thesis="t",
        quality_score=q,
        excluded_evidence=list(excluded),
        risk_notes=list(risk),
        bull_case=list(bull),
        bear_case=list(bear),
    )


def _claim(cid, text, status="supported"):
    return Claim(claim_id=cid, text=text, status=status)


def test_calm_stock_is_level_one_and_says_why():
    base = {
        c: BaseForecast(company=c, base_logit=0, signal=0, features={"vol60": v, "beta": 0.8, "d52": -0.05})
        for c, v in zip("ABCDE", (0.15, 0.20, 0.25, 0.30, 0.35))
    }
    recs = {c: _rec(c) for c in base}
    assess(recs, base)
    assert recs["A"].risk_level == 1 and "no elevated risk" in recs["A"].risk_factors[0]
    assert recs["E"].risk_level == 3  # top-20% volatility counts two points


def test_factors_accumulate_and_cap_at_five():
    base = {
        "X": BaseForecast(company="X", base_logit=0, signal=0, features={"vol60": 0.9, "beta": 1.6, "d52": -0.4}),
        "Y": BaseForecast(company="Y", base_logit=0, signal=0, features={"vol60": 0.1}),
    }
    recs = {
        "X": _rec("X", q=35, excluded=("i1", "i2"), risk=(_claim("risk:event:results", "Results on 20 Dec."),)),
        "Y": _rec("Y"),
    }
    assess(recs, base)
    x = recs["X"]
    assert x.risk_level == 5 and x.risk_label == "Very high risk" and len(x.risk_factors) == 6


def test_why_not_argues_against_the_lean():
    r = _rec(
        "Z",
        direction="outperform",
        bull=(_claim("b", "Revenue grew 12%."),),
        bear=(_claim("x", "Margins fell 3 points."), _claim("y", "Unverified gossip.", status="unverified")),
    )
    r.what_would_change_my_mind = ["A newer filing showing falling orders."]
    out = why_not(r)
    assert out[0] == "Margins fell 3 points." and "Unverified gossip." not in out and out[-1].startswith("A newer filing")
