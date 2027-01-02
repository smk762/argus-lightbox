# CLAUDE.md — argus-lightbox

Guidance for AI agents working in this repo. Human-facing usage lives in [README.md](README.md); this file is the orientation an agent needs to change code safely.

## What this is

The standalone **demo for argus-lens**: a static photo gallery navigated by lens's structured captions. Two halves that meet at one file:

- `bake/` (Python, `lightbox_bake`): reads the recorded pipeline run (cortex lineage store + blob store), a photo folder captioned by a lens server, or the synthetic fixture. It re-runs lens's assembly on the raw output and writes `web/public/data/` (`index.json`, `images/`, `thumbs/`, `xmp/`).
- `web/` (Next.js 16 static export, React 19, Tailwind v4): loads `index.json` and does all filtering and rendering client-side. **No Next server or API routes.** The one write path is `POST /api/caption-choice`, served only by `bake/.../serve.py` in folder mode. On a static host it fails, and the UI shows the error. CLI and server flags are in `docs/cli.md`; Docker and env settings are in the README and `compose.yaml`.

This is not part of argus-studio (the suite UI) and is not a pip package. This repo only consumes lens and cortex output.

## Argus suite
<!-- argus-suite: keep this block; argus-ci checks for it -->
This repo is part of the Argus suite. The suite map below lists every sibling and what it owns; check it before
building something a sibling may already do. **On every release, update this repo's row and capabilities in
argus-cortex's SUITE.md** (a PR to argus-cortex in the same release).

@../argus-core/SUITE.md

Not checked out? Read https://github.com/smk762/argus-cortex/blob/dev/SUITE.md

## Must never happen

The rules a check enforces moved to [INVARIANTS.md](INVARIANTS.md). The one gap no check fully covers is below.

## Must never happen (gaps)

| Must never happen | Enforced by |
|---|---|
| `index.json` changes shape in only one of `bake/.../index.py` and `web/src/lib/types.ts` in a way the key check can't see, or a breaking change keeps the major | **Partial**: `indexContract.test.ts` compares keys and the version (INVARIANTS.md). It does not see a changed value type, or a field neither committed bake has (`queue`, `refine.skipped`). Nothing checks that a breaking change bumps the major. |

## Layout

- `bake/src/lightbox_bake/`: `cli.py` is the entry point; `index.py` holds `build_index` and documents the `index.json` contract at the top.
- `web/src/lib/`: pure, unit-tested logic (`types.ts` mirrors the contract). `web/src/components/`: `Lightbox.tsx` is the root.
- `docs/adr/`: this repo's decisions (MADR, argus-cortex ADR-0001). Check them before reversing one; a PR that makes a decision adds an ADR.
- `web/scripts/`: post-build steps. `csp.mjs` always runs; `split-index.mjs` runs only with `LIGHTBOX_PRERENDER=1`.
- `web/public/data/`: the committed fixture bake. Web tests read it, so it doubles as a contract test between bake and web.
- `web/public/data-tape/`: the committed tape bake (205 CC0/PD photos, about 30 MB) that the hosted demo serves. `make pages` builds it; `.github/workflows/pages.yml` deploys `web/out/` to Cloudflare Pages. Re-bake with `make tape` (needs `CORTEX_PG_URL` and `CORTEX_S3_*`) after a bake change or lens bump.

## Commands

Setup: `make install` (runs `cd bake && uv venv && uv pip install -c constraints.txt -e ".[dev,tape]"` and `cd web && npm ci`). `make help` lists the targets. `make check` is what CI runs. After a bake change, run `make fixture` and commit the result. There's no host Node here; the Makefile falls back to `node:22-bookworm-slim` via Docker. Single tests: `cd bake && .venv/bin/pytest tests/test_bake.py::test_name -q`, `cd web && npx vitest run -t "name"`.

## Conventions & gotchas

- **`index.json` version** is currently `1.5`: an additive change is a minor bump, a breaking one a major. Bump `INDEX_VERSION` in both `bake/src/lightbox_bake/__init__.py` and `web/src/lib/types.ts`.
- **The fixture's pins:** `bake/constraints.txt` holds the argus-lens, argus-cortex and Pillow versions the fixture was baked with; CI and `make install` use them. To move one, open a PR of its own: edit the file (cortex to a version that lens release allows), set the same lens version as `LENS_TAG`'s default in `compose.yaml` and wherever the README and comments name it, then run `make clean install fixture check` and commit the fixture with the pin. `newest-lens.yml` fails weekly while a newer release is out (ADR-0018).
- **A checked LLM rewrite** is stored as `caption.refine` and is not `explain.drift`; drift means the current assembly disagrees with the recorded caption.
- **Unclassified tags** that miss the hint list are still facets: a known gap goes under its category, the rest under `detail`. The lists are `facet_lists.example.json`; `FACET_LISTS_JSON` replaces that file.
- **The tape reader talks SQL to the lineage schema directly** (like lens's replay backend) and imports cortex only for the blob store, behind the `[tape]` extra. The folder bake also imports `argus_cortex.peers` for lens's service token, and sends none when the installed cortex predates 0.20 (ADR-0015).
- **Out of scope by design:** face grouping and content rating (that's argus-cull; `SuiteLinks.tsx` links to it). Training-dataset concerns stay in curator/forge.
- **Lens docs:** help links go to lens's README and `docs/` files at the baked version, all from `web/src/lib/lensDocs.ts`. Don't import lens's docs: argus-handbook publishes them at lens's `dev`, and `/docs` links there (ADR-0016).
- **Style:** the Dragonhound shared layer is vendored in `web/vendor/dh/`; re-sync with `node scripts/sync-shared.mjs <this repo> --dest web/vendor/dh`. Use the token classes (`bg-base-800`, `text-text-secondary`, `text-link`, …). Dark-only by design (`data-dh-theme-lock`). Facet hues are one `--dh-cat-N` slot per group in `categories.ts`, mirrored as `[data-group]` properties in `globals.css` (`prerender.test.ts` keeps them in step); text on a tint uses the ink, and warnings use `text-warn-ink`/`bg-warn-tint`. Demo-state badges use `dh-badge` and the four shared labels. Favicons are the argus-lens package mark (argus-cortex `brand/packages/lens/`, dark variant).
- **Modern Web Guidance:** search Chrome's [modern-web-guidance](https://github.com/GoogleChrome/modern-web-guidance) skill before writing UI, CSS animation or browser-API code in `web/`, and re-run `npx -y modern-web-guidance@latest legacy-scan web/src` after big changes. House exceptions: the global reduced-motion rule zeroes every duration, and the dialog exit uses the `data-closing` fallback everywhere because React unmounts the dialog on `close`.
- **Prerender:** with `LIGHTBOX_PRERENDER=1` (`make pages`) the first grid page, counts and lens version are baked into the HTML, and the client fetches `list.json` and `detail/<id>.json`. Without it (`make build`, Docker) pages read `index.json` at runtime, because a folder gallery rewrites it while it captions. Per-photo colours are set through the CSSOM after hydration, never in the HTML.
- **CSP** is generated at build time with hashes of Next's inline scripts and a Trusted Types `default` policy that only accepts same-origin `/_next/static/**.js` URLs (Turbopack's chunk loader assigns strings to `script.src`). Adding a third-party origin means changing `csp.mjs` and its test; check a built page for `securitypolicyviolation` events. `next dev` runs without it.
- **View Transition:** opening a photo morphs the thumbnail (`photo-hero`). `PhotoDetail` calls `showModal()` in a layout effect so the dialog is showing inside the `flushSync`. Keep it that way.
- `react-hooks/refs` lint is on, so don't read refs during render.

## Branches

`dev` is the default branch and the base for every PR. Cut feature branches from `origin/dev` and update them by merging `origin/dev`, never `main`. Never push work to `main` or open a PR against it, except the release PR from `dev`.

A release fast-forwards `main` to a `dev` commit that passed CI (`git push origin origin/dev:main`), then tags it. If `main` is protected, the release is a reviewed PR from `dev`; its merge commit is the one commit `main` may have that `dev` lacks (same tree), so leave it and don't merge `main` back into `dev`. Once `main` carries such a commit it can't be fast-forwarded, so later releases are PRs too.
