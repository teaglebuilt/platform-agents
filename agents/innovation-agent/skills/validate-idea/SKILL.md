---
name: validate-idea
description: Validate whether an idea already exists, who the competitors are, and whether the demand signal is real — before committing time to build it. Handles software/SaaS/OSS, hardware/IoT, and service-business ideas via per-kind procedures. Emits a structured verdict (build / buy / differentiate / abandon) that /invent can consume as optional Phase 0. Use when the user says "validate this idea", "does X already exist", "who else is doing this", or before starting any /invent run for a product (vs. personal) context.
---

# Validate Idea — Existence, Competition, and Demand Check

User-invoked skill. Determines whether an idea is worth building by checking three independent signals: **does it exist already**, **who competes in the space**, and **is there real demand**. Returns a structured verdict the user (or `/invent`) can act on.

This skill is read-only — it does web research and emits a verdict. It does not write code, does not mint agents, and does not modify the agent registry. Safe to run early and often.

## Input

A free-text idea statement from the user, optionally with `kind:` hint:
- `kind: software` — apps, SaaS, libraries, dev tools, OSS
- `kind: hardware` — physical products, IoT, PCBs, mechanical
- `kind: service` — agencies, marketplaces, productized services, local businesses
- `kind: mixed` — software + hardware (e.g., IoT product with a companion app)
- (omitted) — infer kind first using the rules in step 1 below

## Procedure

### Step 1 — Infer or confirm `kind`

If the user did not specify `kind:`, classify the idea by these signals:
- Words like "app", "SaaS", "library", "CLI", "API", "dashboard" → `software`
- Words like "device", "sensor", "PCB", "enclosure", "wearable", a physical thing → `hardware`
- Words like "agency", "consulting", "marketplace", "platform connecting X to Y", local geography → `service`
- Both physical thing *and* software interface → `mixed`

If ambiguous, ask the user before continuing. Misclassifying routes you to the wrong validation procedure and produces a confident-wrong verdict.

### Step 2 — Dispatch to the per-kind procedure

Read the relevant section of `references/procedures.md`:
- `software` → "Software / SaaS / OSS validation"
- `hardware` → "Hardware / IoT validation"
- `service` → "Service business validation"
- `mixed` → run *both* software and hardware procedures, merge findings

Each procedure prescribes which tool surfaces to search (web, GitHub, ProductHunt, Octopart, Reddit, etc.) and what evidence to collect.

### Step 3 — Compose the verdict

Synthesize findings into the verdict shape defined in `references/verdict-schema.md`. The verdict has four possible values:

| Verdict | When to emit |
|---|---|
| `exists_mature` | A dominant solution exists, has real users, and covers the deliverables. Recommend buying. |
| `exists_weak` | Solutions exist but have material gaps (UX, pricing, coverage, recency). Recommend differentiating. |
| `gap_confirmed` | No serious solution found across all checked surfaces; demand signal present. Proceed. |
| `unclear` | Insufficient evidence to call it. Surface what was checked, what's still unknown, and what the user could do to close the gap. |

**Bias toward `unclear` over false-confidence.** If you searched two surfaces and found nothing, that's not `gap_confirmed` — it's `unclear`. State which surfaces you actually checked.

### Step 4 — Output

Emit the verdict as both:
1. **A markdown summary for the user** — executive verdict, top 3 competitors (if any), demand signal strength, build/buy recommendation, suggested next actions.
2. **A JSON block** wrapped in `<validation>...</validation>` tags, conforming to `references/verdict-schema.md`. This is what `/invent` reads if called as Phase 0.

## Composes with existing skills

Don't re-implement what's already there. Delegate when applicable:

- the `/skills/invent/references/pain-points.md` method (via `firecrawl_search`) — for Reddit/forum demand signal (Step 2 demand check)
- `search_repositories` / `search_code` — for OSS competitor scan (Step 2 software procedure)
- `/skills/invent/references/market-gap.md` — *output* of this skill can feed into `/skills/invent/references/market-gap.md` for positioning, not the other way around
- `firecrawl_search` / `firecrawl_scrape` — for ProductHunt, app stores, commercial competitor pages

## Hard rules

- **Cite every claim.** If you say "X exists", include the URL. If you say "no one is doing this", list the surfaces you actually checked. Unverifiable claims poison the verdict.
- **Negative results are not proof.** Absence of evidence on 2 surfaces means `unclear`, not `gap_confirmed`. Push back on the user's hope.
- **Recency matters.** A 2018 product launched once and abandoned ≠ active competition. Note last-update / last-release dates.
- **Don't grade your own homework.** If you're being called as `/invent` Phase 0, your job is honest verdict, not making the user feel good about proceeding.

## When NOT to use this skill

- The user has already validated and just wants to design → go straight to `/invent`.
- The user is building for personal use only (homelab, hobby) and existence is irrelevant.
- The user wants ideation, not validation → use `/skills/invent/references/market-gap.md` or a product-ideation agent.
