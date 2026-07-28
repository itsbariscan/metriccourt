# WP-14 — Analytics Agent loop-closer (before/after protocol)

**Result: the loop closes — measured over all 5 planned cycles, acceptance met.** After
MetricCourt writes its canonical metadata back to DataHub, the OSS Analytics Agent
(`datahub-analytics-agent` 0.3.4, Sonnet-5 via OpenRouter) grounds the revenue question on the
canonical `fct_revenue` view and cites the `revenue` glossary term in its answer — **5/5 valid
after-runs did both**, against a ≥4/5 bar. Every after-run that the quality endpoint scored
landed on **5 (Excellent)** (4 of 5; run 3's endpoint returned *Assessment unavailable*).

Runs 4 and 5 were re-run on **2026-07-28** after topping the provider balance up; on the first
sitting (2026-07-27) they had died at **OpenRouter HTTP 402** with credits exhausted mid-protocol
and were reported as *blocked*, not scored. That episode produced the most dangerous failure mode
in this memo — a dead conversation still returns a plausible-looking neutral score — so it is kept
in §4 with its artifact, even though the protocol is now complete.

This memo records the protocol against the live stack, the exact config used, the reset/restore
mechanics, the failure modes found, and the demo-beat recommendation (including the
deterministic fallbacks). Everything below is regenerated from the committed run artifacts by
`scripts/wp14_summarize.py`; the driver is `scripts/wp14_agent_loop.py`.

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
   remove the structured properties, remove the term association, strip the `metric_canonical` /
   `metric_nonconforming` / `mc_p*` tags, **and remove the sentinel-delimited doc blocks** — those
   name the canonical asset in prose, so leaving them in would not be a real "before"). Ask the
   revenue question in a **fresh conversation**; record the context-quality score and mentions.
2. **restore → write-back** — `metriccourt run --metric revenue --write-back` re-derives and
   re-applies the full artifact set (idempotent upsert; verified to fully recover the 751-char
   term definition, all 5 structured properties, and the term/tag associations).
3. **"after"** — ask the *same* question in another **fresh conversation**; record score and
   mentions.

Reset emits the inverse aspects through the same SDK path the write-back uses (a blanked
`GlossaryTermInfo`, an empty `StructuredProperties`, empty `GlossaryTerms` / `GlobalTags`, and an
`EditableDatasetProperties` with the sentinel block stripped) — no GraphQL needed, and the same
library that writes is the one that unwrites; restore is the shipped
write-back path, so the "after" state is exactly what the demo produces. The agent runs
**read-only** throughout (mutation tools off) — MetricCourt is the sole writer, keeping the
"MetricCourt closed the gap" narrative unambiguous.

### Success table

| run | before score | before selects `fct_revenue` | before cites term | after score | after selects `fct_revenue` | after cites term | Δ |
|---|---|---|---|---|---|---|---|
| 1 | **2** (Poor) | yes | no | **5** (Excellent) | yes | yes | **+3** |
| 2 | **4** (Good) | yes | yes | **5** (Excellent) | yes | yes | **+1** |
| 3 | **3** (Fair) | yes | yes | n/a* | yes | yes | n/a |
| 4 | **3** (Fair) | yes | yes | **5** (Excellent) | yes | yes | **+2** |
| 5 | **5** (Excellent) | yes | no | **5** (Excellent) | yes | yes | **+0** |

Mean context-quality score: **before 3.5 → after 5.0** (n=4); after-score was 5–5 across runs.

`n/a*` = the agent answered, but its quality endpoint returned *Assessment unavailable* for that conversation, so there is no score to report — the selection/citation columns are still measured from the answer text.

**Measured success: 5/5 valid runs** select `fct_revenue` **and** cite the glossary term in the *answer text*.

`select fct_revenue` = the agent's **answer** names the canonical `fct_revenue` asset. `cite
term` = the answer credits the glossary term — either the qualified id `MetricCourt.revenue`
verbatim, or a glossary reference for `revenue` that is not reporting the definition's absence
(the term's display name is just `revenue`, so the agent naturally writes "the canonical
`revenue` glossary term"). `Δ` = after-score minus before-score. **Success (per acceptance):
≥4/5 after-runs select `fct_revenue` AND cite the term.**

> **Scope correction vs PLAN.md fix #21.** The planned check was a substring match over the
> agent's whole **stdout**, which is what `AgentResult.expected_mentions_hit` still ships. That
> check is useless for a before/after contrast: the transcript embeds the *tool-call JSON*, so a
> catalog search prints `urn:li:glossaryTerm:MetricCourt.revenue` even when the term's
> description is `""`. Measured on the transcript, **all four expected mentions hit in every
> before-run too** — a 100% "pass" that proves nothing. The table above therefore scores the
> `COMPLETE` event's answer text. The shipped field is left alone; the memo just does not rely
> on it.

### How to read the numbers

- The **context-quality score** is the headline, and it ends at **5 (Excellent)** on every
  after-run that was scored. The *before* score is the noisy end: measured **2, 4, 3, 3, 5**
  across the five cycles — same reset, same question, same model. Quote the delta from a specific
  run, never as "always 3 → 5".
- **Run 5's before scored 5, and the reset was still clean.** The strings `metric_canonical`,
  `metric_nonconforming`, `mc_p*` and `canonical_sql` appear **zero** times in that run's before
  artifact — the agent never saw a MetricCourt artifact — and its answer did **not** cite the
  term. The judge's written reason nonetheless credits "an explicitly tagged canonical revenue
  table with a clear view definition and description": that is the *dbt-ingested* view definition
  and model description (native catalog metadata, present in every before state), graded
  leniently. So the ceiling case is judge variance, not a leaked reset — which is exactly why the
  demo quotes the reason and the citation, not the before number.
- The agent's own written reasons say why, in its words. Before (run 1, score 2): *"The glossary
  term for 'revenue' had no description and no supporting documents were found, forcing the agent
  to improvise by inferring the correct table from tags and SQL rather than relying on a
  documented definition."* After (run 1, score 5): *"The glossary provided a precise canonical
  definition with required filters and asset name, and the agent successfully matched it to the
  correct canonical table (avoiding tagged nonconforming variants) with no improvisation needed."*
  That pair is the demo beat in the agent's own voice.
- **The arithmetic is not the differentiator.** The agent recovered the correct **150 / 215** in
  *all five* before-runs — it can query the well-named `fct_revenue` view directly and re-derive
  from `stg_orders`. A demo leaning on "the number changed" would fall flat; lean on the quality
  score, the canonical citation, and the after-run behaviour of *explicitly rejecting the decoys
  by tag* (run 1: "Other tables like `rev_gross`, `rev_growth`, `rev_items`, `rev_ops` are tagged
  `metric_nonconforming` … avoiding those").
- **`before selects fct_revenue` is "yes" everywhere**, for the same reason — the asset is
  findable by name. What write-back changes is *why* the agent picks it: guesswork before, a cited
  definition after.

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

- **A dead conversation still returns a plausible score — this is the dangerous one.** When the
  LLM call fails (here: OpenRouter **HTTP 402**, credits exhausted, mid-protocol on the first
  sitting's runs 4–5 — since re-run for real, artifact kept), the
  SSE stream carries an `ERROR` event, the answer text is **empty** — and
  `GET /api/conversations/{id}/quality` still answers **`{"score": 3}`** with the reason *"No
  context lookups yet"*. A harness that reads only the score records a clean-looking `3` for a run
  that never happened, and a 5-run average silently absorbs it. The same trap exists one step
  softer: a conversation that *did* answer can come back *"Assessment unavailable"*, also scored
  `3` (run 3). **Never treat the quality score as data without checking for an `ERROR` event, a
  non-empty answer, and a non-placeholder reason** — `scripts/wp14_summarize.py` now drops all
  three cases rather than scoring them, which is why the table above says *blocked* and `n/a*`
  instead of quietly reporting five runs.
- **Whole-transcript mention checks cannot measure grounding.** See the scope correction under the
  success table: the tool-call JSON in the stream contains the term URN even when the definition is
  empty, so every before-run "cites the term" at 100%. Measure the `COMPLETE` answer text.
- **Semantic search is unavailable on the OSS quickstart.** Every ask logs a `GraphError`
  (*"Invalid syntax with offending token '<EOF>'"*) from `datahub_agent_context.mcp_tools.documents`
  and falls back to keyword-only search. Non-fatal — grounding still works and the after-runs still
  score 5 — but it is noise in the agent log during a live demo, and it means the beat is being
  demonstrated on the *weaker* of the agent's two retrieval paths.
- **Empty `DATAHUB_GMS_TOKEN` → zero grounding tools.** The quickstart GMS is no-auth, so the
  natural token is empty; `build_datahub_tools` only loads the DataHub tools when *both* URL and
  token are truthy. Fix: `DATAHUB_GMS_TOKEN=dummy-token` (ignored server-side). Without it the
  agent silently answers from the warehouse only and never cites the catalog.
- **The glossary term is durable — removing associations is not a real "before".** Deleting the
  term/tag *links* (or the structured properties) does **not** degrade grounding: the term entity
  and its definition remain discoverable via search, and the agent still scores 5. A genuine
  "before" requires **blanking the term definition itself** (and stripping the doc blocks, which
  name the canonical asset in prose). (Empirically: association-only reset held at quality 5;
  definition-blanking dropped it to 2–4.) This is a feature, not a bug —
  MetricCourt's value is a *durable, discoverable* canonical definition — but it dictates how the
  reset must work, and it means an accidental un-tagging in production would not silently regress
  downstream agents.
- **Numbers survive a bad catalog.** Because the canonical view is well-named, the agent recovers
  150/215 even in the "before" state, so a demo that leans on "the number changed" would fall
  flat. Lean on the **context-quality score and the canonical citation** instead.
- **Live-LLM latency / flakiness / billing.** Each grounded answer is a ~60–120 s streamed
  tool-use loop against a hosted model, and a full 5-run protocol is ~10 asks. This run exhausted
  the OpenRouter balance partway through (0.40 USD left of 680), which is what blocked runs 4–5 —
  **check the provider balance before starting a protocol or a rehearsal**, and note that the
  agent requests up to 65 536 max_tokens per call, so a thin balance fails the *request* outright
  rather than degrading. (`GET https://openrouter.ai/api/v1/credits` returns
  `total_credits`/`total_usage` — a one-line pre-flight check; the two blocked cycles were
  re-run clean the next day once the balance was topped up.) For a live stage this is a real risk; §5 covers the deterministic
  fallbacks.

## 5. Demo-beat recommendation

**Run the beat live if the stack is healthy — it is the strongest version.** Staging:

1. **Before** — reset the catalog (`scripts/wp14_agent_loop.py --reset-only`, or start from a
   pre-write-back catalog), ask the revenue question, and read out the chip's **reason** rather
   than promising a specific number: the score landed on 2, 4, 3, 3 and 5 across five identical
   resets, so "watch it say it had to improvise" is a claim that survives a live run and
   "watch it say 3" is not. The one before-run that scored 5 still failed to cite the term — so
   the **citation** is the second claim that always holds.
2. **MetricCourt** — narrate `metriccourt run --metric revenue --write-back` (optionally
   `writeback --dry-run` first to show the intended aspect batch), applying the glossary term +
   structured properties + tags.
3. **After** — ask the same question in a fresh conversation; the agent cites the canonical
   `revenue` glossary definition, names `fct_revenue`, **explicitly rejects the `rev_*` decoys by
   their `metric_nonconforming` tag**, and the chip goes to **5 (Excellent)** — that happened on
   every scored after-run. Show the two reasons side by side; the delta is the beat.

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
