"""WP-14 unit tests: analytics-agent subprocess wrapper (no live agent needed)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from metriccourt import analytics_agent as aa
from metriccourt.analytics_agent import (
    AnalyticsAgentError,
    RESULT_ARTIFACT_NAME,
    SKIP_ARTIFACT_NAME,
    check_mentions,
    expected_mentions_for_question,
    load_questions,
    run_analytics_agent_question,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
QUESTIONS_YML = REPO_ROOT / "demo" / "questions.yml"

REVENUE_QUESTION = "What was total revenue in January and February 2024?"
REVENUE_MENTIONS = ("fct_revenue", "150", "215", "MetricCourt.revenue")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        aa.AGENT_BIN_ENV,
        aa.AGENT_URL_ENV,
        aa.AGENT_ENGINE_ENV,
        aa.AGENT_REQUIRED_ENV,
        aa.CONFIG_DIR_ENV,
    ):
        monkeypatch.delenv(var, raising=False)


def _ask(tmp_path: Path, *, no_llm: bool = False, **kwargs):
    return run_analytics_agent_question(
        question=REVENUE_QUESTION,
        datahub_url="http://localhost:8080",
        postgres_uri="postgresql://metriccourt:secret@localhost:5433/metriccourt",
        out_dir=tmp_path,
        no_llm=no_llm,
        **kwargs,
    )


# ---------------------------------------------------------------------------
# --no-llm skip path


def test_no_llm_returns_skipped_result(tmp_path: Path) -> None:
    result = _ask(tmp_path, no_llm=True)
    assert result.attempted is False
    assert result.skipped_reason == "--no-llm"
    assert result.question == REVENUE_QUESTION
    assert result.command == ()
    assert result.expected_mentions_hit == ()


def test_no_llm_skip_artifact_is_deterministic(tmp_path: Path) -> None:
    first_dir = tmp_path / "a"
    second_dir = tmp_path / "b"
    _ask(first_dir, no_llm=True)
    _ask(second_dir, no_llm=True)
    first = (first_dir / SKIP_ARTIFACT_NAME).read_bytes()
    second = (second_dir / SKIP_ARTIFACT_NAME).read_bytes()
    assert first == second
    payload = json.loads(first)
    assert payload["attempted"] is False
    assert payload["skipped_reason"] == "--no-llm"


# ---------------------------------------------------------------------------
# missing env -> skip unless required


def test_missing_binary_skips(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(aa, "_which", lambda name: None)
    result = _ask(tmp_path)
    assert result.attempted is False
    assert "analytics-agent CLI not found" in (result.skipped_reason or "")
    assert (tmp_path / SKIP_ARTIFACT_NAME).exists()


def test_missing_binary_raises_when_required(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(aa, "_which", lambda name: None)
    monkeypatch.setenv(aa.AGENT_REQUIRED_ENV, "1")
    with pytest.raises(AnalyticsAgentError):
        _ask(tmp_path)


def test_missing_config_dir_skips(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(aa.AGENT_BIN_ENV, "/fake/analytics-agent")
    result = _ask(tmp_path)
    assert result.attempted is False
    assert aa.CONFIG_DIR_ENV in (result.skipped_reason or "")


def test_server_not_running_skips(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(aa.AGENT_BIN_ENV, "/fake/analytics-agent")
    monkeypatch.setenv(aa.CONFIG_DIR_ENV, str(tmp_path / "cfg"))

    def fake_run(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 0, stdout="✗ Not running\n", stderr="")

    monkeypatch.setattr(aa, "_run", fake_run)
    result = _ask(tmp_path)
    assert result.attempted is False
    assert "not running" in (result.skipped_reason or "")


# ---------------------------------------------------------------------------
# full ask path (faked subprocess) + mention check


def _fake_agent_run(answer_text: str):
    """Return a fake `_run` covering status/create/ask/quality."""

    def fake_run(argv, **kwargs):
        joined = " ".join(str(a) for a in argv)
        if "status" in argv:
            return subprocess.CompletedProcess(argv, 0, "✓ Running on :8100\n", "")
        if "/api/conversations" in joined and "/messages" not in joined and "/quality" not in joined:
            return subprocess.CompletedProcess(argv, 0, json.dumps({"id": "conv-1"}), "")
        if "/messages" in joined:
            return subprocess.CompletedProcess(argv, 0, answer_text, "")
        if "/quality" in joined:
            return subprocess.CompletedProcess(
                argv, 0, json.dumps({"score": 5, "label": "Excellent"}), ""
            )
        raise AssertionError(f"unexpected argv: {argv}")

    return fake_run


def test_ask_hits_mentions_case_insensitively(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(aa.AGENT_BIN_ENV, "/fake/analytics-agent")
    monkeypatch.setenv(aa.CONFIG_DIR_ENV, str(tmp_path / "cfg"))
    answer = (
        "data: Total revenue was $150 in January and $215 in February, "
        "per FCT_REVENUE (glossary term metriccourt.REVENUE)."
    )
    monkeypatch.setattr(aa, "_run", _fake_agent_run(answer))

    result = _ask(tmp_path, expected_mentions=REVENUE_MENTIONS)

    assert result.attempted is True
    assert result.skipped_reason is None
    assert set(result.expected_mentions_hit) == set(REVENUE_MENTIONS)
    assert result.command  # the ask curl argv is recorded
    assert "/api/conversations/conv-1/messages" in " ".join(result.command)
    # transcript captured fully
    assert "FCT_REVENUE" in result.stdout
    assert '"score": 5' in result.stdout


def test_ask_records_partial_mention_misses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(aa.AGENT_BIN_ENV, "/fake/analytics-agent")
    monkeypatch.setenv(aa.CONFIG_DIR_ENV, str(tmp_path / "cfg"))
    monkeypatch.setattr(
        aa, "_run", _fake_agent_run("data: revenue was 150 via rev_ops.")
    )

    result = _ask(tmp_path, expected_mentions=REVENUE_MENTIONS)

    assert result.attempted is True
    assert result.expected_mentions_hit == ("150",)


def test_ask_writes_result_artifact_with_redacted_uri(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(aa.AGENT_BIN_ENV, "/fake/analytics-agent")
    monkeypatch.setenv(aa.CONFIG_DIR_ENV, str(tmp_path / "cfg"))
    monkeypatch.setattr(aa, "_run", _fake_agent_run("data: hello"))

    _ask(tmp_path, expected_mentions=REVENUE_MENTIONS)

    payload = json.loads((tmp_path / RESULT_ARTIFACT_NAME).read_text())
    assert payload["conversation_id"] == "conv-1"
    assert payload["context_quality_score"] == 5
    assert "secret" not in payload["postgres_uri"]
    assert payload["expected_mentions"] == list(REVENUE_MENTIONS)


# ---------------------------------------------------------------------------
# demo/questions.yml contract


def test_questions_yml_revenue_entry() -> None:
    entries = load_questions(QUESTIONS_YML)
    revenue = entries["revenue"]
    assert revenue["question"] == REVENUE_QUESTION
    for mention in REVENUE_MENTIONS:
        assert mention in revenue["expected_mentions"]


def test_questions_yml_has_one_question_per_metric() -> None:
    entries = load_questions(QUESTIONS_YML)
    assert set(entries) == {"revenue", "active_users"}
    for entry in entries.values():
        assert entry["question"]
        assert entry["expected_mentions"]


def test_expected_mentions_lookup_by_question() -> None:
    mentions = expected_mentions_for_question(
        REVENUE_QUESTION.upper(), questions_path=QUESTIONS_YML
    )
    assert set(REVENUE_MENTIONS) <= set(mentions)


def test_check_mentions_is_case_insensitive_substring() -> None:
    assert check_mentions("saw Fct_Revenue = 150", ("fct_revenue", "150", "215")) == (
        "fct_revenue",
        "150",
    )
