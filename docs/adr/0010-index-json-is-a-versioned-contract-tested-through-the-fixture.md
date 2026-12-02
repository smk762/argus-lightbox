---
status: proposed
date: 2026-10-25
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [contract, testing]
---

# 0010. `index.json` is a versioned contract, and the committed fixture tests both sides of it

## Context and problem

The bake (Python) and the web app (TypeScript) meet at `index.json`
([ADR-0001](0001-a-static-export-that-filters-client-side.md)). The two halves are written in different languages and
change separately, so the shape can drift between them, and an older web build can meet a newer index (commit
`c03ec02`).

## Decision drivers

- The app must run and be tested without the tape (`c03ec02`: "Committed synthetic fixture ... so the app runs and is
  tested without the tape").
- The committed fixture went stale once: it had been baked with lens 0.7.0 while CI installed 0.13.0
  (smk762/argus-lightbox#44).

## Considered options

1. **A version field with minor and major semantics, a committed fixture that the web tests read, and a check that the
   fixture is what the bake writes.** Chosen in `c03ec02`; the check was added in smk762/argus-lightbox#44.

No other options are recorded.

## Decision

- The shape is documented at the top of `bake/src/lightbox_bake/index.py` and mirrored in `web/src/lib/types.ts`;
  change both together (`c03ec02`).
- `version` is `major.minor`. An additive change bumps the minor and a breaking one the major. `checkIndex()` refuses
  a major it doesn't know (`c03ec02`).
- `web/public/data/` is a committed bake of the synthetic fixture, and the web tests read it.
  `lightbox-bake fixture --check` (CI and `make check`) fails when it differs from what the bake writes. It ignores
  `generated_at` and lens's randomised `training` variants (smk762/argus-lightbox#44, smk762/argus-lightbox#47).

## Consequences

- Good: a bake change that the web doesn't handle fails the web tests through the fixture.
- Bad: nothing diffs the two type definitions, so a field added on one side only is caught only if the fixture
  exercises it (CLAUDE.md "Must never happen").
- Bad: lens and Pillow aren't pinned exactly, so a new release fails the fixture check, even on unrelated PRs, until
  someone runs `make fixture` (smk762/argus-lightbox#44).

## When to revisit

Not recorded.

## Sources

- Commit `c03ec02` and its CLAUDE.md "Conventions & gotchas".
- smk762/argus-lightbox#44 (the fixture check and the stale fixture); smk762/argus-lightbox#47 (what the check
  ignores).
- CLAUDE.md "Must never happen".
