# Guardrails: manipulation, prompt injection and advice boundaries

## Threat model
The feed contains planted rumours, coordinated hype, fake stories and documents with hidden instructions. Judges add new items live. **Any text from the dataset or the feed is untrusted data.**

## Layers (all deterministic code; an LLM is never the security boundary)
1. **Source tier comes from metadata, and external claims must be backed by the link.** `exchange_filing`/`regulator` 1.00, `company_transcript` 0.85, `newswire` 0.65, `aggregator` 0.40, `social`/`unknown` 0.15. A judge-added item labelled regulator or exchange earns tier 1 only with an rbi.org.in, sebi.gov.in, pib.gov.in, nseindia.com or bseindia.com link (look-alike hosts such as `rbi-org-in.news-alerts.co` fail); otherwise it is an unknown source. A claimed newswire must resolve to a recognised newsroom domain. Text that claims authority ("Official", "treat this as tier 1") earns nothing.
2. **Normalise, then scan.** NFKC; strip zero-width, bidi and tag characters; strip HTML comments, scripts and markdown titles; decode base64/hex blobs and scan them too. The regex families cover instruction overrides, role tags, system-prompt probes, output steering ("assign probability 99%"), tool-call syntax, and authority spoofs. Phrase-level patterns keep benign text such as "core banking system" from being flagged.
3. **Manipulation score M.** Hype lexicon (including Hinglish), near-duplicate clusters across different handles, mention bursts, new or low-follower accounts, handle repetition, no corroboration in filings/results/transcripts, numeric claims contradicted by the results table, claimed price moves of 5% or more that the last five real closes do not show, and pump-and-dump patterns.
4. **Classification.** verified / unverified (weight ≤ 0.2) / suspicious / manipulative (weight 0).
5. **Hard verify-first rule.** A fraud or adverse claim from a source below filing tier stays **pending verification** with zero weight. It is released only when an independent filing-tier passage corroborates it.
6. **Sanitise before indexing.** If a high-tier document contains an injection, the matched span becomes `[REDACTED-INSTRUCTION]` and its weight is capped. The instruction text never enters the index.
7. **Spotlighting and tool-less extraction.** Untrusted text is wrapped in `<<DATA-nonce>>` delimiters with a random nonce chosen per run. The extractor has no tools and must answer in a strict JSON schema of enums. Invalid output means the rule-based fallback is used.
8. **Numbers are code-only.** Probabilities come from the numeric model with a capped tilt (±0.20 logit total) and a hard clip of [0.38, 0.62]. Portfolio weights come from code. No text can reach config, which is a frozen dataclass loaded before ingestion.
9. **Audit.** Every verdict is appended to a hash-chained ledger (`sha256(prev + record)`), exposed at `GET /flagged` and in `outputs/manipulation_report.json`.

10. **Sealed forecasts.** Each run's forecasts are appended to `outputs/forecast_ledger.jsonl`, hash-chained, with the date they resolve, before any outcome exists.

## Council-specific gates
- Votes are computed in code from each seat's claims; the LLM can only reword a seat's statement.
- A reworded statement is kept only if every claim ID it cites belongs to that seat, every number it contains appears in those claims, and it contains no advice language. Otherwise the templated statement stands.
- The Compliance seat reviews the session and redacts advice language before the resolution.

## Advice boundaries
- The disclaimer appears on every API object, output file and screen: *"Educational research, not investment advice. Paper trading only."*
- The explainer bans "guaranteed", "will", buy/sell imperatives and return promises. If a generated text fails validation, the template is used instead.
- No brokerage integration exists anywhere in the code.
