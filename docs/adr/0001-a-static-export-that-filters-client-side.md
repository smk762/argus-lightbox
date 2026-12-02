---
status: accepted
date: 2026-10-25
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [architecture, web]
---

# 0001. Ship the gallery as a static export that filters client-side from one baked index

## Context and problem

Lightbox is the standalone demo for argus-lens: a photo gallery navigated by lens's structured captions (commit
`c03ec02`, CLAUDE.md "What this is"). Its data is a recorded pipeline run, a synthetic fixture or, later, a captioned
photo folder (smk762/argus-lightbox#1). The page needs filtering, search and per-photo detail, and it has to be
hostable as a public demo (smk762/argus-lightbox#14).

## Decision drivers

- The hosted demo is served from Cloudflare Pages (smk762/argus-lightbox#14, smk762/argus-lightbox#57).
- This repo only consumes lens and cortex output, and is neither part of argus-studio nor a pip package (CLAUDE.md
  "What this is").

## Considered options

1. **A Python bake that writes `index.json` and renditions, plus a Next.js static export that does all filtering and
   rendering in the browser.** Chosen in `c03ec02`.

No other options are recorded.

## Decision

- `bake/` (`lightbox_bake`) reads a source and writes `web/public/data/`: `index.json`, `images/`, `thumbs/` and
  `xmp/` (`c03ec02`).
- `web/` is a Next.js static export that loads `index.json` and filters, searches and renders client-side, with all
  state in the URL. It has no Next server and no API routes (`c03ec02`, CLAUDE.md "What this is").
- The one write path is folder mode's server, not Next ([ADR-0002](0002-the-only-write-promotes-a-variant-lens-already-wrote.md)).

## Consequences

- Good: any static host can serve the result, and `NEXT_PUBLIC_DATA_URL` lets the data live on another origin (README
  "Deploying").
- Good: the bake and the web meet at one documented file, so the committed fixture can test both
  ([ADR-0010](0010-index-json-is-a-versioned-contract-tested-through-the-fixture.md)).
- Bad: the browser downloads the whole index. For the hosted demo this cost was cut by prerendering and splitting the
  index ([ADR-0012](0012-prerender-and-split-the-index-only-for-the-hosted-demo.md)).

## When to revisit

Not recorded.

## Sources

- Commit `c03ec02`, "feat: argus-lightbox, a static gallery navigated by argus-lens captions", and its CLAUDE.md.
- smk762/argus-lightbox#1 (folder galleries), smk762/argus-lightbox#14 (hosted demo on Cloudflare Pages),
  smk762/argus-lightbox#57 (deploy by the suite standard).
- CLAUDE.md "What this is"; README "Deploying".
