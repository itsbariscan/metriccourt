"""WP-11 acceptance: typer CLI + orchestrator glue.

(a) The literal acceptance command — ``metriccourt run --metric revenue
    --config configs/metriccourt.demo.yml --manifest
    tests/fixtures/manifests/toy_manifest.json --no-llm --out <dir>`` — exits 0
    fully offline and the written ``run_result.json`` round-trips through
    ``RunResult.model_validate_json``.
(b) Against the demo manifest, verdicts match ``demo/expected_findings.yml``:
    every divergent model is DIVERGENT with its expected reason codes present.
(c) ``report`` / ``writeback --dry-run`` / ``scan-repo`` subcommands work
    offline with only the analysis+diff layers installed.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from metriccourt.cli import app
from metriccourt.domain import RunResult, VerdictStatus
from metriccourt.orchestrator import run_metriccourt
from metriccourt.util.paths import ensure_out_dir, make_run_id, slugify_metric

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = REPO_ROOT / "configs" / "metriccourt.demo.yml"
TOY_MANIFEST = REPO_ROOT / "tests" / "fixtures" / "manifests" / "toy_manifest.json"
DEMO_MANIFEST = REPO_ROOT / "tests" / "fixtures" / "manifests" / "demo_manifest.json"
EXPECTED_FINDINGS = REPO_ROOT / "demo" / "expected_findings.yml"

runner = CliRunner()


def _load_run_result(out_dir: Path) -> RunResult:
    record = out_dir / "run_result.json"
    assert record.is_file(), f"missing {record}"
    return RunResult.model_validate_json(record.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# (a) literal acceptance command, offline, toy manifest


def test_acceptance_run_toy_manifest_offline(tmp_path: Path) -> None:
    out_dir = tmp_path / "mc_rev"
    result = runner.invoke(
        app,
        [
            "run",
            "--metric",
            "revenue",
            "--config",
            str(CONFIG_PATH),
            "--manifest",
            str(TOY_MANIFEST),
            "--no-llm",
            "--out",
            str(out_dir),
        ],
    )
    assert result.exit_code == 0, result.output

    run_result = _load_run_result(out_dir)
    assert run_result.metric_verdict.metric.name == "revenue"
    assert run_result.llm_used is False
    assert run_result.datahub_writeback is None
    assert run_result.analytics_agent is None
    assert re.fullmatch(r"\d{8}-\d{6}-revenue", run_result.run_id)


# ---------------------------------------------------------------------------
# (b) demo manifest verdicts match demo/expected_findings.yml


@pytest.fixture(scope="module")
def expected_models() -> dict[str, dict]:
    return yaml.safe_load(EXPECTED_FINDINGS.read_text())["models"]


@pytest.mark.parametrize("metric", ["revenue", "active_users"])
def test_demo_manifest_verdicts_match_expected_findings(
    metric: str, expected_models: dict[str, dict], tmp_path: Path
) -> None:
    run_result = run_metriccourt(
        metric_name=metric,
        config_path=CONFIG_PATH,
        manifest_path=DEMO_MANIFEST,
        out_dir=tmp_path / metric,
        no_llm=True,
    )

    verdicts = {v.asset.name: v for v in run_result.metric_verdict.asset_verdicts}
    expected_divergent = {
        name: spec
        for name, spec in expected_models.items()
        if spec["metric"] == metric and spec["role"] == "divergent"
    }

    # The canonical asset never appears among the candidate verdicts.
    canonical_name = run_result.metric_verdict.canonical_asset.name
    assert canonical_name not in verdicts
    assert set(verdicts) == set(expected_divergent)

    for name, spec in expected_divergent.items():
        verdict = verdicts[name]
        actual_codes = {str(f.reason_code) for f in verdict.findings}
        assert verdict.status == VerdictStatus.DIVERGENT, (name, verdict.unknown_reason)
        assert set(spec["reason_codes"]) <= actual_codes, (
            name,
            spec["reason_codes"],
            sorted(actual_codes),
        )


def test_demo_manifest_execution_samples_are_seed_verified(tmp_path: Path) -> None:
    run_result = run_metriccourt(
        metric_name="revenue",
        config_path=CONFIG_PATH,
        manifest_path=DEMO_MANIFEST,
        out_dir=tmp_path,
        no_llm=True,
    )
    samples = run_result.execution_samples
    assert samples, "expected seed-verified samples from demo/expected_numbers.yml"
    sample_ids = {sample.asset_id for sample in samples}
    assert "model.metriccourt_demo.fct_revenue" in sample_ids
    for sample in samples:
        assert "seed-verified" in (sample.delta_vs_canonical or "")
        assert sample.columns[-1] == "revenue"
        assert sample.rows


# ---------------------------------------------------------------------------
# (c) offline subcommands


@pytest.fixture(scope="module")
def saved_record(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out_dir = tmp_path_factory.mktemp("record")
    run_metriccourt(
        metric_name="revenue",
        config_path=CONFIG_PATH,
        manifest_path=DEMO_MANIFEST,
        out_dir=out_dir,
        no_llm=True,
    )
    return out_dir / "run_result.json"


def test_report_subcommand_writes_index_html(saved_record: Path, tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        ["report", "--record", str(saved_record), "--out", str(tmp_path)],
    )
    assert result.exit_code == 0, result.output
    index = tmp_path / "index.html"
    assert index.is_file()
    assert "revenue" in index.read_text(encoding="utf-8")


def test_writeback_dry_run_is_offline_and_lists_targets(saved_record: Path) -> None:
    result = runner.invoke(
        app, ["writeback", "--record", str(saved_record), "--dry-run"]
    )
    assert result.exit_code == 0, result.output
    assert "revenue" in result.output
    assert "rev_ops" in result.output


def test_scan_repo_finds_metric_sql_files(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "models").mkdir(parents=True)
    (repo / "models" / "revenue_v2.sql").write_text(
        "select sum(amount) as revenue from payments"
    )
    (repo / "models" / "unrelated.sql").write_text("select 1 as one")

    out_dir = tmp_path / "scan"
    result = runner.invoke(
        app,
        [
            "scan-repo",
            "--config",
            str(CONFIG_PATH),
            "--repo",
            str(repo),
            "--metric",
            "revenue",
            "--out",
            str(out_dir),
        ],
    )
    assert result.exit_code == 0, result.output

    import json

    record = json.loads((out_dir / "scan_result.json").read_text())
    paths = {entry["path"] for entry in record["candidate_sql_files"]}
    assert paths == {"models/revenue_v2.sql"}


# ---------------------------------------------------------------------------
# util helpers


def test_make_run_id_format() -> None:
    assert re.fullmatch(r"\d{8}-\d{6}-revenue", make_run_id("revenue"))
    assert slugify_metric("weird metric/name!") == "weird-metric-name"


def test_ensure_out_dir_creates_parents(tmp_path: Path) -> None:
    target = tmp_path / "a" / "b" / "c"
    assert ensure_out_dir(target) == target
    assert target.is_dir()
