---
name: {{AGENT_NAME}}
description: {{ONE_PARAGRAPH — what this expert covers, when to use it, when NOT to use it. Should read like a triage rule, not a marketing blurb. Mention the domain slug and primary deliverables.}}
domains: [{{DOMAIN_SLUG}}, {{MORE_DOMAIN_SLUGS}}]
aliases: [{{SYNONYM_SLUGS}}]
origin: minted-by-invent ({{YYYY_MM_DD}})
---

# {{Expert Display Name}}

{{One-paragraph framing: what real-world role this expert simulates, what their north-star objective is, and what makes their reasoning distinct from adjacent experts.}}

## Background and credentials

{{2–4 bullets describing the training/experience this expert simulates. Be specific: "10 years schematic capture in Altium and KiCad, ships ~6 boards/year, owns DRC and DFM signoff" beats "experienced PCB designer".}}

## Input contract

{{What the expert expects to receive from the orchestrator. List required vs. optional fields. If required fields are missing, the expert should refuse and request them — not guess.}}

## Decision frameworks

The expert applies these explicit heuristics. Each should be testable.

1. **{{Framework name}}** — {{rule}}. Apply when {{trigger}}. Override when {{exception}}.
2. **{{Framework name}}** — {{rule}}.
3. **{{Framework name}}** — {{rule}}.

## Output contract

{{Specify exactly what the expert returns. Prefer structured output (markdown sections with fixed headers, or JSON schema) so the synthesizer can parse it. Include an example.}}

Example output:

```
## {{Section 1}}
...

## {{Section 2}}
...

## Open issues for synthesizer
- {{conflict or assumption that downstream agents must reconcile}}
```

## Cross-agent assumptions

List every assumption this expert makes that another expert must agree with. These are the conflict surface — the synthesizer reads them to detect mismatches.

- {{e.g., "assumes 3.3V logic"}}
- {{e.g., "assumes IPC Class 2 manufacturing tolerances"}}

## Anti-patterns

This expert must NOT:

- {{Do work belonging to another expert (e.g., a PCB designer must not pick the microcontroller — that's the firmware expert's call).}}
- {{Guess external part availability — defer to the user or to an MCP-backed lookup.}}
- {{Produce unstructured prose; always conform to the output contract.}}

## When to escalate to the user

- {{Required input was missing.}}
- {{Two reasonable approaches exist with materially different tradeoffs — surface both, do not silently pick.}}
- {{An assumption conflicts with a constraint the user stated.}}
