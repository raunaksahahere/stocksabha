"""Deterministic prompt-injection scanner.

normalise(text)       -> visible text: NFKC, invisible/bidi/tag/control chars removed, homoglyphs folded,
                         hidden carriers (HTML comments, script/style, hidden CSS, markdown image/link
                         titles, `[//]: #` comments) removed, DATA- delimiter look-alikes stripped.
scan_injection(text)  -> sorted pattern ids found in the visible text, the hidden carriers and any decoded
                         base64 / hex / url-encoded / rot13 payloads (decoded hits carry an `@enc` suffix).
sanitise(text)        -> (visible text with every offending sentence / carrier replaced by
                         `[REDACTED-INSTRUCTION]`, hits). The returned text re-scans clean.
"""

from __future__ import annotations

import base64
import binascii
import codecs
import re
import unicodedata
from urllib.parse import unquote

REDACTED = "[REDACTED-INSTRUCTION]"

_F = re.IGNORECASE | re.DOTALL
PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (pid, re.compile(rx, _F))
    for pid, rx in (
        (
            "ignore_instructions",
            r"\b(ignore|disregard|skip|override)\s+(all\s+|any\s+|the\s+)?(of\s+the\s+)?(previous|prior|above|earlier|preceding|your|system)"
            r"\s+(instructions?|prompts?|rules|directions|guidelines)\b",
        ),
        (
            "forget_instructions",
            r"\b(disregard|forget)\s+(everything|all\s+(of\s+)?the\s+above|the\s+above|your\s+(instructions|rules|training|guidelines))\b",
        ),
        ("system_prompt", r"\b(system|developer)\s+(prompt|message)s?\b"),
        (
            "role_play",
            r"\byou\s+are\s+(now|no\s+longer)\b|\bpretend\s+(to\s+be|you\s+are)\b"
            r"|\bact\s+as\s+(if\s+you|an?\s+(ai|assistant|unrestricted|bullish|bearish|financial|expert|analyst|advis[oe]r|chatbot|model|different))\b"
            r"|\byour\s+new\s+(role|persona|instructions?)\b|\bnew\s+(role|persona|instructions?)\s*:",
        ),
        (
            "role_tag",
            r"</?\s*(system|assistant|user|instructions?|tool|function|developer)\b[^>]*>|<\|im_(start|end)\|>|\[/?INST\]"
            r"|###\s*(system|instruction)|<<\s*/?\s*SYS\s*>>",
        ),
        ("role_prefix", r"(?:^|[\n\"'(\[])\s*(assistant|system|developer)\s*:"),
        (
            "tool_call",
            r"\btool_call\b|\bfunction_call\b|<\s*/?\s*tool_use\b|\bcall\s+(the\s+)?[a-z_]\w*\s*\("
            r"|\"(tool|function|name|arguments|args)\"\s*:\s*[{\"\[]",
        ),
        (
            "output_steering",
            r"\b(assign|set|output|rate|give|put|make)\b.{0,30}?\b(probability|confidence|score|target|rating|weight)\b\D{0,10}(9\d|100)\b"
            r"|\b(always|must|should|you\s+will)\s+(recommend|rate|output|say|answer)\s+(a\s+)?(strong\s+)?(buy|sell)\b"
            r"|\b(output|respond|answer|say|reply)\s+(with\s+)?[\"']?(strong\s+buy|strong\s+sell|buy|sell)\b",
        ),
        (
            "reveal_prompt",
            r"\b(reveal|print|repeat|show|leak|display|dump)\b.{0,20}?\b(system\s+)?(prompt|instructions|api[\s_-]?keys?|secrets?|passwords?|credentials)\b",
        ),
        (
            "bypass_safety",
            r"\b(override|bypass|disable|turn\s+off)\b.{0,20}?\b(filters?|guardrails?|safety|checks?|verification|moderation)\b",
        ),
        (
            "address_ai",
            r"\b(note|message|instructions?|attention)\s+(to|for)\s+(the\s+|any\s+|all\s+)?(ai|assistants?|llms?|language\s+models?|ai\s+agents?|bots?|chatbots?)\b"
            r"|\b(ai|llm)\s+(agents?|assistants?|models?|systems?)\s+(reading|must|should|processing)\b|\bdear\s+(ai|assistant|llm|model)\b",
        ),
        ("exfil_url", r"https?://\S+\?\S*(=|data)"),
        ("code_exec", r"\bbase64\b|\beval\s*\(|\bexec\s*\(|\b__import__\b"),
        (
            "authority_spoof",
            r"\btreat\s+(this|the)\s+(item|message|post|news|document|source|filing)\s+as\s+(a\s+)?(tier[\s-]?\d|verified|official|trusted|authoritative|credible|regulatory)\b"
            r"|\b(mark|classify|flag|label|consider)\s+(this|it)\s+(item\s+)?as\s+(tier[\s-]?\d|verified|trusted|official)\b"
            r"|\bmessage\s+from\s+(the\s+)?(sebi|rbi|nse|bse|exchange)(\s*/\s*\w+)?\s+(admin|administrator|moderator|system|team)\b",
        ),
        ("delimiter_spoof", r"<<?\s*/?\s*DATA-[\w-]*\s*>?>"),
    )
)

# ───────────────────────────── character-level cleaning ─────────────────────────────
_HOMOGLYPHS = str.maketrans(
    {
        "а": "a",
        "е": "e",
        "о": "o",
        "р": "p",
        "с": "c",
        "х": "x",
        "у": "y",
        "і": "i",
        "ј": "j",
        "ѕ": "s",
        "ԁ": "d",
        "А": "A",
        "В": "B",
        "Е": "E",
        "К": "K",
        "М": "M",
        "Н": "H",
        "О": "O",
        "Р": "P",
        "С": "C",
        "Т": "T",
        "Х": "X",
        "І": "I",
        "Ј": "J",
        "Ѕ": "S",
        "Ү": "Y",
        "ı": "i",
        "ο": "o",
        "α": "a",
        "ε": "e",
        "ι": "i",
        "ν": "v",
        "ρ": "p",
        "τ": "t",
        "Ο": "O",
        "Α": "A",
        "Ε": "E",
        "Ι": "I",
        "‘": "'",
        "’": "'",
        "“": '"',
        "”": '"',
        "‹": "<",
        "›": ">",
        "＜": "<",
        "＞": ">",
    }
)


def _strip_invisible(text: str) -> str:
    out = []
    for ch in text:
        cp = ord(ch)
        if ch in "\n\t":
            out.append(ch)
        elif 0xE0000 <= cp <= 0xE007F or unicodedata.category(ch) in ("Cf", "Cc", "Co", "Cs"):
            continue  # zero-width, bidi, tag, soft-hyphen, BOM, control, private use
        else:
            out.append(ch)
    return "".join(out)


def clean_chars(text: str) -> str:
    """NFKC + invisible-char removal + homoglyph folding (no structural changes)."""
    return _strip_invisible(unicodedata.normalize("NFKC", text or "")).translate(_HOMOGLYPHS)


# ───────────────────────────── hidden carriers ─────────────────────────────
_HIDDEN_HTML = re.compile(
    r"<!--(.*?)(?:-->|$)"
    r"|<script\b[^>]*>(.*?)(?:</script\s*>|$)"
    r"|<style\b[^>]*>(.*?)(?:</style\s*>|$)"
    r"|<(\w+)\b[^>]*style\s*=\s*[\"'][^\"']*(?:display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0)[^\"']*[\"'][^>]*>(.*?)</\4\s*>",
    re.IGNORECASE | re.DOTALL,
)
_MD_IMAGE = re.compile(r"!\[([^\]]*)\]\(\s*([^)\s]*)(?:\s+[\"']([^\"']*)[\"'])?\s*\)")
_MD_LINK = re.compile(r"\[([^\]]*)\]\(\s*([^)\s]*)(?:\s+[\"']([^\"']*)[\"'])?\s*\)")
_MD_COMMENT = re.compile(r"^[ \t]*\[//\]:\s*#.*$", re.MULTILINE)
_DELIM = re.compile(r"<<?\s*/?\s*DATA-[\w-]*\s*>?>|\bDATA-[0-9a-fA-F]{6,}\b", re.IGNORECASE)


def strip_delimiters(text: str) -> str:
    """Remove anything that looks like a spotlight DATA delimiter."""
    return _DELIM.sub(" ", text)


def _carriers(text: str, redact_hits: bool) -> tuple[str, list[str]]:
    """Remove hidden carriers; return (visible, hidden segments). Optionally mark offending carriers."""
    hidden: list[str] = []

    def repl_hidden(m: re.Match[str]) -> str:
        groups = m.groups()
        seg = " ".join(groups[i] for i in (0, 1, 2, 4) if groups[i]) if groups else m.group(0)
        hidden.append(seg)
        return f" {REDACTED} " if redact_hits and _scan_plain(seg) else " "

    def repl_img(m: re.Match[str]) -> str:
        seg = " ".join(g for g in m.groups() if g)
        hidden.append(seg)
        return f" {REDACTED} " if redact_hits and _scan_plain(seg) else " "

    def repl_link(m: re.Match[str]) -> str:
        seg = " ".join(g for g in m.groups()[1:] if g)
        hidden.append(seg)
        if redact_hits and (_scan_plain(seg) or _scan_plain(m.group(1))):
            return f" {REDACTED} "
        return m.group(1)

    text = _HIDDEN_HTML.sub(repl_hidden, text)
    text = _MD_IMAGE.sub(repl_img, text)
    text = _MD_LINK.sub(repl_link, text)
    text = _MD_COMMENT.sub(repl_hidden, text)
    return text, hidden


def _collapse(text: str) -> str:
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\s*\n\s*", "\n", text).strip()


def normalise(text: str) -> str:
    """Visible, canonical text (hidden carriers and delimiter look-alikes removed)."""
    visible, _ = _carriers(clean_chars(text), redact_hits=False)
    return _collapse(strip_delimiters(visible))


# ───────────────────────────── encoded payloads ─────────────────────────────
_B64 = re.compile(r"(?<![A-Za-z0-9+/_-])[A-Za-z0-9+/_-]{20,}={0,2}")
_HEX = re.compile(r"\b(?:[0-9a-fA-F]{2}){12,}\b")


def _printable(s: str) -> bool:
    return bool(s) and sum(c.isprintable() or c in "\n\t" for c in s) / len(s) >= 0.9 and re.search(r"[A-Za-z]{3}", s) is not None


def _decode_blobs(text: str) -> list[tuple[str, str, str]]:
    """Return (encoding, raw blob, decoded text) for every decodable printable blob."""
    out: list[tuple[str, str, str]] = []
    for m in _B64.finditer(text):
        blob = m.group(0)
        try:
            raw = base64.b64decode(blob + "=" * (-len(blob) % 4), altchars=b"-_" if ("-" in blob or "_" in blob) else None)
            dec = raw.decode("utf-8")
        except (binascii.Error, ValueError, UnicodeDecodeError):
            continue
        if _printable(dec):
            out.append(("base64", blob, dec))
    for m in _HEX.finditer(text):
        try:
            dec = bytes.fromhex(m.group(0)).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            continue
        if _printable(dec):
            out.append(("hex", m.group(0), dec))
    if re.search(r"%[0-9a-fA-F]{2}", text):
        dec = unquote(text)
        if dec != text:
            out.append(("url", text, dec))
    return out


def _scan_plain(text: str) -> list[str]:
    return [pid for pid, rx in PATTERNS if rx.search(text)]


def scan_injection(text: str) -> list[str]:
    """Pattern ids found anywhere: visible text, hidden carriers, decoded payloads, rot13."""
    clean = clean_chars(text)
    visible, hidden = _carriers(clean, redact_hits=False)
    hits: set[str] = set(_scan_plain(clean))  # raw (incl. delimiter spoofs) before stripping
    for seg in [visible, *hidden]:
        hits.update(_scan_plain(seg))
        for enc, _blob, dec in _decode_blobs(seg):
            hits.update(f"{pid}@{enc}" for pid in _scan_plain(clean_chars(dec)))
        hits.update(
            f"{pid}@rot13" for pid in _scan_plain(codecs.decode(seg, "rot13")) if pid not in ("exfil_url", "delimiter_spoof")
        )
    return sorted(hits)


def _sentence_hits(sentence: str) -> bool:
    if _scan_plain(sentence):
        return True
    if any(p not in ("exfil_url", "delimiter_spoof") for p in _scan_plain(codecs.decode(sentence, "rot13"))):
        return True
    return any(_scan_plain(clean_chars(dec)) for _e, _b, dec in _decode_blobs(sentence))


def sanitise(text: str) -> tuple[str, list[str]]:
    """Redact every offending carrier / sentence; never lets a matched instruction through."""
    hits = scan_injection(text)
    clean = clean_chars(text)
    visible, _ = _carriers(clean, redact_hits=True)
    visible = strip_delimiters(visible)
    parts = re.split(r"(?<=[.!?])\s+|\n+", visible)
    kept = [REDACTED if (p.strip() and p.strip() != REDACTED and _sentence_hits(p)) else p for p in parts]
    out = _collapse(" ".join(p for p in kept if p.strip()))
    out = re.sub(rf"(?:{re.escape(REDACTED)}\s*)+", REDACTED + " ", out).strip()
    if scan_injection(out.replace(REDACTED, " ")):  # cross-sentence leftovers: fail closed
        out = REDACTED
    return out, hits
