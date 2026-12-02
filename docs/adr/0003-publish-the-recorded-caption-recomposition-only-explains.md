---
status: proposed
date: 2026-10-25
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [captions, bake]
---

# 0003. Publish the recorded caption; recomposition only explains it

## Context and problem

The bake re-runs lens's assembly on each photo's raw tags and prose to build the explain and compare views (commit
`c03ec02`). That recomposition can disagree with the caption lens recorded: lens may have changed since, and from lens
0.10 a checked LLM rewrite changes `final_caption` after assembly (smk762/argus-lightbox#8). The gallery has to decide
which one it shows.

## Decision drivers

- The demo shows what lens actually produced, not what the current assembly would produce (`c03ec02` CLAUDE.md, "The
  recorded caption is the truth; recomposition is only explanation").
- From lens 0.10 an accepted rewrite would otherwise be reported as drift (commit `747f6d6`).

## Considered options

1. **Publish the recorded caption, and flag a disagreement as `explain.drift`.** Chosen in `c03ec02`.

No other options are recorded.

## Decision

- `caption` in `index.json` is the recorded caption. It is never overwritten with recomposed output; when
  recomposition disagrees, the bake sets `explain.drift` (`c03ec02`). `test_rules::test_the_recorded_caption_is_published_even_when_recomposition_disagrees`
  checks this (smk762/argus-lightbox#44).
- A rewrite lens checked is recorded as `caption.refine` and is not drift. Drift means the current assembly disagrees
  with the recorded caption (smk762/argus-lightbox#8; CLAUDE.md "Conventions & gotchas").
- The only change to a recorded caption is a person's choice in folder mode
  ([ADR-0002](0002-the-only-write-promotes-a-variant-lens-already-wrote.md)).

## Consequences

- Good: the gallery is a faithful record of a lens run, and drift is visible instead of hidden.
- Bad: a gallery baked long ago keeps its old captions until it is captioned again (smk762/argus-lightbox#58).

## When to revisit

Not recorded.

## Sources

- Commit `c03ec02` and its CLAUDE.md "Conventions & gotchas".
- smk762/argus-lightbox#8, "Pin argus-lens 0.10 and keep checked rewrites out of drift" (commit `747f6d6`).
- smk762/argus-lightbox#44 (the check); smk762/argus-lightbox#58 (re-captioning the hosted tape).
- CLAUDE.md "Must never happen".
