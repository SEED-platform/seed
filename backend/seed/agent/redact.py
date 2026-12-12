"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

Best-effort removal of credentials from text before it goes into a language model prompt (adapted from the
confluence-search project). Uploaded documents can hold passwords, keys and tokens, and answers get displayed and copied,
so obvious secrets are masked first. This catches common shapes only; it is not a guarantee that no secret survives.
"""

import re

MASK = "[REDACTED]"

_SECRET_WORDS = (
    r"pass(?:word|wd|phrase)?|pwd|secret|token|api[_ -]?key|access[_ -]?key|private[_ -]?key|client[_ -]?secret|"  # noqa: S105
    r"credentials?|auth(?:orization)?"
)

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.DOTALL), MASK),
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), MASK),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b|\bgithub_pat_[A-Za-z0-9_]{30,}\b"), MASK),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"), MASK),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), MASK),
    (re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{16,}"), r"\1 " + MASK),
    # user:password@host inside a URL
    (re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://[^\s:/@]+):[^\s@/]+@"), r"\1:" + MASK + "@"),
    # password = value, "token": "value", secret: value (a quoted value may contain spaces)
    (
        re.compile(
            rf"""(?ix)
            (\b(?:[\w.-]*[_.-])?(?:{_SECRET_WORDS})s?["']?\s*(?:[:=]|\bis\b)\s*)
            (?:"[^"\r\n]{{1,200}}"|'[^'\r\n]{{1,200}}'|[^\s"',;]{{1,200}})
            """
        ),
        r"\1" + MASK,
    ),
]

_TABLE_CELL = re.compile(rf"(?i)(\b(?:{_SECRET_WORDS})s?[ \t]*\|[ \t]*)([^|\r\n]*)")


def _mask_cell(match: re.Match[str]) -> str:
    value = match.group(2).strip()
    # Credentials are usually one token with a digit or symbol; this spares header cells like "Token | Expires"
    secret_like = value and " " not in value and re.search(r"\w", value) and (len(value) >= 12 or re.search(r"[\d\W]", value))
    return match.group(1) + MASK if secret_like else match.group(0)


def redact(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return _TABLE_CELL.sub(_mask_cell, text)
