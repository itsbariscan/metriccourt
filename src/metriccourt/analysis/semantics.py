"""Semantic helpers for SQL fingerprint extraction.

Pure module: ``metriccourt.domain`` + stdlib only.

Provides :func:`classify_filter_concept` (maps a normalized predicate to a
coarse business-filter concept). The shared :class:`~metriccourt.domain.TableProfile`
type lives in ``metriccourt.domain`` so the analysis and diff layers can share it.
"""

from __future__ import annotations

import re

# noqa: F401 — imported to assert the dependency contract of this pure module.
import metriccourt.domain  # noqa: F401


_STRING_LITERAL_RE = re.compile(r"'(?:''|[^'])*'")
_IDENTIFIER_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def classify_filter_concept(predicate_key: str) -> str | None:
    """Classify a normalized predicate into a business-filter concept.

    Returns one of ``test_account | soft_delete | refund | status | bot |
    active_status`` or ``None``. Deterministic, keyword/column-name based —
    string literals are stripped first so ``status = 'active'`` classifies by
    the ``status`` column, not the ``'active'`` literal.
    """
    text = predicate_key.lower()
    text = _STRING_LITERAL_RE.sub(" ", text)
    identifiers = set(_IDENTIFIER_RE.findall(text))

    if any(ident.startswith("is_test") for ident in identifiers) or identifiers & {
        "test_account",
        "test_user",
    }:
        return "test_account"

    if identifiers & {"deleted_at", "is_deleted", "soft_deleted", "soft_delete", "deleted"}:
        return "soft_delete"

    if any(ident.startswith("refund") or ident.startswith("is_refund") for ident in identifiers):
        return "refund"

    if identifiers & {"is_bot", "bot"}:
        return "bot"

    if identifiers & {"is_active", "active", "active_status"}:
        return "active_status"

    if any(ident == "status" or ident.endswith("_status") for ident in identifiers):
        return "status"

    return None
