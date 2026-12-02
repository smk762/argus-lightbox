---
status: proposed
date: 2026-11-14
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [performance, web]
---

# 0012. Prerender and split the index only for the hosted demo

## Context and problem

The hosted demo loaded the whole 205-photo `index.json` before showing anything. Lighthouse measured mobile
Performance at 60, an LCP of 5.7 s and a CLS of up to 0.70 (smk762/argus-lightbox#26). A folder gallery, on the other
hand, rewrites `index.json` while it captions, so its pages can't bake that data into HTML (smk762/argus-lightbox#26).

## Decision drivers

- The hosted demo's load metrics (smk762/argus-lightbox#26, before and after table).
- A folder gallery must keep reading the live index (smk762/argus-lightbox#26).

## Considered options

1. **Behind `LIGHTBOX_PRERENDER=1`, bake the first page into the HTML and split the index into a list and per-photo
   details. Without it, read `index.json` at runtime.** Chosen in smk762/argus-lightbox#26.

No other options are recorded.

## Decision

- `make pages` sets `LIGHTBOX_PRERENDER=1`. The home page bakes the first 48 thumbnails, the counts and the lens
  version into the HTML, and `/docs` bakes the lens version and caption settings (smk762/argus-lightbox#26).
- `web/scripts/split-index.mjs` writes `list.json` (the index without each photo's `explain` and `compare`) and
  `detail/<id>.json`, fetched when a photo opens or is about to. `index.json` is untouched and is still the contract
  (smk762/argus-lightbox#26).
- Without the switch (`make build`, the Docker image), pages read `index.json` at runtime (smk762/argus-lightbox#26).
- Per-photo colours are set through the CSSOM after hydration, never in the HTML, because of the CSP
  ([ADR-0011](0011-a-strict-hash-based-csp-with-trusted-types-generated-at-build.md)).

## Consequences

- Good: mobile Performance went from 60 to 86 and CLS to 0 on the home page (smk762/argus-lightbox#26).
- Bad: two load paths to keep working. The runtime path was checked by hand against the fixture
  (smk762/argus-lightbox#26).

## When to revisit

Not recorded.

## Sources

- smk762/argus-lightbox#26, "perf(web): prerender the first gallery page; live demo links; phone controls".
- CLAUDE.md "Layout" and "Conventions & gotchas" ("Prerender").
