# WP-14 — Analytics Agent loop-closer (before/after protocol)

**Result: the loop closes.** After MetricCourt writes its canonical metadata back to
DataHub, the OSS Analytics Agent (`datahub-analytics-agent` 0.3.4, Sonnet-5 via OpenRouter)
grounds the revenue question on the canonical `fct_revenue` view and cites the
`MetricCourt.revenue` glossary term — and its own context-quality score jumps from
**Fair (3)** to **Excellent (5)**. The jump is executed live below, five times.

This memo records the 5-run before/after protocol against the live stack, the exact config
used, the reset/restore mechanics, the failure modes found, and the demo-beat recommendation
(including the deterministic fallbacks).

## 1. What the loop proves

The signature MetricCourt beat is *"the catalog was ambiguous, MetricCourt made it
authoritative, and a downstream AI agent immediately got better."* The Analytics Agent exposes
its own **context-quality score** (`GET /api/conversations/{id}/quality`, 1–5 with a written
reason) — a crisp, on-screen number that moves when the grounding improves. That score, plus
whether the agent selects the canonical asset and cites the glossary term, is the measurable.

- **Metric:** `revenue`. Question (verbatim, `demo/questions.yml`): *"What was total revenue in
  January and February 2024?"*  Headline numbers (seed-verified): **Jan = 150, Feb = 215**.
- **Canonical asset:** `fct_revenue` (dbt `model.metriccourt_demo.fct_revenue`; postgres view
  `analytics.fct_revenue`). Five decoys (`rev_ops`, `rev_gross`, `rev_items`, `rev_growth`,
  `rev_pay`) return *different* numbers and are the nonconforming variants.
- **MetricCourt's write-back artifacts** (what the agent grounds on):
  1. a **glossary term entity** `urn:li:glossaryTerm:MetricCourt.revenue` whose *definition* is
     the full canonical spec (canonical SQL, grain=month, required filters status/test_account/
     soft_delete/refund, owner);
  2. **structured properties** on the canonical dataset (`metriccourt.canonical_sql`, `.grain`,
     `.owner`, `.required_filters`, `.source_assets`);
  3. **tags** — `metric_canonical` on `fct_revenue`, `metric_nonconforming` (+ per-pattern
     `mc_p*` tags) on each decoy.

## 2. The 5-run before/after protocol

Each run is a genuine, self-contained before/after cycle against the live catalog:

1. **reset → "before"** — remove MetricCourt's artifacts (blank the glossary-term definition,
   remove the structured properties, remove the term association and the `metric_canonical` /
   `metric_nonconforming` tags). Ask the revenue question in a **fresh conversation**; record the
   context-quality score and mentions.
2. **restore → write-back** — `metriccourt run --metric revenue --write-back` re-derives and
   re-applies the full artifact set (idempotent upsert; verified to fully recover the 751-char
   term definition, all 5 structured properties, and the term/tag associations).
3. **"after"** — ask the *same* question in another **fresh conversation**; record score and
   mentions.

Reset uses DataHub GraphQL (`updateDescription` to blank the definition,
`removeStructuredProperties`, `removeTerm`, `batchRemoveTags`); restore is the shipped
write-back path, so the "after" state is exactly what the demo produces. The agent runs
**read-only** throughout (mutation tools off) — MetricCourt is the sole writer, keeping the
"MetricCourt closed the gap" narrative unambiguous.

### Success table

<!-- RESULTS_TABLE -->

`select fct_revenue` = the agent's answer names the canonical `fct_revenue` asset. `cite term` =
the `MetricCourt.revenue` substring appears in the transcript. `Δ` = after-score minus
before-score. **Success (per acceptance): ≥4/5 after-runs select `fct_revenue` AND cite the
term.**

### How to read the numbers

- The **context-quality score** is the headline: it moves from **Fair (3)** to **Excellent
  (5)** because in the "before" state the agent has no documented definition to apply and must
  *infer* the canonical logic from raw view SQL and (absent) tags. The agent's own written reason
  attributes the drop to the missing definition, e.g. *"the glossary term for revenue had its
  definition removed, so the agent had to infer the canonical definition … rather than an
  explicit documented definition."*
- The agent still recovers the correct **150 / 215** in most "before" runs, because it can query
  the `fct_revenue` view directly by name and re-derive from `stg_orders`. **Getting the number
  is not the differentiator — grounding confidence and canonical citation are.** This is exactly
  why the context-quality score (not the arithmetic) is the on-screen metric for the beat.

## 3. Config used (verified against the live stack)

Agent runs out-of-repo in its own **Python 3.12** venv on **:8100** (the repo `.venv` is fine at
3.12 too, but the agent stays isolated — it only talks over the network). Full reproduce recipe
is in `docs/agent_smoke.md`; the load-bearing keys:

| Setting | Value | Note |
|---|---|---|
| `LLM_PROVIDER` | `openai-compatible` | OpenAI-compatible factory → `ChatOpenAI(base_url=…)` |
| `OPENAI_COMPATIBLE_BASE_URL` | `https://openrouter.ai/api/v1` | OpenRouter |
| `OPENAI_COMPATIBLE_API_KEY` | env `OPENROUTER_SCRP_API_KEY` | value never printed / logged |
| `OPENAI_COMPATIBLE_MODEL` / `LLM_MODEL` | `anthropic/claude-sonnet-5` | fixed model (all tiers) |
| `DATAHUB_GMS_URL` | `http://localhost:8080` | local OSS quickstart GMS (no-auth) |
| `DATAHUB_GMS_TOKEN` | `dummy-token` | **must be non-empty** or zero DataHub tools load (`context/datahub.py` gotcha) |
| engine `metriccourt` | `postgresql+psycopg2` @ `localhost:5433` | the demo warehouse (`metriccourt`/`metriccourt`) |
| mutation tools | **off** (read-only) | MetricCourt is the sole writer |

MetricCourt side of each run:

```
PYTHONPATH=src .venv/bin/python -m metriccourt.cli run \
  --metric revenue \
  --config configs/metriccourt.demo.yml \
  --manifest demo/dbt/target/manifest.json \
  --datahub-url http://localhost:8080 \
  --write-back --no-llm \
  --out runs/<dir>
```

For temperature: the agent does not expose a per-call temperature knob on the OpenAI-compatible
provider in 0.3.4; determinism for the beat comes instead from (a) the fixed model, (b) prompt
caching enabled (`enable_prompt_cache: true`), and (c) the `MOCK_LLM=1` canned-stream fallback
(§5). No wording/tag tuning beyond the shipped write-back was needed — the glossary-term
*definition* alone flips the score, so the tuning applied is simply "write a real definition,"
which the write-back already does.

## 4. Failure modes found

- **Empty `DATAHUB_GMS_TOKEN` → zero grounding tools.** The quickstart GMS is no-auth, so the
  natural token is empty; `build_datahub_tools` only loads the DataHub tools when *both* URL and
  token are truthy. Fix: `DATAHUB_GMS_TOKEN=dummy-token` (ignored server-side). Without it the
  agent silently answers from the warehouse only and never cites the catalog.
- **The glossary term is durable — removing associations is not a real "before".** Deleting the
  term/tag *links* (or the structured properties) does **not** degrade grounding: the term entity
  and its definition remain discoverable via search, and the agent still scores 5. A genuine
  "before" requires **blanking the term definition itself**. (Empirically: association-only reset
  held at quality 5; definition-blanking dropped it to 3.) This is a feature, not a bug —
  MetricCourt's value is a *durable, discoverable* canonical definition — but it dictates how the
  reset must work, and it means an accidental un-tagging in production would not silently regress
  downstream agents.
- **Numbers survive a bad catalog.** Because the canonical view is well-named, the agent recovers
  150/215 even in the "before" state, so a demo that leans on "the number changed" would fall
  flat. Lean on the **context-quality score and the canonical citation** instead.
- **Live-LLM latency / flakiness.** Each grounded answer is a ~60–120 s streamed tool-use loop
  against a hosted model. For a live stage that is a risk; §5 covers the deterministic fallbacks.

## 5. Demo-beat recommendation

**Run the beat live if the stack is healthy — it is the strongest version.** Staging:

1. **Before** — reset the catalog (or start from a pre-write-back catalog), ask the revenue
   question, show the answer hedging across the `rev_*` variants and the **quality = 3 (Fair)**
   chip with its "no documented definition" reason.
2. **MetricCourt** — narrate `metriccourt run --metric revenue --write-back` (optionally
   `writeback --dry-run` first to show the intended aspect batch), applying the glossary term +
   structured properties + tags.
3. **After** — ask the same question in a fresh conversation; the agent now cites
   `fct_revenue` + the `MetricCourt.revenue` glossary term and the chip jumps to **quality = 5
   (Excellent)**. Show the score side-by-side — that delta is the beat.

**Fallbacks (in order), so the beat never depends on a live model on stage:**

- **`MOCK_LLM=1`** — the agent ships a deterministic canned stream (`agent/mock_llm.py`); set it
  to make the before/after reproducible with no network/model dependency.
- **Pre-recorded transcripts** — the `runs/` artifacts and captured streams from this protocol
  are byte-stable enough to replay.
- **`metriccourt run --analytics-agent --no-llm`** — emits the deterministic
  `analytics_agent_skip.json` (`attempted=false`, `skipped_reason="--no-llm"`) and a skipped
  `AgentResult`, so the pipeline runs green and the report renders even with no agent/LLM at all.
- **DataHub-UI-only fallback** (from WP-03b) — if the agent is entirely unavailable, show the
  before/after in the DataHub UI (term/tags/structured-properties appearing on `fct_revenue`)
  plus `writeback --dry-run`.

**Recommendation:** live agent beat with `MOCK_LLM=1` staged as the one-keystroke safety net, and
the `--no-llm` skip path guaranteeing the end-to-end demo (`scripts/e2e_demo.sh`) is always green.
