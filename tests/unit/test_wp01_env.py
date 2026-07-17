"""WP-01 env-up: pure-python checks on compose file, recipes, scripts, .env.example.

These guard the invariants the live acceptance depends on — above all that the
postgres and dbt recipes share the exact same platform_instance (sibling glue).
"""

import os
import re
import stat
import subprocess
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
COMPOSE = REPO / "demo" / "docker-compose.yml"
PG_RECIPE = REPO / "demo" / "recipes" / "postgres.yml"
DBT_RECIPE = REPO / "demo" / "recipes" / "dbt.yml"
ENV_EXAMPLE = REPO / ".env.example"
SCRIPTS = [
    REPO / "scripts" / "setup_datahub.sh",
    REPO / "scripts" / "demo_up.sh",
    REPO / "scripts" / "assert_datahub.sh",
]


def load(path: Path):
    return yaml.safe_load(path.read_text())


# --- docker-compose ---

def test_compose_postgres16_healthcheck_volume():
    doc = load(COMPOSE)
    svc = doc["services"]["postgres"]
    assert svc["image"] == "postgres:16"
    assert "healthcheck" in svc and "pg_isready" in " ".join(svc["healthcheck"]["test"])
    assert any("metriccourt_pgdata" in v for v in svc["volumes"])
    assert "metriccourt_pgdata" in doc["volumes"]


def test_compose_env_vars_come_from_env_example():
    text = COMPOSE.read_text()
    for var in [
        "METRICCOURT_PG_USER",
        "METRICCOURT_PG_PASSWORD",
        "METRICCOURT_PG_DB",
        "METRICCOURT_PG_PORT",
    ]:
        assert var in text, f"{var} not wired into docker-compose.yml"


# --- recipes ---

def test_postgres_recipe_schemas_instance_env():
    cfg = load(PG_RECIPE)["source"]["config"]
    assert cfg["platform_instance"] == "metriccourt"
    assert cfg["env"] == "DEV"
    allow = " ".join(cfg["schema_pattern"]["allow"])
    for schema in ("raw", "staging", "analytics"):
        assert schema in allow


def test_dbt_recipe_paths_platform_env():
    cfg = load(DBT_RECIPE)["source"]["config"]
    assert cfg["manifest_path"].startswith("demo/dbt/target/")
    assert cfg["catalog_path"].startswith("demo/dbt/target/")
    assert cfg["target_platform"] == "postgres"
    assert cfg["env"] == "DEV"


def test_platform_instance_matches_exactly_across_recipes():
    """The sibling contract: dbt platform_instance AND target_platform_instance
    must equal the postgres recipe's platform_instance, exactly."""
    pg = load(PG_RECIPE)["source"]["config"]
    dbt = load(DBT_RECIPE)["source"]["config"]
    assert dbt["platform_instance"] == pg["platform_instance"] == "metriccourt"
    assert dbt["target_platform_instance"] == pg["platform_instance"]


# --- .env.example ---

def test_env_example_lists_all_vars_blanked():
    text = ENV_EXAMPLE.read_text()
    required = [
        "METRICCOURT_PG_HOST",
        "METRICCOURT_PG_PORT",
        "METRICCOURT_PG_USER",
        "METRICCOURT_PG_PASSWORD",
        "METRICCOURT_PG_DB",
        "DATAHUB_GMS_URL",
        "DATAHUB_TOKEN",
    ]
    for var in required:
        m = re.search(rf"^{var}=(.*)$", text, re.MULTILINE)
        assert m, f"{var} missing from .env.example"
        assert m.group(1).strip() == "", f"{var} must be blank in .env.example"


# --- scripts ---

def test_scripts_exist_executable_and_parse():
    for script in SCRIPTS:
        assert script.exists(), script
        assert script.stat().st_mode & stat.S_IXUSR, f"{script} not executable"
        subprocess.run(["bash", "-n", str(script)], check=True)


def test_assert_datahub_subcommands_present():
    text = (REPO / "scripts" / "assert_datahub.sh").read_text()
    for sub in ("health", "assert_urn_exists", "assert_sibling_pair"):
        assert sub in text
    # health endpoint hard-coded with a comment, per spec
    assert "/health" in text
    assert "api/graphql" in text


def test_assert_datahub_usage_exit_code():
    env = dict(os.environ)
    proc = subprocess.run(
        ["bash", str(REPO / "scripts" / "assert_datahub.sh")],
        capture_output=True, text=True, env=env,
    )
    assert proc.returncode == 2
    assert "usage" in proc.stderr.lower()
