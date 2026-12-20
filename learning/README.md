# learning

Improvement-loop records (ADR 0001 option 1, `homelab/.ai/stories/improvement-loop.md` M0/M1).

| Path | What |
| --- | --- |
| `contracts/event.schema.json` | `agent.execution.completed`, emitted once per eval run, pass or fail |
| `migrations/` | `agent_learning` schema; `ingest_event(jsonb)` (idempotent on `event_id`); `ingest_signed(body, ts, sig)` checks the HMAC in Postgres |
| `migrate.py` | Applies migrations once each (drift-checked) and stores the webhook key |
| `CORRELATION.md` | How `run_id`, `context_id`, `task_id`, `trace_id` and `event_id` link runs, traces, logs and rows |
| `tests/` | Contract tests; migration tests run when `LEARNING_TEST_DATABASE_URL` points at a throwaway database |

## Flow

```text
task evals:run AGENT=… CASE=…
  invoke → export → score → assert     (stops at the first failing stage)
  learning:event  → RUN_DIR/event.json  (always; validated against the schema)
  learning:emit   → HMAC POST to n8n agent-learning-capture  (secret read from the cluster unless exported)
n8n workflow A → SELECT agent_learning.ingest_signed(raw_body, ts, sig)
                 (homelab/platform/automation/workflows/agent-learning/capture.json)
```

## Rules the contract enforces

- `verification.status` is `unknown` until an independent verifier sets it; `passed` requires `verifier` and `evidence_uri`.
- A run that never produced a score is `evaluation.status: missing`, never a pass.
- `agent_revision.kind: source_git` is the repo commit, not proof of what is deployed.

## Reporting: proving an agent improved

Migration `0004` adds read-only views (role `agent_learning_reader`, Grafana dashboard **Agent
Learning**, `homelab/platform/observability/.../dashboards/agent-learning.yaml`):

| View | Answers |
| --- | --- |
| `scored_executions` | Runs that reached a verdict. invoke/export/score failures are harness problems and are excluded. |
| `revision_pass_rates` | pass@1 (cases weighted equally) and pass^k per revision × model × eval set. A trend, not proof. |
| `experiment_arms` | Per arm: pass rates, 95% Wilson interval, and validity counts (revisions, eval sets, models, dirty runs). |
| `experiment_comparison` | `improved` / `regressed` / `inconclusive` / `insufficient_trials` / `invalid` for baseline vs candidate. |

"The agent learned" means `experiment_comparison.verdict = 'improved'`: same eval set, model and
cases on both arms, one clean committed revision per arm, at least 3 trials per case, and the
candidate's interval entirely above the baseline's. Trials of one case are correlated, so the
interval is optimistic. Treat `improved` as necessary, not sufficient, until held-out cases and
outcome verification (M1) exist.

```bash
exp=$(uuidgen | tr A-Z a-z)
git checkout <baseline>   # deploy it
task evals:experiment AGENT=solutions-architect EXPERIMENT_ID=$exp ARM=baseline TRIALS=5
git checkout <candidate>  # deploy it
task evals:experiment AGENT=solutions-architect EXPERIMENT_ID=$exp ARM=candidate TRIALS=5
```

## Commands

```bash
task learning:ingest RUN_DIR=.eval-runs/<id>   # rebuild + send an existing run's event
task learning:resend                           # resend every run the webhook never accepted (DRY_RUN=true lists them)
task learning:test                             # contract tests
task learning:test   # + migration tests (needs pgcrypto, e.g. postgres:16)
task learning:migrate
task learning:set-key
```

Deploy runbook: `homelab/platform/automation/workflows/agent-learning/README.md`.
