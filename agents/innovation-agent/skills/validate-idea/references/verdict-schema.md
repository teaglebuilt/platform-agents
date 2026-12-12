# Validation Verdict Schema

The structured output of `/validate-idea`. Emitted inside `<validation>...</validation>` tags so the `/invent` orchestrator (or any other consumer) can extract it deterministically.

## Schema

```json
{
  "idea_summary": "one sentence restating the idea",
  "kind_inferred": "software | hardware | service | mixed",
  "verdict": "exists_mature | exists_weak | gap_confirmed | unclear",
  "confidence": "high | medium | low",
  "surfaces_checked": [
    "google-web-search",
    "producthunt",
    "github-via-search_repositories",
    "reddit-via-pain-points",
    "amazon",
    "kickstarter"
  ],
  "competitors": [
    {
      "name": "Acme Widget",
      "url": "https://...",
      "kind": "commercial | oss | maker-project | crowdfunding",
      "strength": "high | medium | low",
      "last_activity": "2025-11 | unknown",
      "differentiator": "one line",
      "gaps": ["concrete shortcomings — feeds /invent differentiation hooks"]
    }
  ],
  "demand_signal": {
    "strength": "strong | weak | absent",
    "evidence": [
      {"source": "reddit.com/r/...", "url": "...", "summary": "..."}
    ]
  },
  "build_vs_buy": {
    "recommendation": "build | buy | differentiate | abandon | gather-more-info",
    "rationale": "1–3 sentences, citing the competitors and demand signal above"
  },
  "differentiation_hooks": [
    "if recommendation is 'differentiate' or 'build', specific gaps to target"
  ],
  "open_questions": [
    "what you couldn't determine, and what the user could do to resolve it"
  ]
}
```

## Field rules

- **`surfaces_checked`**: required, non-empty. If you skipped a relevant surface, that's an `open_question` to surface to the user.
- **`competitors[]`**: empty array is meaningful — pair it with high-confidence verdict `gap_confirmed`, or low-confidence verdict `unclear`.
- **`confidence`**: tied to how many surfaces returned consistent evidence. 1 surface = `low`, 2 = `medium`, 3+ = `high`.
- **`build_vs_buy.recommendation`**:
  - `buy` when `verdict == exists_mature`
  - `differentiate` when `verdict == exists_weak` and `differentiation_hooks` is non-empty
  - `build` when `verdict == gap_confirmed` with `demand_signal.strength` in `{strong, weak}` (absent demand → `gather-more-info`, not `build`)
  - `abandon` when `verdict == exists_mature` and the user's stated motivation is "build a business" — don't recommend cloning
  - `gather-more-info` when `verdict == unclear` or demand is absent

## How `/invent` consumes this

When `/invent` is invoked with `--validate-first` or similar opt-in flag, it runs `/validate-idea` first, parses the `<validation>` block, and:

| Verdict + recommendation | `/invent` behavior |
|---|---|
| `exists_mature` + `buy` | Skip design entirely. Present competitors and stop. |
| `exists_mature` + `abandon` | Same — present and stop. |
| `exists_weak` + `differentiate` | Proceed to decomposer, pass `differentiation_hooks` as additional constraints. |
| `gap_confirmed` + `build` | Proceed normally. |
| `unclear` + `gather-more-info` | Surface `open_questions` to user, do not proceed without explicit override. |
