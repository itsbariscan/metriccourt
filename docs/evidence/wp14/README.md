# WP-14 agent-loop evidence (measured 2026-07-27)

Committed copies of the per-shot artifacts behind the results table in `docs/agent_loop.md`
(`runs/` is gitignored). Credentials are redacted at write time by
`metriccourt.analytics_agent._redact_uri`; no API keys appear in these files.

- `run{1,2,3}_{before,after}.json` — the three valid before/after cycles. Each holds the full
  agent transcript (`stdout`), the SSE stream including the `COMPLETE` answer, and the
  context-quality response.
- `run4_after_blocked_402.json` — a **blocked** shot, kept deliberately: it shows the OpenRouter
  HTTP 402 `ERROR` event, an empty answer, and the quality endpoint *still* returning a neutral
  score. This is the failure mode §4 of the memo warns about.
- `summary.json` / `results.json` — machine-readable rollups from `scripts/wp14_summarize.py`
  and `scripts/wp14_agent_loop.py`.

Regenerate the table with:

    PYTHONPATH=src .venv/bin/python scripts/wp14_summarize.py
