# Run correlation

Every eval run carries five identifiers. Each one is created by a different system;
this page says where each comes from and how to get from one to the others.

| ID | Created by | Stored in `RUN_DIR` | In the event | In Postgres (`agent_learning`) |
| --- | --- | --- | --- | --- |
| `run_id` | `invoke.sh` (uuidgen), before the agent is called | `run.json` | `run_id` | `executions.run_id` (PK) |
| `context_id` | kagent, in the A2A response (`contextId`) | `session-id` | `context_id` | `executions.context_id`, `UNIQUE (agent, context_id)` |
| `task_id` | kagent, in the A2A response | `task-id` | `task_id` | `executions.task_id` |
| `trace_id` | OpenTelemetry in the agent runtime | inside `trace.otlp.json` | `trace_id` | `executions.trace_id` |
| `event_id` | `build-event.sh` (uuidgen), each time an event is built | `event.json` | `event_id`, header `X-Learning-Event-Id` | `ingested_events.event_id` (PK) |

## How they link

```text
invoke.sh ──run_id──────────────────────────────────────────────┐
   │ A2A SendMessage                                            │
   ▼                                                            │
kagent ──contextId, taskId──▶ session-id, task-id               │
   │ OTel spans carry gen_ai.conversation.id = contextId        │
   ▼                                                            │
agentevals session (sessionId = contextId)                      │
   │ export-trace.sh: GET /api/streaming/sessions/{id}/otlp     │
   ▼                                                            │
trace.otlp.json ──earliest span with that conversation id──▶ trace_id
   │                                                            │
   ▼                                                            ▼
build-event.sh ──event_id──▶ event.json ──▶ workflow A ──▶ executions row
```

- **`context_id` is the join key to telemetry.** agentevals groups spans into a session
  by `gen_ai.conversation.id`, which kagent sets to the A2A `contextId`. `export-trace.sh`
  only exports the session whose id equals `session-id`; it never falls back to the newest
  session, so a missing id fails the run instead of scoring someone else's trace.
- **`trace_id` is the join key to logs.** Services behind agentgateway log `trace.id`
  (for example `kb-mcp-read`), so a tool failure in a run can be found with
  `kubectl logs … | grep <trace_id>`. A session can hold more than one trace;
  the event records the earliest one, and `score.json` lists every trace it scored.
- **`run_id` is ours and is the only ID that always exists.** A run that fails before
  kagent answers has no `context_id`, `task_id` or `trace_id`; those fields are `null`
  in the event and the row still records the failure (`failed_stage: invoke`).
- **`event_id` identifies a delivery, not a run.** Resending the same `event.json`
  (`task learning:emit`, `task learning:resend`) reuses its `event_id` and is answered
  `duplicate`. Rebuilding it (`task learning:ingest`) makes a new `event_id` for the
  same `run_id`, which the database rejects (422), so a run is recorded once.

## Lookups

```bash
# Run folder → everything
jq '{run_id, context_id, task_id, trace_id, event_id}' .eval-runs/<id>/event.json

# context_id → run folder
grep -l <context_id> .eval-runs/*/session-id

# trace_id → tool server logs during the run
kubectl --context mlops -n ai logs deploy/kb-mcp-read | grep <trace_id>
```

```sql
-- run_id or context_id → recorded result and feedback
SELECT e.run_id, e.eval_case, e.failed_stage, e.evaluation_status, f.source, f.verdict
FROM agent_learning.executions e
LEFT JOIN agent_learning.feedback f USING (run_id)
WHERE e.run_id::text = $1 OR e.context_id = $1;
```
