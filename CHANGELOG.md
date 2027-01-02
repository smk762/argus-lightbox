# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
`index.json` has its own contract version (currently `1.5`), documented in `bake/src/lightbox_bake/index.py`.

## [Unreleased]

### Fixed

- A folder bake where a photo can't be read and every caption fails leaves the published gallery as it was. It dropped the photos whose captions failed.
- `lightbox-bake folder --recaption` keeps a published photo whose new caption fails, or that `--limit` leaves out. It dropped the photo and deleted its images.
- The queue count is right when a photo can't be read. It could reach zero early, or go below it.
- With `CAPTION_CACHE_KEY` unset, a cached caption from another lens backend is captioned again, unless you chose its final caption.
- A caption file written by 0.1.0 is used by one `CAPTION_CACHE_KEY` only. Keys that differ in punctuation shared it.
- The container keeps serving when `LENS_URL` is not set, and the status page says so. It stopped, with the reason only in the log.
- The container also keeps serving when the photo folder is not mounted, and the status page says so.
- The Compose step that gives the cache volumes to uid 1000 no longer follows symlinks.

### Added

- CI fails on dead files, exports and dependencies in `web/` (`npm run knip`, smk762/argus-ci#245).

## [0.5.0] - 2026-12-28

### Changed

- **The gallery server checks the name it is opened by**, against DNS rebinding. `localhost` and any IP address work. **If you open the gallery by a domain name, such as a reverse proxy's, list it in `LIGHTBOX_TRUSTED_HOSTS`**, or every page answers 421. It no longer reads `X-Forwarded-Host`.
- `python -m lightbox_bake.serve` listens on `127.0.0.1` unless `--host` says otherwise. It listened on every interface. The Docker image is unchanged.
- The shared bar links to vramstoker, which was Iris (dh-shared 1.2.14).

- `compose.yaml` pins argus-lens **0.20.1** (was 0.20.0), and the fixture is baked with it.
- The bake's messages about a missing lens service token name `LENS_API_TOKEN` as well as `ARGUS_LENS_API_TOKEN`, since either one works.
- `make install` and CI install the argus-lens, argus-cortex and Pillow versions in `bake/constraints.txt`, the ones the committed fixture was baked with, so a new release no longer fails the fixture check on every open PR. A weekly workflow reports newer releases (#123).

### Fixed

- **A failed folder bake keeps the published gallery.** A start whose captions all failed, or with lens down, replaced it with an empty one. A photo that can't be read for a moment keeps its entry.
- A caption chosen in the gallery is kept when its photo is renamed.
- A file that vanishes while the gallery is being served answers 404. It dropped the connection.
- A `--lens-url` with no host, or with a query or fragment, is refused at the start.
- `lightbox-bake thumbs` keeps changes another bake wrote to `index.json` while it ran, and skips an entry with no thumbnail.

### Security

- The folder bake skips a link that leads out of the photo folder or to a hidden file.
- The bake follows a redirect from lens only on the same host and port, or from http to https on that host.
- `lightbox-bake thumbs` checks each photo's id and hash from `index.json` before it uses them as paths.
- cross-spawn 7.1.2 and minimatch 11.0.13 (build tooling only).
- The bake drops a photo's `source_url`, `author_url` or `license_url` when it isn't an absolute http(s) URL, so a `javascript:` or `data:` link in scraped metadata never reaches `index.json`. The gallery already refused to link to one.

## [0.4.0] - 2026-12-22

### Changed

- `compose.yaml` pins argus-lens **0.20.0** (was 0.19.1) and passes it settings under their new `ARGUS_LENS_*` names. The old names (`ARGUS_BACKEND`, `ARGUS_REFINE`, `ARGUS_REFINE_*`, `ARGUS_OPENAI_COMPAT_*`, `RAM_VOCAB_PACKS`, `WD14_MODEL_REPO`, `LENS_OCR_URL`, `LENS_POSE_URL`) still work in `.env` and the shell, and give the same cache key. **A `LENS_TAG` below 0.20.0 no longer works**: that lens doesn't read the new names, so it would run its own default backend. With a WD14 backend and `compose.gpu.yaml`, the tagger now runs on the GPU (#116, ADR-0017).
- `ARGUS_LENS_API_TOKEN` wins over the old `LENS_API_TOKEN` when both are set, as it does in lens 0.20. The bake read them the other way round, so two different values would have made lens refuse every caption (#116).
- **Upgrading a folder gallery that doesn't set `ARGUS_BACKEND` captions every photo again, once.** The default `CAPTION_CACHE_KEY` in `compose.yaml` said `ram` where lens ran `hybrid:ram+florence2`, so tags-only and hybrid captions could share a cache entry. It now names the hybrid default. Captions picked with "Use as final" before the upgrade are not carried over: they stay in the old cache files. To keep the old captions and choices, set `CAPTION_CACHE_KEY` in `.env` to the value the old file gave: `ram`, followed by any Ollama, ComfyUI, refine and OpenAI-compatible settings you use, in the order `compose.yaml` lists them (#102).

### Fixed

- A black-and-white photo no longer shows a false "differs from what this lens version would assemble" note, or `black` and `white` in the Explain and Compare tabs where lens used `monochrome`. The bake now keeps lens's `metadata.monochrome` as `caption.monochrome` and recomposes with it. That's `index.json` **1.4**, an additive change. In a folder gallery, photos captioned before this keep the old result until `RECAPTION=1` (#58).
- The Caption tab names the lens release that wrote the caption, where it named the one that baked the gallery. It comes from the tape's run settings, or from lens's `/health` in a folder gallery, and is stored as `caption.lens_version`: `index.json` **1.5**, an additive change. A caption with no recorded version says only "Captioned by argus-lens" (#115).
- The hosted demo's tape is baked again with both fixes. Explain, Compare and the filters change for its 11 black-and-white photos; no caption changed (#58).
- Switching `PHOTOS_DIR` and back keeps the captions picked with "Use as final". The bake no longer prunes a cache entry that holds one; `make purge` still clears everything. Only choices made from this version on are marked (#105).
- Picking a final caption while a folder is still being captioned can no longer lose an update to `index.json`: the bake now takes the same lock as the caption choice (#100).
- A caption that can't be written to the cache logs a warning and the bake goes on, where it stopped the whole bake. Cache files follow the umask (they were `0600`), and `index.json` and the cache are flushed to disk before they replace the old file (#100).
- The Metadata tab leaves out an EXIF value that is `null`, where it showed "null mm" or "ƒ/null" (#101).

### Added

- `/docs` links to lens's current docs in the [Argus handbook](https://docs.dragonhound.dev/packages/lens/). The section links stay at the lens version the gallery was baked with. Lens's docs are not imported into this site (ADR-0016, proposed; #21).

## [0.3.0] - 2026-12-21

### Added

- Bombadil explores the hosted demo's build in CI and checks its properties in every state (`web/bombadil/spec.ts`, `make bombadil`, #84). The job does not fail CI yet.
- A `v*` tag creates the GitHub Release, with the version's section of this file as its notes (`.github/workflows/release.yml`, #90).
- Component tests: a `*.test.tsx` file can run under jsdom with `@testing-library/react`, starting with the copy button (#88).
- The hosted demo serves `robots.txt` and `sitemap.xml`; the sitemap lists each page's canonical link.
- Property tests for the bake (#84), with [Hypothesis](https://hypothesis.readthedocs.io/) as a dev dependency: served paths, the multipart upload, the caption choice, facet promotion, EXIF, and a model-based test of the folder-mode index (`bake/tests/test_properties.py`, `test_index_model.py`). CI runs a fixed set of examples; a local run draws new ones, and `HYPOTHESIS_PROFILE=deep` runs thousands per test. INVARIANTS.md lists them.
- The folder bake sends lens's service token (argus-cortex ADR-0012, smk762/argus-lens#242) as `Authorization: Bearer` on `POST /caption`. It reads `LENS_API_TOKEN`, then `ARGUS_LENS_API_TOKEN`, through argus-cortex's `peers.peer_auth_headers`, which keeps the token back over plain `http://` to a host that is neither loopback nor in `ARGUS_PLAIN_HTTP_KEY_HOSTS`, and never sends it on a redirect. That needs argus-cortex 0.20, which argus-lens 0.19.0 pins. The bake stops before uploading when lens's `/health` says a token is required and it has none. A 401 or 503 from lens now names `ARGUS_LENS_API_TOKEN`. The bake may import `argus_cortex.peers` as well as the blob store (ADR-0015, proposed; it would supersede ADR-0009).
- `compose.yaml` passes `ARGUS_LENS_API_TOKEN` and `LENS_API_TOKEN` to lens and to the lightbox container, sets `ARGUS_PLAIN_HTTP_KEY_HOSTS=lens:8100` for the lightbox container (with any value of your own appended), and mounts the suite settings directory into the lightbox container too, so a token in `/etc/argus/suite.env` reaches both. `.env.example`, the README and `docs/cli.md` describe them.

- `compose.yaml` labels the lens container for the suite directory (smk762/argus-cortex#212): `argus.peer: lens`, `argus.service: argus-lens`, `argus.health: /health` and `argus.port: "8100"`, with `ARGUS_PEER=lens` in its environment. argus-iris's node agents read the labels; nothing else does, so a host without iris is unaffected. The lightbox container is the UI and carries none.
- The lens container mounts the suite settings directory, `/etc/argus:/etc/argus:ro`, with `group_add: ["8120"]` (argus-cortex 0.17, ADR-0009, smk762/argus-cortex#243), so lens reads `/etc/argus/suite.env`. `compose.gpu.yaml` inherits both. A host without the directory still starts. It also passes `LENS_OCR_URL`, `ARGUS_OCR_URL`, `LENS_POSE_URL` and `ARGUS_PUPPET_URL` through; blank values fall through to the file (#59).
- The Caption tab's "Captioned by" line names the tag and prose models and the prompt preset lens recorded, for example "tags by … (ram), prose by qwen3-vl:8b-instruct (openai-compat) with the "straightforward" prompt preset". The bake carries lens 0.17's `metadata.backends` (smk762/argus-lens#188) into each photo as `caption.backends`, keeping only lens's five fields. That's `index.json` **1.3**, an additive change. A caption from an older lens shows only the backend name, as before. Closes item 3 of #21.
- `OLLAMA_URL` and `COMFYUI_URL` fall back to the suite-wide `ARGUS_OLLAMA_URL` and `ARGUS_COMFYUI_URL` (smk762/argus-cortex#209). `ARGUS_OLLAMA_URL` adds the same `qwen3-8b` suffix to the caption cache key. `docker/lens-backend.sh` treats `off` or `none` as unset (#59).
- The hosted demo's deploy sends each production page to IndexNow once the site serves it.

### Changed

- **Python 3.12 is the bake's floor** (was 3.11), and the image runs on Python 3.13 (was 3.12). CI tests both, and ruff targets `py312` (#89).
- CI calls argus-ci at its `v1.4.0` release (`suite-rules`, `suite-check`, `pages-deploy`), pinned by commit SHA instead of the moving `@v1` tag; Dependabot proposes later releases as PRs. The suite-rules baseline tracks pre-existing hits (`agent-instruction-owners`, `data-path-join`, `dockerfile-user-copy`, and `cortex-util-copy` for `folder.file_sha256`, since the bake's cortex comes through argus-lens below 0.21, before `argus_cortex.hashing.sha256_file`).
- **Security:** `compose.yaml` publishes the gallery and lens on `127.0.0.1` only (were every interface). The gallery serves the whole photo folder without a login, and before lens 0.19.1, lens's `POST /caption` was unauthenticated and spent whatever provider keys are set (and still spends them for anyone holding the token). `LIGHTBOX_BIND=0.0.0.0` and `LENS_BIND=0.0.0.0` restore the old exposure; the lightbox container still reaches lens as `http://lens:8100` on the compose network either way, and `docker/lens-backend.sh` keeps `--host 0.0.0.0` inside the container for that.
- The caption cache key also covers `ARGUS_REFINE_BASE_URL`, `ARGUS_REFINE_MODEL`, `ARGUS_REFINE_VARIANTS`, `ARGUS_REFINE_IMAGE`, `ARGUS_OPENAI_COMPAT_MODEL` and `ARGUS_OPENAI_COMPAT_PROMPT`, so changing the rewriter or the prose model re-captions instead of reusing the old caption. Unset, they leave the key (and existing caches) as they were.
- CI's `dh-shared` job checks the vendored shared layer against the manifest committed in `web/vendor/dh/`, so its result depends only on the commit. The comparison with dragonhound.dev's live manifest still runs, but no longer fails the job.
- `rules.test.ts` catches more raw colours (named colours in quotes, `hwb()`/`lab()`/`lch()`/`color()`/`color-mix()`, Tailwind palette classes like `text-white`), stray hex on the same line as the `--dh-accent` override, and font sizes set through `var()`, `clamp()`, `calc()` or a unit it can't size. It found the Metadata tab's "Download .txt" button using `text-white` on the accent; that's `text-on-accent` now.
- **Breaking: captioning a folder needs a lens service token.** `compose.yaml` pins argus-lens **0.19.1** (was 0.10.0), which refuses every `POST` without `ARGUS_LENS_API_TOKEN`. **Upgrading:** set it in `.env` or `/etc/argus/suite.env` before `docker compose up` (#79). The bake requires argus-lens 0.19.0 or later. The lens image runs as uid 1000, so `lightbox-cache-owner` now gives it the `lens-models` volume too. The lens container reports argus-cortex's health contract, so the suite directory lists it as on contract, and records which models made each caption. `LENS_TAG` still overrides the pin. Captions cached by the older lens are kept until the cache key changes or `RECAPTION=1` is set.
- The lens help links follow lens 0.16.0's docs split (smk762/argus-lens#171): from 0.16.0 on, "Features and backends", "Command-line interface", "Refinement" and "XMP sidecars and Immich" link to `docs/backends.md`, `docs/usage.md#cli`, `docs/refinement.md` and `docs/immich.md`, because those README anchors are gone. A gallery baked with an older lens keeps its README links.
- The lightbox container in `compose.yaml` is marked `# nosemgrep: service-peer-label` (the gallery UI, not a suite peer), so argus-ci's `service-peer-label` rule passes.
- The hosted demo's 205 photos are re-captioned with argus-lens **0.17.0** (was 0.11.0): RAM++ tags, `qwen3-vl:8b-instruct` prose with the `straightforward` preset, and the identity caption refined by `qwen3:8b`. Each caption records those models, so the Caption tab's "Captioned by" line names them. Recomposition agrees with every recorded caption (no `explain.drift`). Ten photos have new ids, because their source files were fetched again and their bytes changed, so old links to those photos no longer open them. The README now describes this run; it had described an earlier development build and prompt (#58).
- **Security:** the lightbox image runs as `lightbox` (uid 1000), not root. A one-shot `lightbox-cache-owner` service in `compose.yaml` hands a cache volume an older, root-run image wrote over to that user, and `make purge` runs it first (ADR-0013).
- The hosted demo's production now deploys from `v*` release tags, not from a branch push. Each `dev` commit that passes CI deploys to staging (https://dev.argus-lightbox.pages.dev, `noindex`).
- The hosted demo's family strip adds **Proof** and **Iris** (dh-shared 1.2.11).

### Fixed

- On the hosted demo, "Use as final" in the Caption tab is disabled. It posted to a server a static site doesn't have.
- A selected filter stays listed in the sidebar when its group is collapsed and it ranks below the first eight terms.
- The gallery server answers 404 to a request path it cannot look up (a `%00` in it, a name longer than the filesystem allows, a host `urlsplit` refuses). The request used to end without a response and with a traceback in the log.
- The gallery server resolves a path until it stops changing before checking that it is inside the served directory.
- A caption holding a character UTF-8 cannot carry (half an emoji from a cut-off reply) is written to `index.json` and the caption cache as its JSON escape. It used to stop the folder bake, and a caption choice on that gallery.
- The shutter label comes from the recorded exposure itself: 1/32000 s showed no label and 1/12800 s showed `1/8000s`. An exposure too short to have a label is published without one.
- Unclassified tags are compared with the facet lists as lower-case words joined by single underscores, so a doubled, leading or non-breaking space no longer makes a listed tag look like a new one, and one tag spelled two ways is one facet.
- Caption cache files are written through a temp file of their own (was a fixed `<file>.json.tmp`), so two writers of one photo can't interleave in the same temp file, and a failed write leaves no temp file behind.
- A lens response that breaks off mid-way (`http.client.IncompleteRead`, a malformed status line) is reported as a lens error and the photo is skipped, instead of aborting the folder bake.
- `docker/lens-backend.sh` starts lens with `--host 0.0.0.0`. Lens binds `127.0.0.1` by default from 0.12 on, so with any lens after 0.11 neither the lightbox container nor the published port could reach it.
- The hosted demo's CSP allows the Cloudflare Web Analytics script, which browsers had been dropping, so page views are recorded.
- A protocol-relative `NEXT_PUBLIC_DATA_URL` (`//host/path`) is treated as another origin, by the build and by the CSP.
- **Security:** the post-build steps run when the checkout path holds a space, `#`, non-ASCII characters or a symlink. They were skipped with exit 0, so a build shipped with no CSP, Trusted Types policy or `_headers`.
- The folder bake refuses a lens URL that is not `http(s)`, including by redirect, and `folder --limit` below 1 is a usage error.
- A non-finite EXIF number (a zero denominator) no longer reaches `index.json` as `NaN` or crashes the bake, and a zero focal length, aperture or ISO is left out.
- The bake writes the new index before it prunes renditions, so a failed write leaves the old index with every file it names.

## [0.2.0] - 2026-11-19

### Added

- README links this UI's row in the suite's [What to run for which UI](https://docs.dragonhound.dev/setup/which-services/#lightbox) matrix.
- `index.json` 1.1 adds an optional `caption_params`: the run settings recorded with every caption (prose model, prompt preset, refine model), written only when all photos agree. `/docs` shows them under the lens version.
- `index.json` 1.2 adds an optional per-photo `thumbs`: the grid thumbnail at 240 and 360 px wide as well as the 480 px one, narrowest first. The grid serves them with `srcset` and `sizes` matched to the column layout, so a phone downloads about a third of the thumbnail bytes it did. `lightbox-bake thumbs` adds them to an existing bake without re-captioning; the demo tape and the fixture were updated that way.

### Changed

- The footer's map-demo link is now **Atlas** (https://atlas.dragonhound.dev/), was "Atlas Realms" on realms.dragonhound.dev. The painted-map demo moved there; realms.dragonhound.dev is kept for the Realms minigame.
- The hosted demo is re-captioned with argus-lens 0.11.0 using lens's `straightforward` prose prompt preset, not lens's default (`detailed`). The default wrote mood adjectives and "this is a … photograph" openers into the zero-shot captions and doubled the prose length (smk762/argus-lens#104).
- The bake needs argus-lens 0.14.0 or later (was 0.11.0), and the synthetic fixture is re-baked with it. Lens 0.14's assembly keeps some setting and lighting tags that 0.13 dropped (a "sunset" in the beach scene's caption, for example). The hosted demo tape is unchanged.
- Caption-cache files for a profile (`CAPTION_CACHE_KEY` set, as Compose does) are now named `<sha256>.<key>-<hash>.json`, with the key cut to 40 safe characters plus 16 hex of its sha256, so keys that read the same stay apart. 0.1.0's `<sha256>.<key>.json` files are still read, so upgrading does not re-caption the folder.

### Fixed

- Choosing a caption no longer fails with 403 when the folder server sits behind a reverse proxy that rewrites `Host`. A `Sec-Fetch-Site` header now decides the same-origin check on its own. Without it, `Origin` is compared with `Host` or `X-Forwarded-Host`.
- A shared link with a facet group named `constructor` or `__proto__` (`?f=constructor:y`) no longer stops the grid from rendering.
- In a tape bake, a photo whose first record failed no longer keeps its old entry when a later record with the same bytes renders. The fresh render replaces it.
- `lightbox-bake tape --limit -1` is a usage error, not a traceback.
- `lightbox-bake fixture --check` ignores lens's random `training` variants only under `caption_variants`, and `generated_at` only at the top level, so a real difference elsewhere is no longer missed.

### Security

- Next.js 16.2.4 → 16.4.6, with `eslint-config-next` to match, vitest 4.1.11 → 4.1.12, and the lockfile's transitive packages updated (postcss, sharp, js-yaml, brace-expansion, minimatch, browserslist, zod and others). This clears all 56 open Dependabot alerts, 5 of them critical, and `npm audit` reports none.

## [0.1.0] - 2026-11-13

The first release: the standalone demo for argus-lens.

### Added

- **Gallery navigated by lens's structured captions.** Faceted filtering by lens's category buckets: terms within a category are OR'd and categories are AND'd. There are also headcount and camera facets, free-text search over every caption and the raw output, and all state in the URL.
  - Ordinary tags that miss the hint list still become facets: known gaps go under their category, the rest under `detail`. Rating, sexual and minor-related tags are never added.
  - The facet lists are loaded from JSON (`FACET_LISTS_JSON`).
  - Facet groups in the sidebar can be collapsed, and the choice is remembered per group.
- **Photo detail dialog:**
  - **Caption tab:** the final caption and every variant, with copy buttons and a token count that warns when a caption is over the target backend's budget.
  - **How it was built tab:** raw tags and prose, dropped meta tags, the category buckets, a per-variant trace, compaction notes and headcount evidence.
  - **Compare tab:** the same raw output assembled tags-only, prose-only and hybrid.
  - **Metadata tab:** EXIF (never GPS), provenance and licence, and the `.txt` and XMP sidecar downloads.
  - Swipe or use the arrow keys to move between photos. The grid thumbnail morphs into the detail image with a View Transition.
- **The grid and detail view show the zero-shot caption by default.** `NEXT_PUBLIC_DEFAULT_CAPTION` names another variant, or `final` for lens's own pick. This changes the display only.
- **Word cloud** of caption words or tags, over the current filter or the whole set, with a CSV histogram export.
- **`/docs` page and in-context lens help.**
  - `/docs` shows the lens version the gallery was baked with and links to PyPI, the source at that version, and lens's docs sections.
  - Each detail tab links to the matching lens section.
  - The Caption tab says which lens version, backend and refine model captioned the photo, taken from the recorded caption.
- **The bake (`lightbox-bake`):**
  - `fixture`: 12 synthetic scenes, captioned by lens's real assembly and committed as `web/public/data/`.
  - `tape`: the recorded pipeline run, read from the cortex lineage and blob stores.
  - `folder`: captions a photo directory through a lens server, with a sha256 caption cache.
  - `purge`.
  - Every bake re-runs lens's assembly on the raw output to explain it. The recorded caption stays what's shown, and a disagreement sets `explain.drift`. A rewrite lens checked and kept is recorded as `caption.refine` and is not counted as drift.
  - Quarry's licence and attribution are mapped onto provenance.
- **Your own photos with Docker Compose.**
  - `docker compose up --build` serves a gallery of `~/Pictures`, or `PHOTOS_DIR`, captioned by argus-lens 0.10.0 (`LENS_TAG` overrides). The gallery is published while captions are still being written.
  - Captioning is hybrid: RAM++ tags plus Florence prose, or an Ollama or ComfyUI vision model. With `OLLAMA_URL` set, captions are also refined. `compose.gpu.yaml` adds an NVIDIA GPU.
  - `CAPTION_CACHE_KEY` keeps each caption profile's cache apart. `make purge` starts over.
- **Choosing the final caption** in folder mode, for one photo or in bulk. It rewrites `index.json`, the XMP sidecar and the caption cache through `POST /api/caption-choice` on the folder server, and is refused while captions are queued.
- **Hosted demo** (`make pages`, Cloudflare Pages on every push to `main`). It holds 205 openly licensed photos captioned by argus-lens, with a demo banner, OG/Twitter metadata and a styled 404 page.
- **Security and privacy:**
  - GPS is never emitted, and renditions are re-encoded so no source metadata survives.
  - The static export gets a strict hash-based CSP with Trusted Types (`web/scripts/csp.mjs`).
  - `_headers` adds HSTS, frame, referrer and permissions policies.
  - External links open in a new tab without an opener or referrer.
- **Accessibility:** contrast, link underlines, target sizes, tab semantics, a skip link and reduced motion.
- **Docs:** README, `docs/cli.md` (every subcommand and flag, and running without Docker), and the Argus suite map in `CLAUDE.md`.
- **CI** on `dev` and `main`: ruff, pytest, eslint, tsc, vitest, the build, and the suite check.

[Unreleased]: https://github.com/smk762/argus-lightbox/compare/v0.5.0...dev
[0.5.0]: https://github.com/smk762/argus-lightbox/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/smk762/argus-lightbox/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/smk762/argus-lightbox/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/smk762/argus-lightbox/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/smk762/argus-lightbox/releases/tag/v0.1.0
