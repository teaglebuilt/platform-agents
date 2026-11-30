---
name: mint-expert
description: Generate a new domain-expert subagent file from a domain spec, validate the frontmatter, and append to the agent registry. Used by /invent Phase 3 when capability-router reports missing domains. Side-effecting — writes to ~/.claude/agents/ and the invent registry.
disable-model-invocation: true
model: opus
---

# Mint Expert — Dynamic Subagent Generator

Generate persistent, reusable domain-expert subagents on demand. Each minted agent should look hand-authored: focused expertise, explicit decision frameworks, clear output contracts. Sloppy mints poison the registry permanently — quality over speed.

## Input contract

A domain spec, typically forwarded from `capability-router.missing[]`:

```json
{
  "domain": "pcb-design",
  "rationale": "no agent covers schematic capture or layout",
  "suggested_agent_name": "pcb-designer",
  "context_from_decomposer": {
    "why_needed": "...",
    "deliverables": ["schematic", "BOM", "layout files"]
  }
}
```

## Procedure

### 1. Draft the agent spec

Use `templates/expert-agent.md` as the skeleton. Fill in:
- **name**: kebab-case, no `-agent` suffix (matches recent convention)
- **description**: trigger phrase + when to use + when NOT to use, in one tight paragraph
- **tools**: minimal viable set (default `Read, Grep, Glob, WebSearch, WebFetch` for research-heavy experts; add `Write, Edit, Bash` only if the expert *produces* artifacts)
- **model**: `sonnet` for narrow specialists, `opus` for cross-cutting/synthesis roles
- **Background section**: what credentials/training this expert simulates
- **Decision frameworks**: 3–5 concrete heuristics the expert applies
- **Output contract**: structured shape the expert returns (markdown sections or JSON schema)
- **Anti-patterns**: what this expert must NOT do (prevents scope creep into other agents)

### 2. Show the user the proposed spec

Print the full frontmatter + body to the conversation. **Wait for explicit approval** before writing the file. The user owns the registry.

### 3. Write the file

Path: `~/.claude/agents/<name>.md`. If the file already exists, abort — minting must not silently overwrite.

### 4. Validate

Run `scripts/validate-agent.sh ~/.claude/agents/<name>.md`. On any validation error, delete the file and report to the orchestrator. Do not persist a broken agent.

### 5. Update the registry

Append a new row to `~/.claude/skills/invent/references/agent-registry.md` under the agent table:

```
| <name>.md | <domain>, <aliases> | <synonyms> | minted YYYY-MM-DD | <one-line note> |
```

If the domain appears in the registry's "Coverage gaps" section, remove it from there.

## Output contract

Return a JSON summary to the orchestrator:

```json
{
  "agent_name": "pcb-designer",
  "agent_file": "/Users/teaglebuilt/.claude/agents/pcb-designer.md",
  "validation": "passed",
  "registry_updated": true,
  "approved_by_user": true
}
```

## Hard rules

- **No silent overwrites.** If an agent file exists at the target path, stop and ask the user.
- **No skipping validation.** A failing agent is worse than no agent.
- **One mint at a time per invocation.** Batch minting hides quality problems. The orchestrator calls this skill in a loop, one domain per call.
- **Templates are scaffolding, not output.** Tailor every section to the domain — boilerplate experts are useless.
