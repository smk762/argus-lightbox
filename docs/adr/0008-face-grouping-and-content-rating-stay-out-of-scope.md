---
status: proposed
date: 2026-10-25
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [scope, suite]
---

# 0008. Face grouping and content rating stay out of scope; the gallery links to argus-cull

## Context and problem

A photo gallery invites features such as grouping by face and rating content. Other Argus repos own those concerns,
and building them here would duplicate a sibling (CLAUDE.md "Argus suite").

## Decision drivers

- Lightbox is the demo for argus-lens and only consumes lens and cortex output (CLAUDE.md "What this is").
- Check the suite map before building something a sibling may already do (CLAUDE.md "Argus suite").

## Considered options

1. **Leave them out and cross-link the sibling that owns them.** Chosen in `c03ec02`, which pointed at argus-curator.
   smk762/argus-lightbox#4 changed the link to argus-cull.

No other options are recorded.

## Decision

- Face grouping and content rating are out of scope by design. `SuiteLinks.tsx` links to argus-cull for them
  (smk762/argus-lightbox#4; CLAUDE.md "Conventions & gotchas").
- Training-dataset concerns stay in argus-curator and argus-forge (`c03ec02` CLAUDE.md).

## Consequences

- Good: no second implementation to keep in step with the repo that owns it.
- Bad: a visitor who wants those features has to leave the demo.

## When to revisit

If the owning sibling changes in the suite map. Not otherwise recorded.

## Sources

- Commit `c03ec02` and its CLAUDE.md "Conventions & gotchas".
- smk762/argus-lightbox#4, "docs: point the sidebar at argus-cull".
- CLAUDE.md "What this is", "Argus suite" and "Conventions & gotchas".
