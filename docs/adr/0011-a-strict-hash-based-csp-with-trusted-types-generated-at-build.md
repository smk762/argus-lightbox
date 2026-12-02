---
status: proposed
date: 2026-11-12
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [security, web]
---

# 0011. Generate a strict hash-based CSP with Trusted Types at build time

## Context and problem

The gallery renders text that came from models and from photo metadata, and is published as a static site
([ADR-0001](0001-a-static-export-that-filters-client-side.md)). A static host can't add per-request nonces, and Next's
export emits inline scripts, so a usable Content-Security-Policy has to allow exactly those scripts and nothing else
(smk762/argus-lightbox#12).

## Decision drivers

- The Modern Web Guidance adoption asked for a strict CSP (smk762/argus-lightbox#10, smk762/argus-lightbox#12).
- A `<meta>` policy can't set `frame-ancestors` and the other response headers (commit `8e56ea3`).

## Considered options

1. **A post-build script that hashes Next's inline scripts into a per-page `<meta>` policy, enforces Trusted Types,
   and writes the remaining headers to `out/_headers`.** Chosen in smk762/argus-lightbox#12 (commit `8e56ea3`).

No other options are recorded.

## Decision

- `npm run build` runs `web/scripts/csp.mjs`. Each page gets a `<meta>` policy with the sha256 of each inline script
  Next emitted, `'self'` for everything else, and `NEXT_PUBLIC_DATA_URL`'s origin for `connect-src` and `img-src`
  (commit `8e56ea3`).
- Trusted Types are enforced. One `default` policy accepts only same-origin `/_next/static/**.js` URLs, because
  Turbopack's chunk loader assigns strings to `script.src` (CLAUDE.md "Conventions & gotchas").
- `out/_headers` carries what a `<meta>` can't: `frame-ancestors`, `X-Frame-Options`, `nosniff`, `Referrer-Policy` and
  `Permissions-Policy` (commit `8e56ea3`).
- No inline `<script>` or `<style>`, `dangerouslySetInnerHTML` or `next/script` (ESLint), and no inline `style`
  attribute in exported HTML (`csp.mjs` fails the build) (smk762/argus-lightbox#44).
- The only third-party origin is Cloudflare's Web Analytics script in the hosted demo's `script-src`, because
  Cloudflare injects that beacon at the edge (smk762/argus-lightbox#50). `csp.test.ts` checks the allowed origins.

## Consequences

- Good: a script injected through a caption or metadata won't run.
- Bad: per-photo colours can't be inline styles; they are set through the CSSOM after hydration, and facet hues come
  from `data-group` rules in `globals.css` (smk762/argus-lightbox#26).
- Bad: a new third-party origin means changing `csp.mjs` and its test. Other hosts have to send the `_headers` values
  themselves (README).

## When to revisit

Not recorded.

## Sources

- smk762/argus-lightbox#10, smk762/argus-lightbox#12 (commit `8e56ea3`).
- smk762/argus-lightbox#26 (no inline styles in prerendered markup); smk762/argus-lightbox#44 (the checks);
  smk762/argus-lightbox#50 (Cloudflare Web Analytics).
- CLAUDE.md "Must never happen" and "Conventions & gotchas"; README.
