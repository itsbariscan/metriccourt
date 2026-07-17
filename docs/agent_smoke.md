# WP-03b — Analytics Agent Smoke (GATE INPUT C)

**Verdict: `GATE_C=GREEN`.** The DataHub OSS Analytics Agent (`datahub-analytics-agent` 0.3.4,
Apache-2.0) installs, connects to the **local OSS quickstart GMS** at `http://localhost:8080`, and
**grounds its answers in the local DataHub catalog** — verified end-to-end over its headless HTTP
API against the WP-03 spike dataset. It also drives an OpenRouter (`anthropic/claude-sonnet-5`) LLM
via its built-in OpenAI-compatible provider, and ships an always-on `/improve-context` write-back
meta-skill. The signature before/after demo beat is viable on local OSS with no Cloud token.

Reproduce: run the exact commands in the appendix at the bottom of this memo.

## 1. Install

- Package: **`datahub-analytics-agent==0.3.4`** (PyPI; versions 0.1.0–0.3.4 published). CLI entry
  point `analytics-agent`. Serves on **:8100** by default.
- **Python gate:** requires **`>=3.11`**. The repo `.venv` is **Python 3.9.6**, so the agent
  **cannot** be installed into it. Installed into a throwaway **3.12** venv instead
  (`uv venv --python python3.12`). This is not a real blocker for us — the agent is an out-of-repo
  service that talks to DataHub/Postgres/LLM purely over the network; it never needs to share our
  interpreter. Recommend running it from its own venv (or `uvx`/container) for the demo.
- Key transitive deps confirm the provider/connector surface: `langchain-anthropic`,
  `langchain-openai`, `langchain-aws`, `langchain-google-genai`, `acryl-datahub`,
  `datahub-agent-context`, `psycopg2-binary`, `asyncpg`, `fastapi`, `uvicorn`, `pydantic-settings`.

## 2. Config surface (headless — no browser wizard needed)

`analytics-agent quickstart` opens a **browser** setup wizard, but the whole thing is configurable
via **env vars + `config.yaml`** (pydantic-settings; `main.py` loads `<CONFIG_DIR>/.env`). Config
dir = `ANALYTICS_AGENT_CONFIG_DIR` (default `~/.datahub/analytics-agent/`). Headless flow that
worked: write `.env` + `config.yaml` → `analytics-agent bootstrap` (Alembic migrate + seed
YAML→SQLite) → `analytics-agent start` (daemonizes, PID file) → drive the REST/SSE API.

### Exact keys used

**`<CONFIG_DIR>/.env`:**

| Key | Value used | Notes |
|---|---|---|
| `LLM_PROVIDER` | `openai-compatible` | selects the OpenAI-compatible factory |
| `OPENAI_COMPATIBLE_BASE_URL` | `https://openrouter.ai/api/v1` | OpenRouter |
| `OPENAI_COMPATIBLE_API_KEY` | *(env name `OPENROUTER_SCRP_API_KEY` from `~/Documents/cred.md`)* | value never printed |
| `OPENAI_COMPATIBLE_MODEL` / `LLM_MODEL` | `anthropic/claude-sonnet-5` | all four tiers (main/chart/quality/delight) fall back to this for the compat provider |
| `DATAHUB_GMS_URL` | `http://localhost:8080` | local OSS quickstart GMS |
| `DATAHUB_GMS_TOKEN` | `dummy-token` | **must be non-empty** — see §3 |
| `ANALYTICS_AGENT_CONFIG_DIR`, `DATABASE_URL`, `ENGINES_CONFIG` | scratchpad paths | isolated SQLite state |
| `DATAHUB_TELEMETRY_ENABLED` | `false` | opt out of Mixpanel |

**`<CONFIG_DIR>/config.yaml`** (seeded into the DB by `bootstrap`; the chat path reads platforms
and engines from the DB, not the YAML directly):

```yaml
context_platforms:
  - type: datahub          # native REST/GraphQL transport (not MCP)
    name: default
    url: "http://localhost:8080"
    token: "dummy-token"
engines:
  - type: postgresql       # SQLAlchemyQueryEngine
    name: metriccourt
    connection:
      dialect: postgresql+psycopg2
      host: localhost
      port: 5433           # demo/docker-compose.yml host port (metriccourt-postgres)
      user: metriccourt
      password: metriccourt
      database: metriccourt
```

Config keys relevant to each connection:
- **DataHub** — `context_platforms[].{type,name,url,token}` (type `datahub` = native REST/GraphQL;
  type `datahub-mcp` = MCP transport, also supported: http/streamable_http/sse/stdio). Fallback env
  vars `DATAHUB_GMS_URL` / `DATAHUB_GMS_TOKEN` when no YAML entry.
- **Postgres warehouse** — `engines[].connection.{dialect,host,port,user,password,database}` →
  `sqlalchemy.engine.URL`. Confirmed registered: `GET /api/engines` →
  `[{"name":"metriccourt","type":"sqlalchemy"}]`.

## 3. DataHub connection method — the one gotcha

Native transport (`DataHubClient(server=url, token=token)`). **`build_datahub_tools` only builds the
grounding tools when BOTH `url` AND `token` are truthy** (`context/datahub.py`). The quickstart runs
with `METADATA_SERVICE_AUTH` **disabled**, so the natural token is empty — which would silently load
**zero** DataHub tools. Fix: set a **dummy non-empty token**. Verified directly that both empty and
`"dummy-token"` connect and `exists()` returns `True` against the no-auth GMS — the token is simply
ignored server-side. So `DATAHUB_GMS_TOKEN=dummy-token` (and the same in `config.yaml`) is the
working recipe for local OSS. No Cloud token, no PAT, no auth setup required.

## 4. LLM provider result — GREEN

The agent supports a custom `base_url` via the **`openai-compatible`** provider
(`_build_openai_compatible` → `langchain_openai.ChatOpenAI(base_url=...)`). OpenRouter with
`anthropic/claude-sonnet-5` works. It does **not** require a first-party openai/anthropic/google
key. `GET /api/settings/llm` →
`{"provider":"openai-compatible","model":"anthropic/claude-sonnet-5","has_key":true,"base_url":"https://openrouter.ai/api/v1", ...}`.
(Native `anthropic`, `openai`, `google`, `bedrock` providers also exist if we ever want them.)

## 5. Grounding result — GREEN (verbatim evidence)

Question sent (engine `metriccourt`): *"Search the DataHub catalog connected to you. List every
dataset you find, its data platform, and report whether any dataset has a canonical SQL definition
recorded in its structured properties. Name the exact dataset URN."*

**Tool calls the agent made** (real DataHub context tools against local GMS):
1. `search` → `{query:"*", filter:"entity_type = dataset", num_results:50}` → returned the 1 ingested
   dataset with platform, tags, description.
2. `get_entities` → `urn:li:dataset:(urn:li:dataPlatform:postgres,metriccourt_spike.throwaway,DEV)`
   → full aspects incl. structured properties, tags, glossary term.

**Final answer (excerpt):**
> ...found **exactly one dataset**:
> `urn:li:dataset:(urn:li:dataPlatform:postgres,metriccourt_spike.throwaway,DEV)` — throwaway —
> **postgres (PostgreSQL)** — DEV.
> Yes — this dataset **does** have a canonical SQL definition recorded in its structured properties:
> Property `urn:li:structuredProperty:metriccourt.canonical_sql` (display name "Canonical SQL"),
> Value `SELECT 1 AS spike`. Tags: `metriccourt_preexisting`, `metric_nonconforming`. Glossary term:
> `urn:li:glossaryTerm:MetricCourt.spike`.

Every fact in the answer traces to the live catalog (the WP-03 spike dataset), including the
`metriccourt.canonical_sql` structured property and the `metric_nonconforming` tag. No hallucination.

**Context-quality score** (`GET /api/conversations/{id}/quality`): **`{"score":5,"label":"Excellent"}`**
— reason: *"The single dataset returned included complete structured properties, tags, and glossary
terms that directly and fully answered the query about canonical SQL without any need for
improvisation."* This is the agent's own cited-asset / context-quality signal, and it is the exact
metric MetricCourt improves in the before/after.

## 6. `/improve-context` capability + write-back tools (the loop-closer)

- `/improve-context` is an **always-on meta-skill** injected into the system prompt
  (`skills/improve-context/SKILL.md`, `skills/loader.py:get_improve_context_prompt_section`). Probed
  it: the agent invoked the skill, ran semantic + keyword `search_documents` over the DataHub
  knowledge base, found **genuine documentation gaps** for the `canonical_sql` property, and drafted
  a write-back plan — without inventing docs.
- **Write-back mutation tools available** (gated behind the `enabled_mutation_tools` setting, **off
  by default** = read-only-safe): `add_structured_properties`, `update_description`, `add_tags`,
  `add_glossary_terms`, `add_owners`, `set_domains`, `save_document`, and the matching `remove_*`.
  Read-only set (10): `search`, `get_entities`, `get_lineage`, `get_lineage_paths_between`,
  `get_dataset_queries`, `get_dataset_assertions`, `list_schema_fields`, `search_documents`,
  `grep_documents`, `get_me`.
- These are precisely MetricCourt's write-back primitives (`add_structured_properties` /
  `update_description` correspond to what WP-03 write-path emits). The demo can either let the agent
  write back with mutations enabled, **or** — cleaner and safer for a live demo — have MetricCourt do
  the write-back and let the agent (read-only) re-answer and re-score.

## 7. Verdict & recommendation for the demo loop-closer beat

**GATE_C=GREEN — the signature before/after beat is viable on local OSS quickstart.** Recommended
staging: (1) *Before* — with the catalog messy/underspecified, ask the agent a revenue-style metric
question; capture its answer + the low context-quality score and note the missing/`metric_nonconforming`
signals. (2) MetricCourt writes back (structured `canonical_sql`, description, conformance tag/term)
— narrate via `writeback --dry-run` then apply. (3) *After* — re-ask the same question in a fresh
conversation; the agent now grounds on the corrected metadata and the context-quality score rises.
The quality endpoint gives us a crisp on-screen number to show the jump.

Keep the agent **read-only** during the demo (mutations off) and make MetricCourt the sole writer —
this makes the "MetricCourt closed the gap" narrative unambiguous and avoids the agent and MetricCourt
racing on the same aspects. If the agent's live LLM is ever flaky on stage, `MOCK_LLM=1` gives a
deterministic canned stream (`agent/mock_llm.py`) as a fallback for the beat.

**No `AgentResult`/`domain.py` change is required** for GATE_C — grounding, cited assets, and the
context-quality score are all observable from the agent's own API; our `AgentResult` fields
(question/answer/grounded/quality) map cleanly onto `COMPLETE.payload.text` + the `/quality` endpoint.

## Appendix — exact reproduce commands

```bash
# agent runs in its own 3.11+ venv (repo venv is 3.9 → too old)
uv venv --python python3.12 aa_venv && source aa_venv/bin/activate
uv pip install datahub-analytics-agent            # -> 0.3.4
export ANALYTICS_AGENT_CONFIG_DIR=$PWD/aa_config  # then write .env + config.yaml per §2
set -a; source "$ANALYTICS_AGENT_CONFIG_DIR/.env"; set +a
analytics-agent bootstrap                         # migrate + seed YAML->DB
analytics-agent start --port 8100                 # headless; PID file; :8100
# drive it:
CID=$(curl -s -X POST localhost:8100/api/conversations -H 'content-type: application/json' \
      -d '{"title":"smoke","engine_name":"metriccourt"}' | jq -r .id)
curl -sN -X POST localhost:8100/api/conversations/$CID/messages \
      -H 'content-type: application/json' -d '{"text":"<catalog question>"}'   # SSE stream
curl -s localhost:8100/api/conversations/$CID/quality                          # context-quality score
analytics-agent stop
```

Env prerequisites at test time: DataHub OSS quickstart GMS `:8080` (no-auth), frontend `:9002`,
`metriccourt-postgres` `:5433`, all healthy; one WP-03 spike dataset ingested.
