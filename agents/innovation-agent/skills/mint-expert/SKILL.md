---
name: mint-expert
description: Generate a new domain-expert file from a domain spec, validate it, show it to the user, and open a pull request that adds it to the innovation-agent experts directory. Used by invent Phase 3 when capability-router reports missing domains. Side-effecting — writes to GitHub, every write needs the operator's approval.
---

# Mint Expert — Dynamic Expert Generator

Generate persistent, reusable domain experts on demand. Each minted expert should look hand-authored: focused expertise, explicit decision frameworks, clear output contracts. Sloppy mints poison the registry permanently — quality over speed.

An expert is one file, `<expertsPath>/<name>.md`, in the registry repository named in your system prompt. The chart renders every file in that directory as an AgentTemplate, binds it to the orchestrator as a subagent, and lists it in the capability-router's registry. Merging the PR is what makes the expert exist.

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

### 1. Check it does not exist

Call `get_file_contents` on `<expertsPath>/<name>.md` in the registry repo. If it exists, abort — minting must not silently overwrite. Also call `search_code` for the domain slug in `<expertsPath>` and look for an open PR that already adds the same expert; if one exists, reuse its spec instead of minting a duplicate.

### 2. Draft the expert spec

Use `templates/expert-agent.md` as the skeleton. Fill in:
- **name**: kebab-case, no `-agent` or `-expert` suffix (the chart appends `-expert` to the AgentTemplate name)
- **description**: trigger phrase + when to use + when NOT to use, in one tight paragraph (at least 80 characters). The orchestrator sees this as the subagent description.
- **domains**: normalized domain slugs the router matches against; include the requested domain
- **aliases**: synonyms
- **origin**: `minted-by-invent (YYYY-MM-DD)`
- **Background section**: what credentials/training this expert simulates
- **Decision frameworks**: 3–5 concrete heuristics the expert applies
- **Output contract**: structured shape the expert returns (markdown sections or JSON schema)
- **Anti-patterns**: what this expert must NOT do (prevents scope creep into other experts)

Experts get research tools only (`firecrawl_search`, `firecrawl_scrape`, `kb_search`, `kb_get_document`, `resolve-library-id`, `query-docs`). Do not write a spec that depends on any other tool.

### 3. Validate

Check the draft against every rule in `scripts/validate-agent.sh` (run it if you can execute scripts; otherwise apply the rules yourself): required frontmatter keys `name`, `description`, `domains`, `origin`; name matches the filename and is kebab-case; description at least 80 characters; no unfilled `{{...}}` placeholders; sections `## Background`, `## Decision frameworks`, `## Output contract`, `## Anti-patterns` present. On any failure, fix the draft or stop. Do not open a PR for a broken expert.

### 4. Show the user the proposed spec

Print the full file to the conversation. The user owns the registry. If they ask for changes, revise and validate again.

### 5. Open the pull request

With the registry repo and base branch from your system prompt:
1. `create_branch` named `mint/<name>` from the base branch.
2. `push_files` with the single file `<expertsPath>/<name>.md`.
3. `create_pull_request` titled `mint expert: <name>`, body: the domain, the rationale from the router, and the invention problem that needed it.

Each call asks the operator for approval. A rejected call means the user declined the mint: stop and report it, do not retry with a different branch.

## Output contract

Return a JSON summary to the orchestrator:

```json
{
  "agent_name": "pcb-designer",
  "expert_file": "agents/innovation-agent/chart/experts/pcb-designer.md",
  "validation": "passed",
  "pull_request": "https://github.com/<owner>/<repo>/pull/<n>",
  "approved_by_user": true,
  "spec": "<the full file, for domain-expert in Phase 4>"
}
```

## Hard rules

- **No silent overwrites.** If the expert file exists, stop and ask the user.
- **No skipping validation.** A failing expert is worse than no expert.
- **One mint at a time per invocation.** Batch minting hides quality problems. The orchestrator runs this skill in a loop, one domain per run, one PR per expert.
- **Templates are scaffolding, not output.** Tailor every section to the domain — boilerplate experts are useless.
