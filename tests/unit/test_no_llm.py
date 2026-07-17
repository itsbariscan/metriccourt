"""WP-15 narration-layer tests: templates, exhaustiveness, mock LLM server."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn
from typing import Any

import pytest

from metriccourt.domain import (
    AssetVerdict,
    DiffFinding,
    LineageInfo,
    MetricAsset,
    MetricSpec,
    MetricVerdict,
    Pattern,
    ReasonCode,
    RunResult,
    SqlSemantics,
    VerdictStatus,
)
from metriccourt.llm.narrator import narrate_findings
from metriccourt.llm.templates import template_narration

EXPECTED_REASON_CODES = {
    ReasonCode.P1_FILTER_MISSING,
    ReasonCode.P1_FILTER_EXTRA,
    ReasonCode.P2_GRAIN_FANOUT,
    ReasonCode.P3_TIME_COLUMN,
    ReasonCode.P3_TIMEZONE,
    ReasonCode.P3_BOUNDARY,
    ReasonCode.P4_AGG_FUNC,
    ReasonCode.P4_AGG_ARG,
    ReasonCode.P4_DISTINCTNESS,
    ReasonCode.P5_SOURCE_DIVERGED,
}


class _ServerState:
    def __init__(self) -> None:
        self.status = 200
        self.payload: dict[str, Any] = {
            "choices": [{"message": {"content": "The Court reports the supplied finding."}}],
        }
        self.delay_seconds = 0.0
        self.requests: list[dict[str, Any]] = []
        self.lock = threading.Lock()


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0") or "0")
        body = self.rfile.read(length)

        state: _ServerState = self.server.state  # type: ignore[attr-defined]
        with state.lock:
            state.requests.append(
                {
                    "path": self.path,
                    "headers": dict(self.headers.items()),
                    "body": body.decode("utf-8"),
                }
            )
            status = state.status
            payload = state.payload
            delay_seconds = state.delay_seconds

        if delay_seconds:
            time.sleep(delay_seconds)

        response_body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response_body)))
        self.end_headers()

        try:
            self.wfile.write(response_body)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def log_message(self, _format: str, *args: Any) -> None:
        return


class _ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class _LocalHTTPServer:
    def __init__(self) -> None:
        self.state = _ServerState()
        self._server = _ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._server.state = self.state  # type: ignore[attr-defined]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    @property
    def url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}"

    @property
    def requests(self) -> list[dict[str, Any]]:
        with self.state.lock:
            return list(self.state.requests)

    def respond_json(
        self,
        payload: dict[str, Any],
        *,
        status: int = 200,
        delay_seconds: float = 0.0,
    ) -> None:
        with self.state.lock:
            self.state.payload = payload
            self.state.status = status
            self.state.delay_seconds = delay_seconds

    def shutdown(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=1)


@pytest.fixture
def httpserver() -> Iterator[_LocalHTTPServer]:
    server = _LocalHTTPServer()
    try:
        yield server
    finally:
        server.shutdown()


def test_template_narration_for_every_reason_code_is_non_empty_and_exhaustive() -> None:
    # Adding a ReasonCode member without a template must break this test.
    assert set(ReasonCode) == EXPECTED_REASON_CODES

    for reason_code in ReasonCode:
        finding = _finding(reason_code)
        narration = template_narration(finding)

        assert narration.strip()
        assert "revenue" in narration
        assert finding.canonical_fragment in narration
        assert finding.candidate_fragment in narration
        assert finding.details["delta"] in narration


def test_no_llm_uses_templates_and_sets_llm_used_false() -> None:
    finding = _finding(ReasonCode.P4_AGG_FUNC)
    run_result = _run_with_findings((finding,))

    narrated = narrate_findings(run_result, no_llm=True)

    narrated_finding = narrated.metric_verdict.asset_verdicts[0].findings[0]
    assert narrated_finding.narration == template_narration(finding)
    assert narrated.llm_used is False

    # Input is frozen and must be untouched; narrate_findings returns a NEW result.
    original_finding = run_result.metric_verdict.asset_verdicts[0].findings[0]
    assert original_finding.narration is None


def test_llm_happy_path_fills_narration_and_sets_llm_used_true(
    monkeypatch: pytest.MonkeyPatch,
    httpserver: _LocalHTTPServer,
) -> None:
    llm_text = "The Court notes the decided finding and confines itself to the record."
    httpserver.respond_json({"choices": [{"message": {"content": llm_text}}]})

    monkeypatch.setenv("OPENAI_BASE_URL", httpserver.url)
    monkeypatch.setenv("OPENAI_MODEL", "metriccourt-test-model")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")

    finding = _finding(ReasonCode.P1_FILTER_MISSING)
    run_result = _run_with_findings((finding,))

    narrated = narrate_findings(run_result, no_llm=False)

    narrated_finding = narrated.metric_verdict.asset_verdicts[0].findings[0]
    assert narrated_finding.narration == llm_text
    assert narrated.llm_used is True

    original_finding = run_result.metric_verdict.asset_verdicts[0].findings[0]
    assert original_finding.narration is None

    requests = httpserver.requests
    assert len(requests) == 1
    assert requests[0]["path"] == "/chat/completions"
    assert requests[0]["headers"]["Authorization"] == "Bearer test-key"

    body = json.loads(requests[0]["body"])
    assert body["model"] == "metriccourt-test-model"
    assert body["messages"][0]["role"] == "system"
    assert body["messages"][1]["role"] == "user"


def test_llm_timeout_falls_back_to_templates_without_raising(
    monkeypatch: pytest.MonkeyPatch,
    httpserver: _LocalHTTPServer,
) -> None:
    httpserver.respond_json(
        {"choices": [{"message": {"content": "This delayed response should not be used."}}]},
        delay_seconds=0.5,
    )

    monkeypatch.setenv("OPENAI_BASE_URL", httpserver.url)
    monkeypatch.setenv("OPENAI_MODEL", "metriccourt-test-model")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_TIMEOUT", "0.05")

    finding = _finding(ReasonCode.P3_BOUNDARY)
    run_result = _run_with_findings((finding,))

    narrated = narrate_findings(run_result, no_llm=False)

    narrated_finding = narrated.metric_verdict.asset_verdicts[0].findings[0]
    assert narrated_finding.narration == template_narration(finding)
    assert narrated.llm_used is False


def _finding(reason_code: ReasonCode) -> DiffFinding:
    return DiffFinding(
        finding_id=f"finding-{reason_code.value}",
        pattern=_pattern_for(reason_code),
        reason_code=reason_code,
        severity="high",
        confidence="proven",
        canonical_asset_id="canonical",
        candidate_asset_id="candidate",
        canonical_fragment=f"canonical fragment for {reason_code.value}",
        candidate_fragment=f"candidate fragment for {reason_code.value}",
        canonical_lines=None,
        candidate_lines=None,
        details={
            "concept": "revenue",
            "delta": f"delta for {reason_code.value}",
        },
        deterministic_summary=f"deterministic summary for {reason_code.value}",
    )


def _pattern_for(reason_code: ReasonCode) -> Pattern:
    if reason_code.value.startswith("P1_"):
        return Pattern.P1_FILTER
    if reason_code.value.startswith("P2_"):
        return Pattern.P2_JOIN_GRAIN
    if reason_code.value.startswith("P3_"):
        return Pattern.P3_TIME_WINDOW
    if reason_code.value.startswith("P4_"):
        return Pattern.P4_AGGREGATION
    if reason_code.value.startswith("P5_"):
        return Pattern.P5_SOURCE_TABLE
    raise AssertionError(f"Unexpected reason code: {reason_code}")


def _run_with_findings(findings: tuple[DiffFinding, ...]) -> RunResult:
    lineage = LineageInfo()

    canonical_asset = MetricAsset(
        asset_id="canonical",
        name="canonical_revenue",
        datahub_urn=None,
        dbt_unique_id=None,
        sql_path=None,
        compiled_sql="select 1 as revenue",
        dialect="postgres",
        lineage=lineage,
    )
    candidate_asset = MetricAsset(
        asset_id="candidate",
        name="candidate_revenue",
        datahub_urn=None,
        dbt_unique_id=None,
        sql_path=None,
        compiled_sql="select 1 as revenue",
        dialect="postgres",
        lineage=lineage,
    )

    canonical_semantics = SqlSemantics(
        asset=canonical_asset,
        parse_ok=True,
        parse_error=None,
        normalized_sql="select 1 as revenue",
        source_tables=(),
        table_aliases={},
        joins=(),
        filters=(),
        aggregates=(),
        time_dimensions=(),
        group_by_keys=(),
        select_aliases=("revenue",),
    )

    asset_verdict = AssetVerdict(
        asset=candidate_asset,
        status=VerdictStatus.DIVERGENT,
        findings=findings,
    )

    metric_verdict = MetricVerdict(
        metric=MetricSpec(name="revenue"),
        canonical_asset=canonical_asset,
        canonical_semantics=canonical_semantics,
        asset_verdicts=(asset_verdict,),
        canonical_definition_markdown="# revenue",
        canonical_sql="select 1 as revenue",
    )

    return RunResult(
        run_id="run-test",
        metric_verdict=metric_verdict,
        generated_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
    )
