"""Best-effort mapping of normalized SQL fragments back to original SQL lines.

sqlglot does not preserve source spans, so this is a token-similarity match:
we tokenize the fragment and the original SQL, find the best matching token
run, and map it back to a 1-based inclusive line range. ``None`` means no
confident match — that is expected and callers must handle it.
"""

from __future__ import annotations

import difflib
import re

_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+(?:\.\d+)?|'[^']*'|[<>!=]+")

_MIN_CONFIDENCE = 0.6


def _tokenize(text: str) -> list[str]:
    return [t.lower().strip("'\"") for t in _TOKEN_RE.findall(text)]


def match_fragment_lines(
    fragment_sql: str, original_sql: str
) -> tuple[int, int] | None:
    """Locate *fragment_sql* inside *original_sql*.

    Returns a 1-based inclusive ``(start_line, end_line)`` tuple, or ``None``
    when no confident match exists.
    """
    fragment_tokens = _tokenize(fragment_sql)
    if not fragment_tokens:
        return None

    original_tokens: list[str] = []
    token_lines: list[int] = []
    for line_no, line in enumerate(original_sql.splitlines(), start=1):
        for token in _tokenize(line):
            original_tokens.append(token)
            token_lines.append(line_no)
    if not original_tokens:
        return None

    matcher = difflib.SequenceMatcher(
        a=fragment_tokens, b=original_tokens, autojunk=False
    )
    blocks = [b for b in matcher.get_matching_blocks() if b.size > 0]
    if not blocks:
        return None

    matched = sum(b.size for b in blocks)
    if matched / len(fragment_tokens) < _MIN_CONFIDENCE:
        return None

    start_idx = min(b.b for b in blocks)
    end_idx = max(b.b + b.size - 1 for b in blocks)
    return token_lines[start_idx], token_lines[end_idx]
