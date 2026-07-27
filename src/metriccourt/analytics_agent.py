"""Optional DataHub Analytics Agent step (WP-14).

Subprocess wrapper around the ``analytics-agent`` CLI (``datahub-analytics-agent``
0.3.x: ``quickstart``/``start``/``stop``/``status``/``logs``/``config``; serves on
:8100).  The agent runs in its OWN >=3.11 venv (the repo venv must not grow the
dependency — see docs/agent_smoke.md), so everything here goes through
``subprocess``:

- admin commands via :func:`run_agent_cli`;
- the question itself via ``curl`` against the agent's REST/SSE API
  (create conversation -> post message -> read context-quality score), so the
  full raw transcript lands verbatim in ``AgentResult.stdout`` / ``stderr``.

Skip semantics (the orchestrator treats this layer as optional):

- ``no_llm=True``  -> ``AgentResult(attempted=False, skipped_reason="--no-llm")``
  plus a byte-deterministic skip artifact in ``out_dir``;
- missing binary / env / server -> skipped ``AgentResult`` with a reason,
  UNLESS ``METRICCOURT_ANALYTICS_AGENT_REQUIRED`` is truthy, in which case an
  :class:`AnalyticsAgentError` is raised.

Mention check: case-insensitive substring search of each ``expected_mentions``
entry (from ``demo/questions.yml``) over the captured stdout; hits land in
``AgentResult.expected_mentions_hit``.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path

import yaml

from metriccourt.domain import AgentResult

LOGGER = logging.getLogger(__name__)

# Environment knobs (documented in docs/agent_loop.md).
AGENT_BIN_ENV = "METRICCOURT_ANALYTICS_AGENT_BIN"
AGENT_URL_ENV = "METRICCOURT_ANALYTICS_AGENT_URL"
AGENT_ENGINE_ENV = "METRICCOURT_ANALYTICS_AGENT_ENGINE"
AGENT_REQUIRED_ENV = "METRICCOURT_ANALYTICS_AGENT_REQUIRED"
CONFIG_DIR_ENV = "ANALYTICS_AGENT_CONFIG_DIR"

DEFAULT_AGENT_URL = "http://localhost:8100"
DEFAULT_ENGINE_NAME = "metriccourt"
DEFAULT_QUESTIONS_PATH = Path("demo") / "questions.yml"

SKIP_ARTIFACT_NAME = "analytics_agent_skip.json"
RESULT_ARTIFACT_NAME = "analytics_agent_result.json"

_ASK_TIMEOUT_SECONDS = 420
_ADMIN_TIMEOUT_SECONDS = 120

# Seams for unit tests (monkeypatched; keep module-level).
_run = subprocess.run
_which = shutil.which


class AnalyticsAgentError(RuntimeError):
    """Raised only when the agent step is required and cannot run."""


# ---------------------------------------------------------------------------
# questions.yml


def load_questions(path: Path = DEFAULT_QUESTIONS_PATH) -> dict[str, dict[str, object]]:
    """Load ``demo/questions.yml`` into ``{metric: {question, expected_mentions}}``.

    Supports both a top-level ``{metric: {...}}`` mapping and the same nested
    under a ``questions:`` key.  Malformed entries are dropped.
    """
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        return {}
    entries = data.get("questions") if isinstance(data.get("questions"), dict) else data
    out: dict[str, dict[str, object]] = {}
    for metric, entry in entries.items():
        if isinstance(entry, dict) and entry.get("question"):
            out[str(metric)] = {
                "question": str(entry["question"]),
                "expected_mentions": [
                    str(m) for m in (entry.get("expected_mentions") or [])
                ],
            }
    return out


def expected_mentions_for_question(
    question: str, questions_path: Path = DEFAULT_QUESTIONS_PATH
) -> tuple[str, ...]:
    """Look up ``expected_mentions`` for an exact (case-insensitive) question."""
    try:
        entries = load_questions(questions_path)
    except (OSError, yaml.YAMLError) as exc:
        LOGGER.warning("could not read %s: %s", questions_path, exc)
        return ()
    wanted = question.strip().lower()
    for entry in entries.values():
        if str(entry["question"]).strip().lower() == wanted:
            return tuple(entry["expected_mentions"])  # type: ignore[arg-type]
    return ()


def check_mentions(stdout: str, expected_mentions: Sequence[str]) -> tuple[str, ...]:
    """Case-insensitive substring check of each mention over stdout."""
    haystack = stdout.lower()
    return tuple(m for m in expected_mentions if m.lower() in haystack)


# ---------------------------------------------------------------------------
# CLI wrapper


def run_agent_cli(
    args: Sequence[str],
    agent_bin: str | None = None,
    config_dir: str | None = None,
    timeout: int = _ADMIN_TIMEOUT_SECONDS,
) -> subprocess.CompletedProcess:
    """Run an ``analytics-agent`` admin command (start/stop/status/logs/...).

    Never raises on non-zero exit; stdout/stderr are captured fully.
    """
    binary = agent_bin or os.environ.get(AGENT_BIN_ENV) or _which("analytics-agent")
    if not binary:
        raise AnalyticsAgentError(
            f"analytics-agent CLI not found (set {AGENT_BIN_ENV} or PATH)"
        )
    env = dict(os.environ)
    directory = config_dir or env.get(CONFIG_DIR_ENV)
    if directory:
        env[CONFIG_DIR_ENV] = str(directory)
    return _run(
        [str(binary), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
        check=False,
    )


def _server_running(agent_bin: str | None, config_dir: str | None) -> tuple[bool, str]:
    proc = run_agent_cli(["status"], agent_bin=agent_bin, config_dir=config_dir)
    transcript = f"{proc.stdout}{proc.stderr}"
    running = proc.returncode == 0 and "not running" not in transcript.lower()
    return running, transcript


# ---------------------------------------------------------------------------
# artifacts


def _write_skip_artifact(out_dir: Path, question: str, reason: str) -> Path:
    """Deterministic skip artifact: stable keys, no timestamps, sorted, LF."""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / SKIP_ARTIFACT_NAME
    payload = {
        "artifact": "analytics-agent-skip",
        "attempted": False,
        "question": question,
        "skipped_reason": reason,
    }
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", "utf-8")
    return path


def _write_result_artifact(out_dir: Path, result: AgentResult, extra: dict) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / RESULT_ARTIFACT_NAME
    payload = {**json.loads(result.model_dump_json()), **extra}
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", "utf-8")
    return path


# ---------------------------------------------------------------------------
# main entry point


def run_analytics_agent_question(
    question: str,
    datahub_url: str,
    postgres_uri: str,
    out_dir: Path,
    no_llm: bool,
    expected_mentions: Sequence[str] | None = None,
) -> AgentResult:
    """Ask the running Analytics Agent one question; return the full transcript.

    ``datahub_url`` / ``postgres_uri`` identify the catalog and warehouse the
    agent is expected to be configured against (recorded in the artifact; the
    agent's own config.yaml is the source of truth — see docs/agent_smoke.md).
    """
    out_dir = Path(out_dir)
    mentions = (
        tuple(expected_mentions)
        if expected_mentions is not None
        else expected_mentions_for_question(question)
    )
    required = _is_truthy(os.environ.get(AGENT_REQUIRED_ENV))

    if no_llm:
        result = AgentResult(
            attempted=False,
            skipped_reason="--no-llm",
            question=question,
            command=(),
            stdout="",
            stderr="",
            expected_mentions_hit=(),
        )
        _write_skip_artifact(out_dir, question, "--no-llm")
        return result

    def skip(reason: str, stdout: str = "", stderr: str = "") -> AgentResult:
        if required:
            raise AnalyticsAgentError(reason)
        LOGGER.info("analytics-agent step skipped: %s", reason)
        _write_skip_artifact(out_dir, question, reason)
        return AgentResult(
            attempted=False,
            skipped_reason=reason,
            question=question,
            command=(),
            stdout=stdout,
            stderr=stderr,
            expected_mentions_hit=(),
        )

    agent_bin = os.environ.get(AGENT_BIN_ENV) or _which("analytics-agent")
    if not agent_bin:
        return skip(f"analytics-agent CLI not found (set {AGENT_BIN_ENV} or PATH)")

    config_dir = os.environ.get(CONFIG_DIR_ENV)
    if not config_dir:
        return skip(f"{CONFIG_DIR_ENV} not set (agent config dir; see docs/agent_smoke.md)")

    try:
        running, status_out = _server_running(agent_bin, config_dir)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return skip(f"analytics-agent status failed: {exc}")
    if not running:
        return skip(
            "analytics-agent server is not running (run `analytics-agent start`)",
            stdout=status_out,
        )

    agent_url = os.environ.get(AGENT_URL_ENV, DEFAULT_AGENT_URL).rstrip("/")
    engine = os.environ.get(AGENT_ENGINE_ENV, DEFAULT_ENGINE_NAME)

    stdout_parts: list[str] = [f"== analytics-agent status ==\n{status_out}"]
    stderr_parts: list[str] = []

    def curl(label: str, argv: list[str], timeout: int) -> subprocess.CompletedProcess:
        proc = _run(argv, capture_output=True, text=True, timeout=timeout, check=False)
        stdout_parts.append(f"== {label} ==\n{proc.stdout}")
        if proc.stderr:
            stderr_parts.append(f"== {label} ==\n{proc.stderr}")
        return proc

    # 1. fresh conversation (a new one per ask keeps before/after shots clean)
    create_argv = [
        "curl", "-sS", "-m", "60",
        "-X", "POST", f"{agent_url}/api/conversations",
        "-H", "content-type: application/json",
        "-d", json.dumps({"title": f"metriccourt: {question[:60]}", "engine_name": engine}),
    ]
    try:
        create = curl("create-conversation", create_argv, timeout=90)
        conversation_id = str(json.loads(create.stdout)["id"])
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError) as exc:
        return skip(
            f"could not create agent conversation at {agent_url}: {exc}",
            stdout="\n".join(stdout_parts),
            stderr="\n".join(stderr_parts),
        )

    # 2. the question itself (SSE stream; curl exits when the server closes it)
    ask_argv = [
        "curl", "-sSN", "-m", str(_ASK_TIMEOUT_SECONDS),
        "-X", "POST", f"{agent_url}/api/conversations/{conversation_id}/messages",
        "-H", "content-type: application/json",
        "-d", json.dumps({"text": question}),
    ]
    try:
        curl("ask", ask_argv, timeout=_ASK_TIMEOUT_SECONDS + 30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        stderr_parts.append(f"== ask (failed) ==\n{exc}")

    # 3. context-quality score (the before/after demo number)
    quality_score: int | None = None
    quality_argv = [
        "curl", "-sS", "-m", "120",
        f"{agent_url}/api/conversations/{conversation_id}/quality",
    ]
    try:
        quality = curl("context-quality", quality_argv, timeout=150)
        quality_score = json.loads(quality.stdout).get("score")
    except (OSError, subprocess.TimeoutExpired, ValueError, AttributeError) as exc:
        stderr_parts.append(f"== context-quality (failed) ==\n{exc}")

    stdout = "\n".join(stdout_parts)
    stderr = "\n".join(stderr_parts)
    result = AgentResult(
        attempted=True,
        skipped_reason=None,
        question=question,
        command=tuple(ask_argv),
        stdout=stdout,
        stderr=stderr,
        expected_mentions_hit=check_mentions(stdout, mentions),
    )
    _write_result_artifact(
        out_dir,
        result,
        extra={
            "agent_url": agent_url,
            "conversation_id": conversation_id,
            "context_quality_score": quality_score,
            "datahub_url": datahub_url,
            "engine_name": engine,
            "expected_mentions": list(mentions),
            "postgres_uri": _redact_uri(postgres_uri),
        },
    )
    return result


# ---------------------------------------------------------------------------
# helpers


def _is_truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def _redact_uri(uri: str) -> str:
    """Strip a ``user:password@`` credential pair from a URI for artifacts."""
    if "@" in uri and "://" in uri:
        scheme, rest = uri.split("://", 1)
        if "@" in rest:
            creds, host = rest.rsplit("@", 1)
            user = creds.split(":", 1)[0]
            return f"{scheme}://{user}@{host}"
    return uri
