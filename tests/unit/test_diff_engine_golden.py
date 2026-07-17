"""WP-09 gate test — diff engine vs the 12 golden semantics fixtures.

Gate input B thresholds (PLAN §13.2 / PACKETS WP-09):

(a) >=1 correct detection in every pattern family P1–P5 across the 10
    divergent models;
(b) >=8/10 divergent models detected with their expected pattern family;
(c) ZERO findings on canonical-vs-itself, and zero on the canonical asset of
    the *other* metric (which must come back finding-free — the engine
    refuses to diff an asset that does not expose the metric instead of
    guessing P-codes at it);
(d) bail-out fingerprints -> UNKNOWN with a reason, never a guessed verdict.

Prints a per-model scoreboard on failure.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from metriccourt.diff.engine import DiffContext, compare_asset_to_canonical
from metriccourt.domain import MetricSpec, SqlSemantics, VerdictStatus

REPO_ROOT = Path(__file__).resolve().parents[2]
SEMANTICS_DIR = REPO_ROOT / "tests" / "fixtures" / "semantics"
EXPECTED_PATH = REPO_ROOT / "demo" / "expected_findings.yml"

# WP-11 demo config values (configs/metriccourt.demo.yml).
REQUIRED_FILTER_CONCEPTS = {
    "revenue": ("status", "test_account", "soft_delete", "refund"),
    "active_users": ("bot", "test_account", "soft_delete", "active_status"),
}
CANONICAL_MODEL = {"revenue": "fct_revenue", "active_users": "fct_active_users"}


def load_semantics(model: str) -> SqlSemantics:
    payload = json.loads((SEMANTICS_DIR / f"{model}.json").read_text())
    return SqlSemantics.model_validate(payload)


def load_expected() -> dict[str, dict]:
    return yaml.safe_load(EXPECTED_PATH.read_text())["models"]


def make_context(metric: str) -> DiffContext:
    required = REQUIRED_FILTER_CONCEPTS[metric]
    return DiffContext(
        metric=MetricSpec(
            name=metric,
            canonical_dbt_unique_id=f"model.metriccourt_demo.{CANONICAL_MODEL[metric]}",
            required_filter_concepts=required,
        ),
        table_profiles={},
        required_filter_concepts=required,
    )


@pytest.fixture(scope="module")
def expected() -> dict[str, dict]:
    return load_expected()


@pytest.fixture(scope="module")
def scoreboard(expected) -> list[dict]:
    """One row per divergent model: expected codes, actual codes, detected?"""
    rows = []
    for model, spec in expected.items():
        if spec["role"] != "divergent":
            continue
        metric = spec["metric"]
        canonical = load_semantics(CANONICAL_MODEL[metric])
        candidate = load_semantics(model)
        verdict = compare_asset_to_canonical(canonical, candidate, make_context(metric))
        actual_codes = sorted({str(f.reason_code) for f in verdict.findings})
        expected_codes = sorted(spec["reason_codes"])
        rows.append(
            {
                "model": model,
                "metric": metric,
                "status": str(verdict.status),
                "expected": expected_codes,
                "actual": actual_codes,
                "detected": set(expected_codes) <= set(actual_codes),
            }
        )
    return rows


def _format_scoreboard(rows: list[dict]) -> str:
    lines = ["", "model            metric        det  expected -> actual"]
    for row in rows:
        lines.append(
            f"{row['model']:<16} {row['metric']:<13} "
            f"{'YES' if row['detected'] else 'NO ':<4} "
            f"{','.join(row['expected'])} -> {','.join(row['actual']) or '(none)'}"
        )
    return "\n".join(lines)


def test_gate_a_every_pattern_family_detected(scoreboard):
    detected_families = {
        code[:2]
        for row in scoreboard
        if row["detected"]
        for code in row["expected"]
    }
    assert detected_families >= {"P1", "P2", "P3", "P4", "P5"}, _format_scoreboard(
        scoreboard
    )


def test_gate_b_at_least_8_of_10_divergent_models_detected(scoreboard):
    assert len(scoreboard) == 10, _format_scoreboard(scoreboard)
    detected = sum(1 for row in scoreboard if row["detected"])
    assert detected >= 8, _format_scoreboard(scoreboard)


def test_gate_b_divergent_models_get_divergent_status(scoreboard):
    for row in scoreboard:
        assert row["status"] == "divergent", _format_scoreboard(scoreboard)


@pytest.mark.parametrize("metric", ["revenue", "active_users"])
def test_gate_c_canonical_vs_itself_zero_findings(metric):
    canonical = load_semantics(CANONICAL_MODEL[metric])
    verdict = compare_asset_to_canonical(canonical, canonical, make_context(metric))

    assert verdict.findings == ()
    assert verdict.status == VerdictStatus.CONFORMING


@pytest.mark.parametrize(
    ("metric", "other_metric"),
    [("revenue", "active_users"), ("active_users", "revenue")],
)
def test_gate_c_canonical_vs_other_metric_canonical_zero_findings(
    metric, other_metric
):
    """The other metric's canonical must never collect P-codes.

    It does not expose this metric at all, so the engine refuses to diff it
    (UNKNOWN with a reason) rather than accusing a perfectly good canonical.
    """
    canonical = load_semantics(CANONICAL_MODEL[metric])
    other_canonical = load_semantics(CANONICAL_MODEL[other_metric])
    verdict = compare_asset_to_canonical(
        canonical, other_canonical, make_context(metric)
    )

    assert verdict.findings == ()
    assert verdict.status == VerdictStatus.UNKNOWN
    assert verdict.unknown_reason


def test_gate_d_bailout_fixture_unknown_with_reason():
    canonical = load_semantics("fct_revenue")
    bailed = load_semantics("rev_ops").model_copy(
        update={
            "parse_ok": False,
            "parse_error": "sqlglot bail-out: unresolved jinja block",
            "normalized_sql": "",
            "filters": (),
            "aggregates": (),
            "joins": (),
            "time_dimensions": (),
        }
    )

    verdict = compare_asset_to_canonical(canonical, bailed, make_context("revenue"))

    assert verdict.status == VerdictStatus.UNKNOWN
    assert verdict.findings == ()
    assert verdict.unknown_reason
    assert "jinja" in verdict.unknown_reason


def test_gate_d_unparseable_canonical_is_unknown_not_guessed():
    canonical = load_semantics("fct_revenue").model_copy(
        update={"parse_ok": False, "parse_error": "sqlglot bail-out: bad dialect"}
    )
    candidate = load_semantics("rev_ops")

    verdict = compare_asset_to_canonical(canonical, candidate, make_context("revenue"))

    assert verdict.status == VerdictStatus.UNKNOWN
    assert verdict.findings == ()
    assert verdict.unknown_reason


def test_findings_carry_required_evidence(scoreboard, expected):
    """Every finding on every divergent model is fully attributed."""
    for model, spec in expected.items():
        if spec["role"] != "divergent":
            continue
        metric = spec["metric"]
        canonical = load_semantics(CANONICAL_MODEL[metric])
        candidate = load_semantics(model)
        verdict = compare_asset_to_canonical(canonical, candidate, make_context(metric))
        for finding in verdict.findings:
            assert finding.finding_id
            assert finding.deterministic_summary
            assert finding.canonical_asset_id == canonical.asset.asset_id
            assert finding.candidate_asset_id == candidate.asset.asset_id
            assert finding.canonical_fragment or finding.candidate_fragment
