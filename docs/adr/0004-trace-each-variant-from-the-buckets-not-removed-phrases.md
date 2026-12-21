---
status: accepted
date: 2026-10-25
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [captions, web]
---

# 0004. Trace each caption variant from the buckets, not from `removed_phrases`

## Context and problem

The "How it was built" view explains, for each variant, which fragments made it in and which were dropped (commit
`c03ec02`). Lens's `CaptionResult.removed_phrases` looks like the answer, but it lists anything removed from *any*
variant, so for a single variant it over-reports (`c03ec02` CLAUDE.md).

## Decision drivers

- A per-variant trace that says a phrase was dropped from a variant that kept it would be wrong (`c03ec02` CLAUDE.md).

## Considered options

1. **Trace each variant from lens's category buckets in `web/src/lib/explain.ts`.** Chosen in `c03ec02`.
2. **Read `CaptionResult.removed_phrases`.** Rejected: it over-reports for a single variant (`c03ec02` CLAUDE.md).

## Decision

The explain view never reads `CaptionResult.removed_phrases`. `web/src/lib/explain.ts` builds each variant's trace from
the buckets. `rules.test.ts` checks this (smk762/argus-lightbox#44; CLAUDE.md "Must never happen").

## Consequences

- Good: each variant's trace is accurate for that variant.
- Bad: the trace depends on lens's bucket metadata, which this repo re-derives by recomposing
  ([ADR-0003](0003-publish-the-recorded-caption-recomposition-only-explains.md)).

## When to revisit

If lens records removals per variant. Not otherwise recorded.

## Sources

- Commit `c03ec02` and its CLAUDE.md "Conventions & gotchas".
- smk762/argus-lightbox#44 (the check); CLAUDE.md "Must never happen".
