# WP-14 agent-loop evidence (measured 2026-07-27, runs 4–5 re-run 2026-07-28)

Committed copies of the per-shot artifacts behind the results table in `docs/agent_loop.md`
(`runs/` is gitignored). Credentials are redacted at write time by
`metriccourt.analytics_agent._redact_uri`; no API keys appear in these files.

- `run{1..5}_{before,after}.json` — the five valid before/after cycles. Each holds the full
  agent transcript (`stdout`), the SSE stream including the `COMPLETE` answer, and the
  context-quality response. Runs 1–3 were measured 2026-07-27; runs 4–5 on 2026-07-28, after the
  provider balance was topped up (their first attempt is the blocked shot below).
- `blocked_402_shot.json` — a **blocked** shot from the first sitting, kept deliberately: it
  shows the OpenRouter HTTP 402 `ERROR` event, an empty answer, and the quality endpoint *still*
  returning a neutral score. This is the failure mode §4 of the memo warns about; the cycle it
  aborted was later re-run for real as `run4_*`.
- `summary.json` / `results.json` / `results_rerun_runs4_5.json` — machine-readable rollups from
  `scripts/wp14_summarize.py` (all 5 runs) and `scripts/wp14_agent_loop.py` (first sitting, and
  the runs 4–5 re-run respectively).

Regenerate the table with:

    PYTHONPATH=src .venv/bin/python scripts/wp14_summarize.py
