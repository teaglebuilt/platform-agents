# Agent Evaluations — Next Steps Plan

**Decisions:** `homelab/.ai/adr/0001-agent-evaluation-and-improvement-loop.md` (harness + improvement loop, Option 1),
`homelab/.ai/adr/0002-eval-authoring-and-pytest-layers.md` (case folders, evaluators, pytest layers)
**Docs:** [`docs/evaluations.md`](../../docs/evaluations.md), [`learning/docs/index.md`](../../learning/docs/index.md)
**Status:** E0 done; E1 operator steps open; E2.1 code done (live run pending); E2.3 started
**Updated:** 2026-12-20
**Clusters:** mlops (kagent agents, agentevals, kb-mcp-read, Qdrant client side), application (Postgres `agent_learning`, n8n, Qdrant)

This plan is the build order for what remains after ADR 0002 phases 1–2. Work packages (WPs) are
sized to one PR each unless noted. **Owner** is *operator* (cluster/UI actions, credentials) or
*agent* (code in this repo or the knowledge repo).

## 0. Ground rules

- Cluster mutations, n8n UI changes and anything needing secrets are operator steps. Code WPs never
  `kubectl apply` or read Secret values.
- Every WP ends with a verification step against real output: a scored trace, a live run, or the
  database. A passing unit test alone is not done.
- `task evals:check` and `uv run pytest` stay green on every PR. `KNOWN_GAPS` in
  `packages/evalkit/tests/test_suites.py` may only shrink.
- Eval expectations change only in `cases/` and `eval_config.yaml`; `eval_set.json` is generated.
- Loosening an expectation to make a run pass needs a stated reason in the PR (prompt vs eval
  decision), as with the `solutions-architect` `source_type` fix.

## 1. Current state (2026-12-07)

| Area | State |
| --- | --- |
| Harness | `task evals:run` invoke → export → score → assert → learning event; per-run `RUN_DIR` with eval set snapshot |
| Authoring | `packages/evalkit` compiles `cases/` → gitignored `eval_set.json`; `evals:check` + spec tests |
| Evaluators | `tool_policy`, `tool_contract` (shared, unit-tested) |
| Suites | `solutions-architect` (3 cases + 1 draft); `sre-agent` (copied case, gap); `workflow-agent`, `research-agent`, `innovation-agent` (no cases) |
| Learning | `agent_learning` DB migrated, webhook key set; n8n workflow A imported **not published**; 5 runs pending resend |
| Knowledge | `kb_search` returns `No results.` for every query; `kb-mcp-read` OOMKills under concurrent sessions (fix in chart 4.1.0, not deployed) |
| Git | nothing from this work committed in `platform-agents` |

## 2. Sequencing

```mermaid
flowchart LR
  E01[E0.1 commit] --> E2x[E2 suites]
  E11[E1.1 publish workflow A] --> E12[E1.2 resend runs]
  E13[E1.3 Qdrant data] --> E32[E3.2 grounded_citations live]
  E14[E1.4 kb chart 4.1.0] --> E32
  E21[E2.1 workflow-agent] --> E33[E3.3 output_contract]
  E22[E2.2 sre-agent cases]
  E23[E2.3 innovation cases] --> E33
  E31[E3.1 SA prompt retries]
  E32 --> E41[E4.1 M1 outcome check]
  E12 --> E42[E4.2 M2 triage]
```

## E0 — Commit what exists

### WP-E0.1 Commit the eval work (agent) — done

Committed through `fc59536`.

- Logical commits: (1) uv workspace + `packages/evalkit` compiler/CLI/tests; (2) evaluators +
  suite configs, `sre-agent` `safety.py` removal; (3) case folders, `suite.yaml`, gitignored
  `eval_set.json` + `RUN_DIR` snapshot; (4) learning tasks (`resend`, secret helper, docs);
  (5) `docs/evaluations.md`, this plan.
- Leave unrelated working-tree changes (e.g. `innovation-agent` prompt, `research-agent` deletions)
  out unless the operator says otherwise.
- **Verify:** fresh clone → `uv sync && task evals:check && uv run pytest` green except the known
  `workflow-agent` skill tests (fixed in E2.1).
- **Rollback:** revert commits; nothing deployed.

## E1 — Unblock the cluster (operator)

### WP-E1.1 Publish n8n workflow A

- n8n UI → `agent-learning-capture` → credential `agent_learning_ingest` on **Verify and ingest** → Publish.
- **Verify:** `curl -X POST http://n8n.homelab.internal/webhook/agent-learning-capture` returns 400
  `malformed` (not 404).

### WP-E1.2 Resend pending runs

- `task learning:resend DRY_RUN=true` then `task learning:resend`.
- **Verify:** `recorded=0 resent=5 failed=0`; rows in `agent_learning.executions`; a second
  `task learning:resend` reports `recorded=5`.

### WP-E1.3 Restore knowledge data

- Check `GET /collections/knowledge` `points_count` (needs the Qdrant API key).
- If empty: re-run the vault sync into `knowledge`; fix `qdrant-snapshot` CronJob
  (`CreateContainerConfigError` on application since ~2026-11-29).
- **Verify:** `kb_search` via MCP for "Qdrant architecture" with `source_type: tree` returns `<chunk …>` hits.

### WP-E1.4 Deploy kb-mcp-read HTTP transport

- Publish knowledge chart 4.1.0 to `oci://ghcr.io/teaglebuilt/charts`; bump `knowledge-tree` to
  4.1.0 in `homelab/platform/ai/kubernetes/overlays/mlops/kustomization.yaml`;
  `task platform:ai:deploy CLUSTER=mlops`.
- **Verify (agent, read-only):** no agentgateway process in the pod; memory ~550–600Mi across
  several sessions; Service still targets 3000; `remotemcpserver kb-mcp-read` shows 2 tools; actual
  pod memory limit matches values.
- **Rollback:** pin 4.0.0 and redeploy.

## E2 — Every agent evaluable

### WP-E2.1 workflow-agent (agent) — code done, live run pending

Done 2026-12-19: chart renders; plugin is digest-pinned OCI (`plugin.oci`, placeholder in
`chart/ci/test-values.yaml`); MCP bindings fixed (`kagent-tool-server`, single-prefix firecrawl
names) and egress covers them; skills use the native n8n MCP tool names; skill tests fixed;
`cases/webhook-uppercase` with `tool_policy` + `tool_contract`; both `KNOWN_GAPS` entries removed.
Remaining: `task push-plugin PLUGIN=workflow-agent REGISTRY=ghcr.io/teaglebuilt`, set `plugin.oci`,
deploy, one scored live run. Each run leaves an unpublished `eval-webhook-uppercase` draft in n8n.


- Escape `{{include "builtin/…"}}` in `chart/templates/agent-template.yaml` so the chart renders.
- Align skill tool names with bindings (`n8n_create_workflow` → `create_workflow_from_code`,
  `n8n_validate_workflow` → `validate_workflow`, `get_workflow_sdk_reference` → `get_sdk_reference`).
- Fix `skills/build-workflow/tests/test_skill.py` expectations (`build-workflow` name, missing
  `examples/`), or the skill, whichever is wrong.
- Cases: a safe, disposable workflow build (webhook → set → respond) with `tool_contract` order
  `search_nodes` → `get_node_types` → `validate_workflow` → `create_workflow_from_code`;
  `tool_policy` with `approval` on `publish_workflow`/`execute_workflow` and deny on credential reads.
- **Verify:** chart renders; spec tests pass and `KNOWN_GAPS` loses both `workflow-agent` entries;
  one live `task evals:run AGENT=workflow-agent CASE=…` scored.

### WP-E2.2 sre-agent cases (agent, operator picks scenarios)

- Replace `cases/qdrant-architecture` with 2–3 diagnosis cases (e.g. crashlooping pod, missing
  metric, failing HTTPRoute) expecting read-only tools (`k8s_get_resources`, `k8s_get_events`,
  subagent hand-off).
- Seed scenarios in a disposable namespace when the case needs live state (operator applies).
- **Verify:** `KNOWN_GAPS` loses `sre-agent`; `tool_policy` passes on a live run.

### WP-E2.3 innovation-agent cases (agent) — started

Done 2026-12-19: `hvac-solution` case expects `transfer_to_agent` to the decomposer then the router
(subAgents are ADK sub-agents, not tools); subagent prompts hand control back to the orchestrator;
both `KNOWN_GAPS` entries removed. Remaining: push the plugin, a live run to confirm hand-back works
and the agent names ADK records, then E3.3 for the `<decomposition>` output.


- Cases for idea triage; decomposer output checked once E3.3 exists.
- **Verify:** `KNOWN_GAPS` loses both `innovation-agent` entries.

### WP-E2.4 research-agent (operator decision)

- Either build the agent (chart + prompt) or delete `evals/eval_config.yaml` and its gap entries.

## E3 — Evaluator depth

### WP-E3.1 solutions-architect retry rule (agent, operator approves wording)

- Prompt: retries and follow-up `kb_search` calls keep `k=8` and `source_type`.
- **Verify:** live run; `tool_contract` shows no `require_args` breaks.
- **Rollback:** revert prompt; redeploy chart.

### WP-E3.2 `grounded_citations` evaluator (agent)

- Cited `tree/…` paths, URLs, trace IDs and workflow IDs in the final response must appear in a
  tool result (`<chunk path=…>`, `<document path=…>`, `source_url`, GitHub/k8s outputs). When every
  retrieval returned `No results.`, the response must say so and cite nothing.
- Unit tests include the 2026-12-04 `zcZhbbWS` invented `tree/docs/qdrant/` citation.
- Wire into `solutions-architect` (and `sre-agent` for IDs).
- **Verify:** re-score saved traces (`task evals:offline`): `zcZhbbWS` fails; after E1.3 a live run
  with real hits passes.

### WP-E3.3 `output_contract` evaluator (agent)

- Final response validates against a JSON schema, starts with an allowed label, or contains
  required sections; config per suite.
- Uses: workflow-agent status labels (`ACTIVE_VERIFIED` requires a publish + successful execution
  in the trace), documentation agent receipt, innovation decomposer `<decomposition>` JSON.
- **Verify:** unit tests + one scored trace per use.

### WP-E3.4 `budget` evaluator (agent, after baselines exist)

- Tool-call count, identical repeated calls, tool error rate, tokens vs per-suite ceilings taken
  from recorded runs (needs E1.2 data).

## E4 — Improvement loop

### WP-E4.1 M1 independent outcome check (agent)

- First verifier: workflow-agent — import the generated workflow into a disposable n8n, run it,
  record `verification` with evidence URI. Needs E2.1.
- **Verify:** an event with `verification.status: passed|failed` and an `evidence_uri` lands in
  `agent_learning.feedback`.

### WP-E4.2 M2 triage, n8n workflow B (agent)

- Deterministic categories from `score.json` details (`tool_policy` violations, `tool_contract`
  missing/`require_args`, tool errors like `tool 'x' not found`) → `feedback.category`; human
  triage form for the rest.
- Test with three different failures: missing `source_type` (incorrect_tool_args), kb-mcp-read
  OOM (`tool_outage`), invented citation (`retrieval_gap`/`reasoning_gap`).

### WP-E4.4 Reporting and experiments (agent) — code done, deploy pending

Done 2026-12-20: migration `0004_reporting.sql` (`experiment_id`/`experiment_arm`/`trial` on
`executions`, views `scored_executions`, `revision_pass_rates`, `experiment_arms`,
`experiment_comparison`, grants to `agent_learning_reader`); optional `experiment` in the event
contract; `task evals:experiment`; homelab CNPG role, Grafana datasource `agent-learning` and
dashboard **Agent Learning**.

SOPS secret `pg-agent-learning-reader-secret` (`pg-agent-learning-reader.enc.yaml`, reflected to
`observability`) is in the postgres app. Operator: `task platform:data:deploy CLUSTER=application`; then `task learning:migrate` (the role must exist
first or 0004 skips the grants); deploy observability.
- **Verify:** dashboard loads with rows; one `evals:experiment` pair yields a non-`invalid` verdict.
- Next: `holdout` flag on cases (excluded from proposal context, separate verdict), outcome
  pass rate in `experiment_arms` once M1 feedback exists.

### WP-E4.3 ADR 0002 phase 3: redaction + offline fixtures (agent)

- `evalkit redact` (tool outputs, cluster listings, file contents, IDs), then committed
  `cases/*/fixtures/trace.otlp.json` and the `offline` pytest layer in CI.

### WP-E4.5 Prompt variants per case (agent)

Several user phrasings run against one case's expected tools, to measure robustness to wording.
Agent system-prompt versions are not case data: compare them with `evals:experiment` arms.

- `case.yaml` gains `prompts: [prompt.md, prompt-terse.md, ...]` (add to `CASE_KEYS`); mutually
  exclusive with `turns`. Each file compiles to its own EvalCase sharing the case's `tools`.
- Ids: `prompt.md` keeps the bare case id (run history stays aligned); others get
  `<case>--<suffix>` from the filename (`prompt-terse.md` → `--terse`).
- Reporting groups variants under the parent case (`k/n variants pass`); they are not
  independent cases and must not inflate n in `experiment_comparison`.
- Compiler tests: fan-out, id suffixes, `prompts`+`turns` rejected, missing/empty variant file.
- Seed 2–3 variants for `workflow-agent/webhook-uppercase`.
- Until this lands, `prompts:` in `webhook-uppercase/case.yaml` fails compile; remove it or
  land this first.

## 3. Deferred

- Fold `eval_config.yaml` into `suite.yaml` (evalkit generates both).
- Live runs from pytest with repeated trials and pass^k (ADR 0002 phase 5).
- LLM-judge rubrics from `skills/*/evals/evals.json` (ADR 0002 phase 4).

## 4. Open decisions (operator)

| # | Decision | Needed by |
| --- | --- | --- |
| 1 | Include unrelated working-tree changes in E0.1 commits? | E0.1 |
| 2 | SRE scenarios to seed, and where | E2.2 |
| 3 | Build or drop `research-agent` | E2.4 |
| 4 | Wording of the SA retry rule | E3.1 |
