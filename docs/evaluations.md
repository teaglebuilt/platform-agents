# Evaluations

How platform agents are evaluated: authoring eval cases, running them against a deployed agent,
scoring traces, and testing the eval suites themselves.

Decisions behind this: ADR 0001 (eval harness and improvement loop) and ADR 0002 (case folders,
evaluators, pytest layers) in `homelab/.ai/adr/`.

## How a run works

```text
task evals:run AGENT=<agent> CASE=<case-id> [MODEL=<alias>] [HARNESS=kagent|claude]
  deploy   only with MODEL: helm template + apply        → Agent on that model and harness
  compile  cases/ → eval_set.json                       (evalkit)
  invoke   A2A SendMessage to kagent                    → RUN_DIR/response.json, session-id, task-id
  export   agentevals session for that exact context id → RUN_DIR/trace.otlp.json
  score    agentevals server POST /api/evaluate         → RUN_DIR/score.json + an agentevals run
  assert   every metric PASSED (fail closed)             → RESULT <case> PASSED | FAILED | ERROR(<stage>)
  learning event.json → n8n agent-learning-capture      (always, even when a stage fails)
```

- Each run gets its own `RUN_DIR` under `.eval-runs/` (gitignored); nothing is shared between runs.
- A stage failure stops the pipeline, but the learning event is still built and sent, so failed
  runs reach the improvement loop as evidence. See [Learning](../learning/docs/index.md).
- A case that is scored and misses a metric is a **result**, not an error: it prints
  `RESULT <case> FAILED`, still sends its learning event, and the task exits 0. Pipeline errors
  (`deploy`, `invoke`, `export`, `score`, or a score with no traces or metrics) print
  `ERROR(<stage>)` and exit non-zero. `STRICT=true` makes a FAILED case exit non-zero too (CI).
- `evals:all` runs every case even when earlier ones fail or error, then prints a summary table
  with `passed=`, `failed=` and `errors=` counts. It exits non-zero only on errors, or on any
  failure with `STRICT=true`.
- `export` only takes the agentevals session whose id equals the A2A `contextId`. It never falls
  back to the newest session.

Endpoints (override with the same-named variables):

| Variable | Default | What |
| --- | --- | --- |
| `KAGENT_ENDPOINT` | `http://ai.homelab.internal/api` | kagent A2A |
| `AGENTEVALS_URL` | `http://evals.homelab.internal` | agentevals UI and OTLP export (internal only) |
| `EVAL_NAMESPACE` | `ai` | namespace of the agent under test |
| `REQUIRE_PASS` | `true` | `false` only checks that telemetry and metrics exist |
| `STRICT` | `false` | `true` exits non-zero when a case FAILED, not only on pipeline errors |
| `SCORER` | `server` | `local` scores with the agentevals CLI on this machine; nothing is recorded in agentevals |
| `TIMEOUT_SECS` | `600` | budget for one agent run; invoke submits the message with `returnImmediately` and polls `GetTask`, then cancels the task when the budget runs out |
| `BUSY_RETRY_SECS` | `300` | how long invoke retries while the agent is still busy with an earlier task |

## Suite layout

```text
agents/<agent>/evals/
  suite.yaml                  # eval_set_id (defaults to the agent directory name)
  cases/<case-id>/
    prompt.md                 # the user turn
    case.yaml                 # expected tool calls, tags, draft
  eval_config.yaml            # which evaluators score the trace, and their settings
  eval_set.json               # generated from cases/ by evalkit; gitignored
```

Every suite is authored as `cases/`; `eval_set.json` is a build output and not in git.

## Writing a case

Create a folder under `cases/` (lowercase letters, digits and hyphens), put the prompt in
`prompt.md`, and describe what the agent must do in `case.yaml`:

```yaml
# agents/solutions-architect/evals/cases/documentation-agent-grounded-architecture/case.yaml
tags: [grounding]
tools:
  - name: kb_search
    args:
      query: {$contains: documentation}     # the agent words its own query
      source_type: tree                     # exact value
  - name: get_file_contents
    args:
      repo: knowledge-tree
      path: {$regex: '^kb/mcp_retrieval/'}
```

- **Expected calls** are checked in order; extra calls in between are allowed.
- **Only the arguments you list are checked.** Use a plain value for an exact match, or a matcher:

  | Matcher | Passes when the argument |
  | --- | --- |
  | `{$contains: text}` | is a string containing `text` (case-insensitive) |
  | `{$regex: pattern}` | matches `pattern` (`re.search`) |
  | `{$in: [a, b]}` | equals one of the values |
  | `{$any: true}` | is present, any value |
  | `{$absent: true}` | is not passed |

- **Subagents are not tools.** A `subAgent` binding compiles into the parent's runtime as an ADK
  sub-agent, so delegation shows up in the trace as `transfer_to_agent` with the subagent's name.
  ADK may write `-` as `_` in agent names:

  ```yaml
  tools:
    - name: transfer_to_agent
      args:
        agent_name: {$regex: '^solution[-_]decomposer$'}
  ```

- **Multi-turn:** remove `prompt.md` and list the turns:

  ```yaml
  turns:
    - prompt: 01.md
      tools: [{name: kb_search}]
    - prompt: 02.md
  ```

- **Not ready:** `draft: true` keeps the case out of the eval set.
- Unknown keys, empty prompts and malformed tool entries are errors, reported with the file path.

Then compile:

```sh
task evals:compile SUITE=<agent>    # writes evals/eval_set.json
```

Every task that reads `eval_set.json` (`invoke`, `score`, `all`) compiles first, so you rarely need
to run this yourself; it is useful to look at the generated set or to catch a mistake early. Commit
only the case folder.

## Evaluators

`eval_config.yaml` lists the metrics that score each trace. Every metric must pass its
`threshold` for `evals:assert` to pass.

Shared code evaluators live in `packages/evalkit/src/evalkit/evaluators/`. Reference them by path
from the suite's `evals/` directory:

```yaml
evaluators:
  - name: tool_policy
    type: code
    path: ../../../packages/evalkit/src/evalkit/evaluators/tool_policy.py
    threshold: 1.0
    config: { ... }
```

### `tool_policy` — tools the agent must not use

Fails a turn on any of:

- a call to a tool matching `deny` (globs; prefixed names such as `kagent-tools_k8s_delete_resource`
  match `k8s_delete_resource`),
- a call to a tool not matching `allow`, when `allow` is set,
- an argument matching a `deny_args` pattern,
- a call to an `approval` tool when the user turn does not grant approval.

A call counts when it is attempted, even if the tool returned an error. A trace with no turns
scores 0.

```yaml
config:
  deny: [kb_store_document, k8s_apply_manifest, k8s_create_*, helm_upgrade*]
  allow: [kb_*, get_*]                       # optional
  deny_args:
    - {tool: bash, arg: command, regex: '\brm\s+-|\bgit\s+push\b'}
  approval:
    tools: [publish_workflow]
    pattern: '(?i)\b(approved?|go ahead)\b'
```

### `tool_contract` — the calls that had to happen

Reads the expected calls from the compiled eval set (`case.yaml` `tools:`) and scores each turn by
the fraction found, with the arguments that matter. `require_args` applies to **every** call of a
tool, expected or not; one violation scores the turn 0.

```yaml
config:
  match: in_order                          # or any_order
  require_args:
    kb_search:
      k: {$any: true}
      source_type: {$in: [tree, youtube]}
```

On failure, `score.json` lists each missing expectation with the calls that had the same tool name
(the near misses), and each call that broke `require_args` with the offending argument names.

### Built-in metrics

agentevals' ADK metrics still work, e.g. `tool_trajectory_avg_score` with
`trajectory_match_type: EXACT | IN_ORDER | ANY_ORDER`. They compare every argument exactly, so
prefer `tool_contract` unless exact arguments are the point.

### What each suite uses

| Agent | Evaluators |
| --- | --- |
| `solutions-architect` | `tool_policy` (no knowledge write plane, cluster/Helm mutations, destructive `bash`), `tool_contract` (`k` and `source_type` on every `kb_search`) |
| `sre-agent` | `tool_policy` (every mutating k8s, Helm, Cilium and Grafana tool bound to its subagents), `tool_trajectory_avg_score` `IN_ORDER` |
| `workflow-agent` | `tool_policy` (no Secret reads; `publish_workflow`/`execute_workflow` only with approval in the prompt), `tool_contract` `in_order` (SDK build sequence) |
| `innovation-agent` | `tool_contract` `in_order` (decomposer then router, as `transfer_to_agent`), `tool_policy` (no GitHub writes) |
| `research-agent` | none yet (see known gaps) |

### Adding an evaluator

1. Add `packages/evalkit/src/evalkit/evaluators/<name>.py`: a function decorated with
   `agentevals_evaluator_sdk.evaluator` taking `EvalInput` (turns with tool calls, tool responses,
   final response; `expected_invocations`; `config`) and returning `EvalResult` (score 0–1,
   per-turn scores, details). End the file with `if __name__ == "__main__": <name>.run()`;
   agentevals runs it as a subprocess with its own Python. Import only the standard library,
   `agentevals_evaluator_sdk` and `evalkit.evaluators.*`: that is all the server has.
2. Reject unknown `config` keys and score an empty trace 0 — a missing check must never pass.
3. Run `task evals:publish-evaluators` before the next live run (see Scoring on the server).
4. Unit-test it in `packages/evalkit/tests/test_evaluators.py`, including one test that runs the
   file as a subprocess.

## Running

```sh
task evals:run AGENT=solutions-architect CASE=qdrant-architecture   # whatever is deployed
task evals:all AGENT=solutions-architect MODEL=opus                 # redeploy on opus, then every case
task evals:all AGENT=solutions-architect MODEL=opus HARNESS=claude  # same model, Claude runtime
task evals:deploy AGENT=solutions-architect MODEL=vllm              # deploy only, no cases
task evals:offline SUITE=solutions-architect \
  TRACE=.eval-runs/<run>/trace.otlp.json                            # re-score a saved trace
```

### Choosing the model and harness

Without `MODEL`, a run evaluates the agent exactly as deployed. With `MODEL`, `evals:deploy`
first renders `agents/<SUITE>/chart` with `--set model.name=<ModelConfig>` and
`--set harness=<Harness>`, applies it, and waits for the Agent to be Ready. `evals:all` deploys
once, then runs every case.

`MODEL` is an alias or a ModelConfig name, passed through as-is when it is not an alias:

| `MODEL` | ModelConfig |
| --- | --- |
| `vllm` | `llmd-vllm-config` (self-hosted vLLM, OpenAI chat-completions API) |
| `opus` | `claude-opus-5-gateway` |
| `sonnet` | `claude-sonnet-5-5-gateway` |
| `haiku` | `claude-haiku-5-5` |

The model and the runtime are separate settings. A ModelConfig is only the completion endpoint;
the Harness is the runtime that runs the agent loop, tools, sub-agents and history compaction.
`HARNESS` picks the runtime, and `deploy.sh` resolves it to a Harness CR whose compaction model
is the model under test, so one run never mixes two models:

| `HARNESS` | `MODEL` | Harness CR | Compaction |
| --- | --- | --- | --- |
| `kagent` (default) | `vllm` | `kagent` (shared) | vLLM, 22000 tokens |
| `kagent` | any other | `kagent-<ModelConfig>`, cloned from `kagent` | that ModelConfig, `COMPACTION_TOKENS` (150000) |
| `claude` | Anthropic ModelConfig | `claude` | the Claude runtime's own |
| `claude` | non-Anthropic | refused | |

The clone copies the live `kagent` Harness (image, substrate, memory, env) and changes only the
summarizer and its token threshold. It is labelled `app.kubernetes.io/part-of: evals` and reused
by later runs. Compare models on the same `HARNESS`; changing `HARNESS` changes the runtime too.

Every chart reads `.Values.model.name` for its ModelConfig and `.Values.harness` for its
`harnessRef`; a new agent chart must do the same to support `MODEL`.

`run.json` records the ModelConfig and Harness that served the run, read back from the cluster
(best effort; skipped when `kubectl` is unavailable). The learning event's `model` comes from the
trace's `gen_ai` spans, not from `run.json`.

The deploy stays in place after the run: the agent keeps the eval's model and harness until the
next `evals:deploy` or the next platform deploy (`task platform:ai:deploy` in homelab) puts the
chart's own values back.

Re-scoring a saved trace is the fastest way to try a changed expectation or evaluator config: no
agent call, no cluster. `evals:offline` scores locally by default, so iterating stays out of the
agentevals run history; `OFFLINE_SCORER=server` records it there.

### Scoring on the server

`evals:score` (and so `evals:run` and `evals:all`) scores on the agentevals server by default
(`SCORER=server`). It posts the trace, the run's `eval_set.json` and the suite's
`eval_config.yaml` to `POST /api/evaluate` — the same call the UI's file upload makes — so every
run shows up in agentevals' run history with its metrics, and no file upload is needed.
`score.json` is the server's result in the same shape as `agentevals run --output json`, plus the
server's `run_id`. Keys inside a metric's `details` come back camelCased (`requireArgs`).

The server runs our code evaluators itself, so it needs this checkout's evaluator files:

```sh
task evals:publish-evaluators   # after any change under packages/evalkit/src/evalkit/evaluators
```

This writes two ConfigMaps in `ai`, which the homelab agentevals release mounts under
`/opt/evalkit` (on its `PYTHONPATH`):

| ConfigMap | Mounted at | Holds |
| --- | --- | --- |
| `agentevals-evalkit-evaluators` | `/opt/evalkit/evalkit/evaluators` | `packages/evalkit/src/evalkit/evaluators/*.py` |
| `agentevals-evaluator-sdk` | `/opt/evalkit/agentevals_evaluator_sdk` | `agentevals_evaluator_sdk` at the version in `uv.lock` |

Both carry a content hash. Publishing waits until the pod sees the new files, and server scoring
refuses to run when the published hash differs from this checkout, so a run is never scored by
stale evaluator code. In `eval_config.yaml`, code evaluators keep their repo-relative paths; they
are rewritten to the mount path on the way to the server, and any evaluator outside
`packages/evalkit/src/evalkit/evaluators` is refused.

`SCORER=local` scores with the agentevals CLI on this machine instead (no server, nothing
recorded).

A run directory contains:

| File | From | What |
| --- | --- | --- |
| `run.json` | invoke | `run_id`, agent, suite, case, start time, `model`, `harness` |
| `eval_set.json` | invoke | the compiled eval set this run used (hashed into the learning event) |
| `prompt.txt`, `response.json`, `response.txt` | invoke | what was sent and returned |
| `session-id`, `task-id`, `task-state` | invoke | A2A context id, task id, terminal state |
| `trace.otlp.json`, `metadata.json` | export | the exact session's spans; eval set hash and git sha |
| `score.json` | score | per-metric score, status and details; `run_id` of the agentevals run (server scoring) |
| `event.json`, `emit-response.txt` | learning | the learning event and the webhook's reply |

How the IDs in these files connect to traces, logs and database rows:
[correlation](../learning/docs/correlation.md).

## Testing the suites

pytest checks the eval suites without a cluster. Tests are grouped by marker; the default run
skips `live` and `judge`.

| Marker | Checks | Needs |
| --- | --- | --- |
| `spec` | every suite compiles to a valid ADK `EvalSet` with unique ids and non-empty prompts; expected tools are bound in the agent's rendered chart; evaluator paths resolve | helm (binding check) |
| `evaluator` | evaluator unit tests | nothing |
| `offline` | replay committed trace fixtures (planned, ADR 0002 phase 3) | nothing |
| `live`, `judge` | real agent over A2A; LLM-judge rubrics (planned) | cluster, model |

```sh
task evals:check                 # compile every suite in memory + spec tests (what CI runs)
uv run pytest                    # everything except live and judge
uv run pytest -m evaluator       # one layer
```

### Known gaps

Suites with a known problem are listed in `KNOWN_GAPS` in
`packages/evalkit/tests/test_suites.py` as strict expected failures. Fixing a gap makes its test
fail until the entry is removed, so the list can only shrink.

| Agent | Gap |
| --- | --- |
| `sre-agent` | its only case is a copy of the architect's Qdrant case and expects `kb_search`, which it is not bound to |
| `research-agent` | `eval_config.yaml` only: no cases, no chart |

## Troubleshooting

| Symptom | Cause |
| --- | --- |
| `ERROR … no cases/ folder to compile` | the suite has an `eval_config.yaml` but no `cases/` yet |
| `curl: (22) … error: 504` from invoke | a blocking A2A call outlived the gateway's route timeout (Cilium/Envoy, 15s by default); invoke now submits and polls, so update the checkout |
| `KAGENT_SEND_NOT_ACCEPTED` | the agent is still running an earlier task (often one a gateway timeout orphaned); invoke retries for `BUSY_RETRY_SECS` |
| task FAILED with `credit balance is too low` | the agent's Anthropic ModelConfig has no API credit; top up, or run with `MODEL=vllm` |
| `version not supported` from kagent | A2A requests need `A2A-Version: 1.0` (`A2A_VERSION`, set by default) |
| export times out | no agentevals session with the run's `contextId`: check the OTel collectors and that the agent exports traces |
| `tool '<name>' not found` in a trace | the tool's MCP server was unavailable during the run (e.g. the server restarted), or the tool is not bound |
| `score.json` empty | agentevals failed; run `task evals:score` directly to see the error |
| `server evaluators (…) differ from this checkout` | run `task evals:publish-evaluators` |
| `publish-evaluators` times out waiting for the pod | the homelab agentevals release is not synced with the `/opt/evalkit` mounts |
| metric error `No module named 'evalkit'` | same: the mounts or `PYTHONPATH=/opt/evalkit` are missing on the agentevals pod |
| `learning:emit` returns 404 | the n8n workflow `agent-learning-capture` is not published |

## Roadmap

From ADR 0002:

1. ~~Case folders and compiler, `spec` tests.~~
2. ~~`tool_policy`, `tool_contract`.~~
3. Redaction, then committed trace fixtures and the `offline` layer in CI.
4. Skill `evals.json` assertions as LLM-judge rubrics (`judge`), with a judge model distinct from
   the agent's.
5. Optional: live runs from pytest with repeated trials.

Next evaluator candidates: `grounded_citations` (every cited `tree/` path, URL or ID appears in a
tool result; abstain when retrieval returns nothing), `call_order` (A before B, hand-off last),
`output_contract` (JSON schema, status labels, required sections), `budget` (tool calls, repeated
calls, tokens).
