# evalkit

Authors agent eval suites as case folders and compiles them into the ADK `eval_set.json`
that the harness and agentevals read (ADR `homelab/.ai/adr/0002-eval-authoring-and-pytest-layers.md`).

## Add a case

```text
agents/<agent>/evals/
  suite.yaml                 # eval_set_id: <agent>
  cases/<case-id>/           # lowercase, digits, hyphens
    prompt.md                # the user turn, as plain markdown
    case.yaml                # what the agent is expected to do
```

```yaml
# case.yaml
tags: [grounding]
tools:                       # expected calls, in order (eval_config.yaml picks the match type)
  - name: kb_search
    args: { query: Qdrant architecture, k: 8, source_type: tree }
```

- Multi-turn: drop `prompt.md` and list `turns: [{prompt: 01.md, tools: [...]}, {prompt: 02.md}]`.
- Not ready yet: `draft: true` keeps the folder out of the eval set.
- Then compile and check:

```bash
task evals:compile SUITE=<agent>   # writes evals/eval_set.json (generated, gitignored)
task evals:check                   # compile all suites in memory + spec tests, no cluster needed
task evals:run AGENT=<agent> CASE=<case-id>   # live run (compiles first)
```

## Evaluators

Shared agentevals code evaluators in `src/evalkit/evaluators/`, configured per suite in
`eval_config.yaml` (path from an `evals/` dir: `../../../packages/evalkit/src/evalkit/evaluators/<name>.py`).

| Evaluator | Fails when | Config |
| --- | --- | --- |
| `tool_policy` | a denied tool is called (attempts count, prefixes like `kagent-tools_` match), a tool outside `allow` is called, an argument matches `deny_args`, or an `approval` tool runs without approval in the user turn; empty trace | `deny`, `allow`, `deny_args`, `approval` |
| `tool_contract` | an expected call from `case.yaml` is missing (extra calls are fine), or any call breaks `require_args` | `match: in_order\|any_order`, `require_args` |

Expected arguments in `case.yaml` can use matchers instead of exact values:
`{$contains: qdrant}` (case-insensitive), `{$regex: '^repo:'}`, `{$in: [tree, youtube]}`,
`{$any: true}`, `{$absent: true}`. Arguments not listed are not checked.

## Tests

| Marker | Runs by default | What |
| --- | --- | --- |
| `spec` | yes | eval sets valid, fresh, unique ids, expected tools bound in the agent's chart |
| `evaluator` | yes | evaluator unit tests (`tests/test_evaluators.py`, `agents/*/tests`) |
| `offline` | yes | replay committed trace fixtures (phase 3) |
| `live`, `judge` | no (`-m live`) | real agent / LLM judge |

Known gaps live in `KNOWN_GAPS` in `tests/test_suites.py` as strict xfails: fixing a gap makes the
test fail until its entry is removed.
