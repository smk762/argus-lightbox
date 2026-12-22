---
status: proposed
date: 2026-12-22
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [docs, web, suite]
---

# 0016. Link lens's docs at the baked version and in the handbook; don't import them

## Context and problem

#16 asked for lens's docs to be imported into `/docs` at lens's `dev` HEAD, with a sync record, a `make check` gate and
a scheduled drift job. #21 deferred that until argus-studio had an importer to copy.

Studio's importer (smk762/argus-studio#170) was closed as not planned, because package docs live in argus-handbook. The
handbook imports lens's README and `docs/` from `dev`, behind an opsec gate, and re-imports them daily. An importer here
would publish a second copy of the same pages.

## Decision drivers

- Each package's README and `docs/` reach the public through argus-handbook (argus-cortex ADR-0008).
- This gallery shows captions made by one lens release. Help next to a caption should describe that release, while the
  handbook describes lens's `dev`.
- An import would need its own copy of the transforms and the opsec gate (#21, item 1).

## Considered options

1. **Link out: help links at the baked version on GitHub, plus one link to the handbook for current docs.** Chosen.
2. **Import lens's docs at `dev` HEAD (#16).** Rejected: a second public copy and a second opsec gate to maintain.

## Decision

- Help links come from `web/src/lib/lensDocs.ts` and point to lens's repo at the baked version. `lensDocs.test.ts`
  checks that for both committed bakes.
- `/docs` also links to https://docs.dragonhound.dev/packages/lens/ for lens as it is now.
- There is no docs record, so there is no sync gate or drift job. The links are computed from `lens_version` in
  `index.json`, so they can't disagree with the bake.

## Consequences

- Good: one public copy of lens's docs, and nothing here to keep in step with it.
- Bad: a reader leaves the site to read lens's docs, which #16 wanted to avoid.
- Bad: nothing here flags that the hosted tape's captions are older than lens's latest release.

## When to revisit

If the handbook stops publishing lens's docs, or starts publishing them per release.

## Sources

- #16; #21; smk762/argus-studio#169 (checklist entry for #170); argus-cortex ADR-0008; argus-handbook README, "How a
  package's docs get here".
