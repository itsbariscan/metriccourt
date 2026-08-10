# WP-14 agent loop — re-measurement on the upgraded stack (2026-08-10)

`docs/agent_loop.md` records the original 5-run measurement taken on **DataHub quickstart
`v1.5.0.6` / `acryl-datahub 1.3.1.7`**. The submission-day stack is **quickstart `v1.7.0` /
`acryl-datahub 1.6.0.15`**, so the loop was re-run on it before submitting. Same driver, same
protocol, same question, 3 cycles:

```
ANALYTICS_AGENT_CONFIG_DIR=~/Documents/hackathons/metriccourt-aa/aa_config \
METRICCOURT_ANALYTICS_AGENT_BIN=~/Documents/hackathons/metriccourt-aa/aa_venv/bin/analytics-agent \
PYTHONPATH=src .venv/bin/python scripts/wp14_agent_loop.py --runs 3 \
  --out /Users/bcsayin/Documents/hackathons/metriccourt/runs/wp14_aug10
PYTHONPATH=src .venv/bin/python scripts/wp14_summarize.py \
  --runs-dir /Users/bcsayin/Documents/hackathons/metriccourt/runs/wp14_aug10
```

(Both `--out` and `--runs-dir` must be ABSOLUTE — a relative path crashes on `Path.relative_to`.)

## Result

| run | before score | before selects `fct_revenue` | before cites term | after score | after selects `fct_revenue` | after cites term | Δ |
|---|---|---|---|---|---|---|---|
| 1 | **3** (Fair) | yes | yes | **4** (Good) | yes | yes | **+1** |
| 2 | **5** (Excellent) | yes | no | **5** (Excellent) | yes | yes | **+0** |
| 3 | **4** (Good) | yes | no | **5** (Excellent) | yes | yes | **+1** |

Mean context-quality score: **before 4.0 → after 4.7** (n=3).
**3/3 after-runs select `fct_revenue` and cite the glossary term in the answer text.**

## What this changes

- **The acceptance criterion holds and is now cumulative: 8 of 8 after-runs** across both stacks
  (5/5 in July, 3/3 today) select the canonical asset *and* cite the glossary definition in the
  answer text. That is the claim to make.
- **The headline number moved and must not be quoted as a constant.** After-runs scored 5/5 on
  every scored July run but **4–5** today; before-runs have now measured **2, 3, 4, 5** across the
  two sessions. The score is a noisy instrument on both ends — quote the agent's written *reason*
  and its citation, never a bare number, on camera or in the submission.
- Run 1's *before* also cited the term in its answer text — the first time the before-shot has done
  so. Consistent with the known reset noise (July's run 5 scored a clean 5 on the before shot with
  zero MetricCourt artifacts present): a blanked glossary term is still a discoverable entity, and
  the judge model is lenient toward dbt-native metadata.

Raw artifacts: `runs/wp14_aug10/run{1,2,3}/{before,after}/analytics_agent_result.json`
(gitignored — regenerate with the commands above).
