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

## Commands

```bash
task learning:ingest RUN_DIR=.eval-runs/<id>   # rebuild + send an existing run's event
task learning:resend                           # resend every run the webhook never accepted (DRY_RUN=true lists them)
task learning:test                             # contract tests
LEARNING_TEST_DATABASE_URL=postgresql://… task learning:test   # + migration tests (needs pgcrypto, e.g. postgres:16)
DATABASE_URL=postgresql://agent_learning:…@…/agent_learning task learning:migrate
DATABASE_URL=… LEARNING_WEBHOOK_SECRET=… task learning:set-key
```

Deploy runbook: `homelab/platform/automation/workflows/agent-learning/README.md`.
