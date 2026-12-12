---
name: invent
description: Decompose a novel invention problem into expertise domains, route each domain to an existing expert subagent or mint a new one, then synthesize the outputs into a unified design. Use when the user says "invent", "design a system that...", "build a thing that...", or presents a problem that spans multiple specialist domains.
---

# Invent — Multi-Agent Invention Orchestrator

Workflow for inventing solutions to novel cross-domain problems (hardware + firmware + mechanical + regulatory, etc.). Side-effecting: may open a pull request that mints a new persistent expert. Run it for every invention request you receive; the user reached you on purpose.

## The phases

### Phase 0 (optional) — Validate

If the user asks to validate ("--validate", "does this exist", "is there a market") or the problem statement implies commercial intent ("a product that...", "build a business around...", "sell..."), load your `validate-idea` skill, run it yourself, and parse the `<validation>` block from its output. Branch on the verdict:

| Verdict | Action |
|---|---|
| `exists_mature` | Stop. Present competitors and a "buy not build" recommendation. Do not run decomposition unless the user explicitly overrides. |
| `exists_weak` | Continue to Phase 1, but pass `differentiation_hooks` from the verdict as additional constraints to the decomposer. |
| `gap_confirmed` | Continue normally. |
| `unclear` | Surface `open_questions` to the user. Wait for explicit "proceed anyway" before continuing. |

Skip Phase 0 entirely for personal/homelab/learning contexts where existence is irrelevant — the user should make this call, not the orchestrator.

### Phase 1 — Decompose

Call the `solution-decomposer` subagent with the user's raw problem (plus `differentiation_hooks` from Phase 0, if any). It returns a JSON DAG:

```json
{
  "problem_summary": "...",
  "domains": [
    {
      "name": "iot-firmware",
      "why_needed": "device needs MQTT pub/sub over WiFi",
      "depends_on": ["pcb-design"],
      "deliverables": ["firmware spec", "BOM of compute requirements"]
    }
  ],
  "open_questions": ["..."]
}
```

If `open_questions` is non-empty, surface them to the user and end your turn. Do not guess answers — missing constraints corrupt every downstream agent. Resume from Phase 1 with the answers on the next turn.

### Phase 2 — Route

Call the `capability-router` subagent with the decomposer's `domains` array as JSON. It compares each domain against the expert registry rendered into its prompt (the same experts listed in your system prompt). Returns:

```json
{
  "matched":   [{"domain": "iot-firmware", "agent": "iot-expert"}],
  "missing":   [{"domain": "pcb-design",   "rationale": "no agent covers schematic capture / footprint design"}]
}
```

### Phase 3 — Mint (only if missing > 0)

For each missing domain, follow the `mint-expert` skill with the domain spec. It drafts `<name>.md` from the template, validates it, shows it to the user, and opens a pull request adding it to the experts directory. The minted expert is not callable by name until that PR merges and the chart redeploys, so in Phase 4 run it through `domain-expert` with the spec inline.

**Stop and confirm with the user before minting more than 2 new agents in one cycle.** Three+ missing domains usually means the decomposition is too granular — push back instead of generating a swarm of thin agents.

### Phase 4 — Dispatch and synthesize

Walk the DAG in topological order:
- Independent domains: call their experts **in parallel** — several subagent calls in one step.
- Dependent domains: wait for upstream outputs, pass them verbatim as context to downstream experts.
- Every expert call carries: the problem summary, its domain entry (why_needed, deliverables), upstream outputs it depends on, and the user's constraints.
- Matched experts: call by name. Minted-this-run experts: call `domain-expert` with `<expert_spec>` (the full approved file) and `<task>`.

After all experts return, do the synthesis yourself:
1. Lists every cross-agent assumption (voltage, protocol, units, timing).
2. Flags conflicts explicitly — do not silently reconcile.
3. Produces a unified design doc with a `conflicts:` section the user must resolve before iteration 2.

## Hard rules

- **Never mint an expert the user hasn't been shown the spec for.** Print the full proposed file; the approval prompt on the GitHub write tools is the sign-off.
- **Persist nothing on failure.** If validation fails or the user rejects the spec, open no PR.
- **Registry is source of truth.** The experts directory in the chart is the registry; the router's table is rendered from it. Never mint an expert whose name or domains already appear there.
- **Synthesis is where this fails.** Budget half your reasoning on conflict detection, not on dispatching.

## When NOT to use this skill

- Single-domain problems (call the relevant expert directly and skip decomposition).
- Problems where the user already knows the architecture and wants implementation help: say so and suggest the software-engineer agent.
- Research questions with no design output: say so and suggest the solutions-architect agent.

## References

- `references/pain-points.md`, `references/market-gap.md`, `references/market-expand.md`: market methods `validate-idea` and synthesis can apply when the problem is commercial.
