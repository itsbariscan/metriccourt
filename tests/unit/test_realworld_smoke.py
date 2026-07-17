"""WP-10: the real-world smoke runner never lets an exception escape."""

import gzip
import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = REPO_ROOT / "tests" / "fixtures" / "manifests"


def _load_runner():
    spec = importlib.util.spec_from_file_location(
        "realworld_smoke", REPO_ROOT / "scripts" / "realworld_smoke.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("realworld_smoke", module)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def runner():
    return _load_runner()


def test_gitlab_snippet_sweep_has_parse_ok_and_no_crash(runner):
    stats = runner.run_smoke(FIXTURES / "gitlab_snippet.json", "snowflake")

    assert stats["models_seen"] == 3
    assert stats["pct_parse_ok"] > 0
    assert stats["crash_classes"] == {}
    # Every model landed in exactly one taxonomy bucket.
    assert sum(stats["counts"].values()) == stats["models_seen"]


def test_unexpected_exception_becomes_crash_taxonomy_not_raise(runner, monkeypatch):
    def explode(sql, dialect, schema):
        raise RuntimeError("boom from normalize")

    monkeypatch.setattr(runner, "normalize", explode)

    stats = runner.run_smoke(FIXTURES / "gitlab_snippet.json", "snowflake")

    assert stats["crash_classes"].get("RuntimeError", 0) >= 1
    examples = stats["examples"]["crash:RuntimeError"]
    assert any("boom from normalize" in item["detail"] for item in examples)


def test_manifest_level_failure_is_reported_not_raised(runner, tmp_path):
    bad = tmp_path / "manifest.json"
    bad.write_text("{ not json", encoding="utf-8")

    stats = runner.run_smoke(bad, "snowflake")

    assert "manifest_error" in stats
    assert stats["models_seen"] == 0


def test_classify_bailout_buckets(runner):
    assert runner.classify_bailout("unparseable SQL: yikes") == "unparseable_sql"
    assert runner.classify_bailout("window function") == "window_function"
    assert runner.classify_bailout("recursive CTE") == "recursive_cte"
    assert runner.classify_bailout("set operation at top level: UNION") == "set_operation"
    assert runner.classify_bailout("qualify failed: x") == "qualify_failed"
    assert runner.classify_bailout("something new") == "other"


def test_materialize_manifest_gunzips(runner, tmp_path):
    manifest = {"metadata": {}, "nodes": {}}
    gz_path = tmp_path / "m.json.gz"
    with gzip.open(gz_path, "wt", encoding="utf-8") as handle:
        json.dump(manifest, handle)

    plain = runner.materialize_manifest(gz_path, tmp_path)

    assert plain.suffix == ".json"
    assert json.loads(plain.read_text(encoding="utf-8")) == manifest


def test_snapshot_gz_runs_end_to_end(runner, tmp_path):
    src = FIXTURES / "gitlab_snippet.json"
    gz_path = tmp_path / "gitlab_snippet.json.gz"
    with gzip.open(gz_path, "wb") as handle:
        handle.write(src.read_bytes())

    plain = runner.materialize_manifest(gz_path, tmp_path)
    stats = runner.run_smoke(plain, "snowflake")

    assert stats["models_seen"] == 3
    assert stats["crash_classes"] == {}
