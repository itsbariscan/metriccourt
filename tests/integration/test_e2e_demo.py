"""WP-18 end-to-end integration: the whole demo pipeline against the live stack.

Run with: ``pytest -m integration tests/integration/test_e2e_demo.py``
(or ``make e2e`` for the shell-script variant, ``scripts/e2e_demo.sh``).

Exercises, in order, against the live demo services (Postgres :5433 and the
DataHub quickstart GMS :8080):

1. ``dbt seed/build/docs generate`` for the demo project (real warehouse build);
2. DataHub ingestion via the checked-in recipes (``demo/recipes/dbt.yml`` then
   ``demo/recipes/postgres.yml`` — postgres AFTER dbt so the sibling
   association hook fires, per the WP-05 note in docs/deferred.md);
3. the engine: ``metriccourt run --metric revenue --no-llm`` on the REAL
   ``demo/dbt/target/manifest.json`` (not a frozen fixture);
4. ``metriccourt writeback --dry-run`` on the produced run_result.json;
5. ``metriccourt report`` re-rendering from the same record.

Every step is a subprocess with the failing step named in the assertion
message, so a red run says exactly where the pipeline broke.

The module skips (never fails) when the live services are unreachable, so the
unit-only CI path is unaffected.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest
import requests

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
# NOTE: no .resolve() — the venv python is a symlink to the base interpreter,
# and resolving it would point at the base install's bin, not .venv/bin.
VENV_BIN = Path(sys.executable).parent

GMS = os.environ.get("DATAHUB_GMS_URL", "http://localhost:8080")
PG_HOST = os.environ.get("METRICCOURT_PG_HOST", "localhost")
PG_PORT = int(os.environ.get("METRICCOURT_PG_PORT", "5433"))

DEMO_MANIFEST = ROOT / "demo" / "dbt" / "target" / "manifest.json"
DEMO_CONFIG = ROOT / "configs" / "metriccourt.demo.yml"

# fct_revenue as ingested by demo/recipes/postgres.yml (platform_instance
# metriccourt, database metriccourt, schema analytics, env DEV).
FCT_REVENUE_PG_URN = (
    "urn:li:dataset:(urn:li:dataPlatform:postgres,"
    "metriccourt.metriccourt.analytics.fct_revenue,DEV)"
)


def _postgres_up() -> bool:
    try:
        with socket.create_connection((PG_HOST, PG_PORT), timeout=5):
            return True
    except OSError:
        return False


def _gms_healthy() -> bool:
    try:
        return requests.get(f"{GMS}/health", timeout=5).status_code == 200
    except requests.RequestException:
        return False


if not _postgres_up():  # pragma: no cover - environment guard
    pytest.skip(
        f"demo Postgres not reachable at {PG_HOST}:{PG_PORT} "
        "(docker compose -f demo/docker-compose.yml up -d)",
        allow_module_level=True,
    )

if not _gms_healthy():  # pragma: no cover - environment guard
    pytest.skip(
        f"DataHub GMS not reachable at {GMS} (scripts/setup_datahub.sh)",
        allow_module_level=True,
    )


def _tool(name: str) -> str:
    """Prefer the venv's executable, fall back to PATH; skip when absent."""
    candidate = VENV_BIN / name
    if candidate.exists():
        return str(candidate)
    if shutil.which(name):
        return name
    pytest.skip(f"required tool not installed: {name}")


def _run_step(step: str, cmd: list[str], timeout: int = 600) -> str:
    """Run one pipeline step; on failure name the step loudly."""
    proc = subprocess.run(
        cmd,
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    assert proc.returncode == 0, (
        f"E2E step failed: {step}\n"
        f"command: {' '.join(cmd)}\n"
        f"--- stdout ---\n{proc.stdout[-4000:]}\n"
        f"--- stderr ---\n{proc.stderr[-4000:]}"
    )
    return proc.stdout


def _cli(args: list[str]) -> list[str]:
    return [sys.executable, "-m", "metriccourt.cli", *args]


# ---------------------------------------------------------------------------
# session fixtures = the ordered pipeline steps


@pytest.fixture(scope="session")
def dbt_built() -> None:
    """Step 1: dbt seed + build + docs generate against live Postgres."""
    dbt = _tool("dbt")
    dbt_args = ["--project-dir", "demo/dbt", "--profiles-dir", "demo/dbt"]
    _run_step("dbt seed", [dbt, "seed", *dbt_args])
    _run_step("dbt build", [dbt, "build", *dbt_args])
    # catalog.json is required by demo/recipes/dbt.yml
    _run_step("dbt docs generate", [dbt, "docs", "generate", *dbt_args])


@pytest.fixture(scope="session")
def datahub_ingested(dbt_built: None) -> None:
    """Step 2: ingest dbt then postgres (postgres last => sibling hook fires)."""
    datahub = _tool("datahub")
    _run_step(
        "datahub ingest dbt recipe",
        [datahub, "ingest", "-c", "demo/recipes/dbt.yml"],
    )
    _run_step(
        "datahub ingest postgres recipe",
        [datahub, "ingest", "-c", "demo/recipes/postgres.yml"],
    )


@pytest.fixture(scope="session")
def engine_out(dbt_built: None, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Step 3: metriccourt run --metric revenue on the REAL demo manifest."""
    out_dir = tmp_path_factory.mktemp("e2e_run")
    _run_step(
        "metriccourt run (engine)",
        _cli(
            [
                "run",
                "--metric",
                "revenue",
                "--config",
                str(DEMO_CONFIG),
                "--manifest",
                str(DEMO_MANIFEST),
                "--no-llm",
                "--out",
                str(out_dir),
            ]
        ),
    )
    return out_dir


# ---------------------------------------------------------------------------
# assertions per step


def test_step1_dbt_build_produces_manifest(dbt_built: None) -> None:
    assert DEMO_MANIFEST.exists(), "E2E step failed: dbt build (no manifest.json)"
    manifest = json.loads(DEMO_MANIFEST.read_text(encoding="utf-8"))
    assert "model.metriccourt_demo.fct_revenue" in manifest.get("nodes", {}), (
        "E2E step failed: dbt build — fct_revenue missing from the manifest"
    )


def test_step2_ingest_lands_fct_revenue_in_datahub(datahub_ingested: None) -> None:
    body = {
        "query": "query q($urn: String!) { dataset(urn: $urn) { urn } }",
        "variables": {"urn": FCT_REVENUE_PG_URN},
    }
    resp = requests.post(f"{GMS}/api/graphql", json=body, timeout=30)
    resp.raise_for_status()
    payload = resp.json()
    assert (payload.get("data") or {}).get("dataset"), (
        "E2E step failed: DataHub ingest — "
        f"{FCT_REVENUE_PG_URN} not found in GMS: {payload}"
    )


def test_step3_engine_run_result_is_valid_and_divergent(engine_out: Path) -> None:
    from metriccourt.domain import RunResult, VerdictStatus

    record_path = engine_out / "run_result.json"
    assert record_path.exists(), "E2E step failed: engine run (no run_result.json)"

    run_result = RunResult.model_validate_json(
        record_path.read_text(encoding="utf-8")
    )
    verdict = run_result.metric_verdict
    assert verdict.metric.name == "revenue"
    assert verdict.canonical_asset.name == "fct_revenue"

    by_name = {av.asset.name: av for av in verdict.asset_verdicts}
    # The five planted rev_* divergences (demo/expected_findings.yml) must all
    # be present and DIVERGENT on the real manifest, not just the frozen one.
    for name in ("rev_ops", "rev_items", "rev_growth", "rev_gross", "rev_pay"):
        assert name in by_name, f"E2E engine: candidate {name} missing from verdicts"
        assert by_name[name].status == VerdictStatus.DIVERGENT, (
            f"E2E engine: {name} expected DIVERGENT, got {by_name[name].status}"
        )
        assert by_name[name].findings, f"E2E engine: {name} has no findings"

    # index.html is written alongside when the report layer is installed.
    assert (engine_out / "index.html").exists(), (
        "E2E step failed: engine run did not render index.html"
    )


def test_step4_writeback_dry_run(engine_out: Path) -> None:
    stdout = _run_step(
        "metriccourt writeback --dry-run",
        _cli(
            [
                "writeback",
                "--record",
                str(engine_out / "run_result.json"),
                "--dry-run",
            ]
        ),
    )
    assert "urn:li:" in stdout, (
        "E2E writeback --dry-run printed no DataHub URNs:\n" + stdout[-2000:]
    )
    # dry run must not mutate the record
    run_result = json.loads((engine_out / "run_result.json").read_text("utf-8"))
    assert run_result["datahub_writeback"] is None


def test_step5_report_rerenders_from_record(engine_out: Path, tmp_path: Path) -> None:
    _run_step(
        "metriccourt report",
        _cli(
            [
                "report",
                "--record",
                str(engine_out / "run_result.json"),
                "--out",
                str(tmp_path),
            ]
        ),
    )
    html = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "revenue" in html, "E2E report: rendered index.html does not mention revenue"
