# Argus Lightbox

<!-- Live demo: https://lightbox.dragonhound.dev -->

A photo gallery you navigate by **structured captions**. Every photo is captioned by [argus-lens](https://github.com/smk762/argus-lens). Instead of one flat string, lens produces category-bucketed captions (identity, wardrobe, pose, setting, lighting, action), and Lightbox turns those buckets into filters. You can pick "red dress" under *Wardrobe* and "sunset" under *Lighting*, open a photo, and see how lens assembled its caption from the raw model output.

It's the standalone demo for argus-lens. The full pipeline UI is [Argus Studio](https://github.com/smk762/argus-studio).

![Filtering by lighting](docs/images/gallery-filtered.png)

| How a caption was built | Same raw output, assembled three ways |
|---|---|
| ![Explain tab](docs/images/detail-explain.png) | ![Compare tab](docs/images/detail-compare.png) |

## What it shows

- **Faceted filtering from lens's category buckets.** The filters aren't keyword matches. They're the tag fragments lens classified into each category. Terms within a category widen the results (OR), and categories narrow them (AND). A photo card shows which of its terms matched. There's also a headcount facet (lens's subject estimate) and a camera facet from EXIF.
- **Free-text search** across the final caption, every variant, and the raw model output.
- **The caption and its variants:** one per category, plus the `training` (identity-suppressed), `training_prose` and `zeroshot` variants, with copy buttons, a token count against the target backend's budget, and the active filters highlighted.
- **Choosing the final caption** (folder mode only; see [below](#choosing-the-final-caption)): make any variant the recorded final caption for one photo or a selection.
- **How it was built.** Raw tags and prose, which tags were dropped as meta noise (`1girl`, `solo`), how fragments were classified, and which ones each variant kept or trimmed, plus lens's own compaction notes and headcount evidence.
- **Compare.** The same raw output assembled tags-only, prose-only and hybrid. No model is re-run, which shows that the value is in the assembly, not the model.
- **Metadata and sidecars.** EXIF (camera, lens, exposure; **never GPS**), provenance and licence, and the two sidecars lens writes: the `.txt` caption trainers read, and an XMP file (keywords + description) for Lightroom, digiKam and Immich.
- **Word cloud.** The most frequent caption words or tags, counted over the current filter or the whole set, with an **Export histogram** button that saves the counts as CSV. Its state is in the URL too (`cloud=1`, `words=tags`, `scope=source`).
- **Lens docs.** A `/docs` page names the lens version the gallery was captioned with and links to lens's docs at that version: the release tag, or the commit for a dev build. The detail tabs say which lens version, backend and refine model captioned each photo, taken from the recorded caption, and link to the matching lens section.

Face grouping and content rating are left out. They are the curator demo, [argus-cull](https://github.com/smk762/argus-cull). This gallery only links there.

## How it works

```
cortex lineage store ──▶ bake/ (Python) ──▶ web/public/data/ ──▶ web/ (Next.js static export)
  recorded captions        re-run lens assembly    index.json            static; no API on a plain host
  + image blobs            on the raw output (CPU) images/ thumbs/ xmp/
```

The exported site is **static**: the hosted demo and `make build` need nothing but a file server. The one exception is [folder mode](#a-folder-of-your-own-photos), where a small Python server (`lightbox_bake.serve`) serves the same export and adds one write endpoint, `POST /api/caption-choice`, for [choosing the final caption](#choosing-the-final-caption). A bake step does all the work ahead of time:

1. It reads the **recorded pipeline run** (the "tape" that [argus-halo](https://github.com/smk762/argus-halo) seeds the public demo with): the latest caption per asset from the cortex lineage store, and image bytes from the cortex blob store.
2. It re-runs lens's `compose_caption_result()` on each caption's stored raw tags and prose. This needs no model or GPU, and it recovers the intermediate assembly state the tape doesn't store: the per-category buckets, compaction notes, headcount, and the tags/prose/hybrid comparison. The **recorded** caption stays what's displayed. If the pinned lens release would now assemble it differently, the photo is flagged (`explain.drift`).
3. It writes web renditions (WebP display image + thumbnail, re-encoded so no source metadata survives), display-ready EXIF with GPS dropped, the XMP sidecar lens would write, and `index.json`.

The web app loads `index.json` and does everything else client-side. All gallery state (search, filters, the open photo) lives in the URL, so any view can be shared.

### The fixture

`web/public/data/` holds a committed **synthetic fixture**: 12 drawn placeholder scenes with hand-written WD14/Florence-style raw output, captioned by lens's real pipeline. It lets the app run and be tested without the tape, and it's labelled "Synthetic fixture" in the UI. The real data comes from `make tape`.

## Quick start

What this UI needs live, what its mock or recording stands in for, and the no-GPU command are in [What to run for which UI](https://docs.dragonhound.dev/setup/which-services/#lightbox). Each external service it depends on has a setup page under the suite's [Setup and services](https://docs.dragonhound.dev/setup/).

Needs [uv](https://docs.astral.sh/uv/). Node 22 is optional: the Makefile runs npm in the `node:22` Docker image when `npm` isn't on your PATH.

```bash
make install     # bake venv + web dependencies
make dev         # http://localhost:3000, serving the committed fixture
```

Bake the real run from a cortex store, for example the local stores you recorded the tape from:

```bash
export CORTEX_PG_URL=postgresql://…                       # lineage store
export CORTEX_S3_ENDPOINT=… CORTEX_S3_BUCKET=argus-tape   # blob store (plus credentials)
make tape                                                 # → web/public/data-tape/ (committed: the hosted demo)
NEXT_PUBLIC_DATA_URL=/data-tape make dev
```

`lightbox-bake tape --dataset <name>` restricts the bake to one curated dataset, and `--limit N` caps it. Every subcommand and flag is in [docs/cli.md](docs/cli.md).

### A folder of your own photos

Docker Compose runs the gallery and a lens server. Nothing else has to be installed on the host. Lens needs a service token, a secret of your own that only it and the bake hold, so set one first: `cp .env.example .env`, then fill in `ARGUS_LENS_API_TOKEN` (details under **Lens service token** below). With no path set, it captions the Pictures folder in your home directory (`~/Pictures` on Linux and macOS, `%USERPROFILE%\Pictures` on Windows). `PHOTOS_DIR` points somewhere else: another local directory, a NAS share already mounted on this machine, or a USB drive.

```bash
docker compose up --build
# PHOTOS_DIR=<NAS_MOUNT>/photos docker compose up --build
# PHOTOS_DIR=<USB_MOUNT>/DCIM docker compose up --build
```

The site comes up at http://localhost:3000 as soon as the folder is counted. Both containers publish their ports on 127.0.0.1 only: the gallery serves the whole photo folder without a login, and lens's `POST /caption` wants the service token. `LIGHTBOX_BIND=0.0.0.0` (or `LENS_BIND=0.0.0.0`) opens one to the network; put an authenticating reverse proxy in front of the gallery or firewall the port if you do. The gallery answers to `localhost` and to any IP address; list a domain name, such as the proxy's, in `LIGHTBOX_TRUSTED_HOSTS`, or it is refused with a 421. Photos already captioned are on the page; a “Click here to show new images” button loads the ones that have finished since, and the rest are counted as captions in queue. The grid shows thumbnails, 48 per page. The folder is mounted read-only, and no caption sidecars are written next to the originals. The first start downloads the models into a Docker volume. Later starts only send photos that are not already captioned. `RECAPTION=1` ignores that cache. `PHOTOS_LIMIT=20` captions the first 20 images in sorted path order and the gallery then lists only those, until a run without the limit. `make up` is the same command. `make purge` deletes the gallery and the caption cache, then starts the current folder again. It does not touch the photo folder or the downloaded lens models.

Changing the folder means setting `PHOTOS_DIR` and running `docker compose up -d` again. Compose only applies a new mount when it recreates the container. The gallery is then rebuilt from that folder. A photo whose bytes were captioned before is not sent to lens again. When the new bake finishes, renditions and cached captions for files that are not in this folder are removed, except cache entries holding a user-chosen final caption (so switching back does not lose manual choices; `make purge` clears everything). A limited run does not drop captions for files it never opened.

The caption is hybrid. RAM++ tags the photo in the lens container, and Florence writes the sentence. An Ollama or ComfyUI vision model, named in `.env`, replaces Florence and leaves the tags in place. The first start downloads both models into a Docker volume. RAM++ uses a GPU when `compose.gpu.yaml` passes one through, and the CPU otherwise. The WD14 tagger is not loaded. For an NVIDIA GPU, add the override:

```bash
docker compose -f compose.yaml -f compose.gpu.yaml up --build
```

Facet lists (which ordinary tags become filters, and which are left out) are `bake/src/lightbox_bake/facet_lists.example.json`. Set `FACET_LISTS_JSON` to a copy to replace them. A missing file keeps the example.

The Compose file pins [argus-lens 0.20.1](https://pypi.org/project/argus-lens/0.20.1/). `LENS_TAG` overrides that pin, with 0.20.0 or later: Compose passes lens its settings under the `ARGUS_LENS_*` names that release introduced. The old names (`ARGUS_BACKEND`, `ARGUS_REFINE`, `RAM_VOCAB_PACKS`, …) still work in `.env`. A vocabulary pack can be added with `ARGUS_LENS_RAM_VOCAB_PACKS`. `ARGUS_LENS_BACKEND=florence2` or `openai-compat` drops the tags, and the Compare tab then has nothing to show. WD14 stays available for a booru or anime checkpoint: `ARGUS_LENS_BACKEND=hybrid`, or `ARGUS_LENS_BACKEND=hybrid:wd14+openai-compat` to keep those tags and still send the sentence to Ollama.

For a stronger description, copy `.env.example` to `.env` in this directory and fill in the hosts (Compose reads `.env`; it is not committed). Lens asks that server to describe the photo. A URL with no `/v1` gets one added. `COMFYUI_MODEL` has to be set as well, or the Ollama vision model keeps the caption.

```bash
OLLAMA_URL=http://host.docker.internal:11434 OLLAMA_MODEL=qwen3-vl:8b-instruct docker compose up --build
COMFYUI_URL=http://host.docker.internal:8188 COMFYUI_MODEL=joycaption docker compose up --build
```

ComfyUI's own workflow port does not caption anything until a vision model is served there in that OpenAI shape. When both URLs are set, ComfyUI writes the prose and Ollama is left for the optional rewrite below.

With `OLLAMA_URL` set, lens rewrites every finished caption with `qwen3:8b` on that server. A rewrite is kept only when lens's own checks accept it. `OLLAMA_REFINE_MODEL` names a different rewriter and does not replace Florence. `ARGUS_LENS_REFINE=off` leaves the assembled caption. With no Ollama URL, refinement stays off. Captions cached before this rewrite are kept until the cache key changes or `RECAPTION=1` is set. `ARGUS_LENS_BACKEND=openai` and `OPENAI_API_KEY` still select the cloud backend instead.

The caption cache is keyed by each photo's sha256 plus `CAPTION_CACHE_KEY`, a caption-profile name. Compose derives it from `ARGUS_LENS_BACKEND` and the model settings (`OLLAMA_MODEL`, `OLLAMA_REFINE_MODEL`, `COMFYUI_MODEL`, refinement on or off), so after a profile switch photos are captioned again rather than reusing another profile's results. Set `CAPTION_CACHE_KEY` yourself to pin or share a profile name. Cache files are `<sha256>.<key>-<hash>.json` (the key cut to 40 safe characters, plus 16 hex of its sha256 so keys that read the same stay apart); with the key empty they are `<sha256>.json`, and a caption made by another lens backend is not reused. A `<sha256>.<key>.json` file written by 0.1.0 is renamed when first read.

The lightbox container runs as uid 1000, not root, and has to be able to read the mount: the photos need to be readable by uid 1000 (usually the desktop user who owns `~/Pictures`) or world-readable, as they do on a NAS export that squashes root. Compose's one-shot `lightbox-cache-owner` service gives the `lightbox-cache` volume to that user before the gallery starts, so a volume an older, root-run image wrote keeps working. Running the image without Compose against such a volume, chown it to `1000:1000` first.

The lens container carries the suite's discovery labels (`argus.peer: lens`, `argus.service`, `argus.health`, `argus.port`), which argus-iris's node agents read to list it in the suite directory. Nothing else reads them.

On an Argus host, the lens container also mounts `/etc/argus` read-only, with the `argus` group (gid 8120), so lens reads the suite settings file `/etc/argus/suite.env` (argus-cortex ADR-0009; `python -m argus_cortex.settings --container` prints the host steps). A host without that directory still starts. Lens picks up the peers it reads itself from that file: OCR (`ARGUS_OCR_URL`), pose (`ARGUS_PUPPET_URL`) and the GPU broker. A value set in `.env` or the shell wins over the file. `OLLAMA_URL` and `COMFYUI_URL` fall back to the suite-wide `ARGUS_OLLAMA_URL` and `ARGUS_COMFYUI_URL`, but only when those are in `.env` or the shell: the start script picks the backend before lens reads the file, and the caption cache key is worked out in Compose. `off` or `none` there leaves that server unused.

**Lens service token** (argus-cortex ADR-0012). Lens wants `Authorization: Bearer <token>` on every write route, `POST /caption` included: a call without it gets 401, and with no token set writes get 503 and the bake stops before uploading. Set `ARGUS_LENS_API_TOKEN` in `.env` or in the suite file (`LENS_API_TOKEN` is the older name and still works); `python3 -c "import secrets; print(secrets.token_urlsafe(32))"` makes one. Compose passes it to lens and to the lightbox container, and the bake sends it with each upload. The browser never holds it: only the bake talks to lens. The bake reads the token through argus-cortex's `peer_auth_headers`, which keeps it back over plain `http://` to a host that is not loopback or in `ARGUS_PLAIN_HTTP_KEY_HOSTS`. Compose lists `lens:8100`, the lens container on its own network.

Running the folder bake without Docker (against a lens server you already run) is covered in [docs/cli.md](docs/cli.md).

### Choosing the final caption

Lens writes every variant for every photo, and the final caption is just the one it picked. In folder mode you can pick a different one without running the model again:

- In a photo's **Caption** tab, **Use as final** on any variant.
- In bulk: tick photos in the grid (or **Select page**), choose a **Caption option**, and press **Use for selected (N)**. Photos that have no caption of that kind are skipped and counted.

The choice rewrites the photo's `final_caption` and `selected_category` in `index.json`, its XMP sidecar, and its caption-cache entry, so it survives a restart. It is refused (HTTP 409) while captions are still in the queue; wait until the queue is empty. It needs the folder server: on a plain static host (`make build`, the hosted demo) there is no `/api/caption-choice`, and the request fails with an error next to the buttons.

## Deploying

`make build` writes a static site to `web/out/`. Serve it from anything.

The hosted demo at https://lightbox.dragonhound.dev is `make pages`: the same export, reading the committed tape bake in `web/public/data-tape/`, with the Dragonhound demo strip and absolute OG URLs. It is also prerendered (`LIGHTBOX_PRERENDER=1`): the first page of photos, the count and the filter counts are in the HTML, and the browser then loads a lean `list.json` for search and paging, and each photo's Explain and Compare data when it opens. The tape holds 205 photos: 202 recent Flickr photos from [argus-quarry](https://github.com/smk762/argus-quarry)'s Megalith-10m archive plus 3 kept from the earlier Commons set. Each one's licence was re-checked against Flickr at selection time (only CC0, the Public Domain Mark and US Government works were kept), and its source page, author and licence are on the photo's Metadata tab. The set was chosen for variety: caption-term queries across landscapes, cities, wildlife, plants, food, objects, vehicles, interiors, night, weather, abstract and a few crowd scenes, mostly colour; near-duplicates were dropped by perceptual hash and CLIP similarity, and CLIP k-means picked one photo per cluster within each subject, followed by a manual review. They were captioned with [argus-lens 0.17.0](https://pypi.org/project/argus-lens/0.17.0/): hybrid RAM++ tags (on the GPU) plus `qwen3-vl:8b-instruct` prose through Ollama with lens's `straightforward` prompt preset, and the identity caption refined by `qwen3:8b`. Lens records those models with each caption, and the Caption tab names them. The captions are recorded as `caption` rows in a cortex lineage store, and the bake recomposes them with the lens release in the bake environment; there is no `explain.drift`. Megalith's Flickr renditions carry no EXIF, so the camera facet is empty for this set. `.github/workflows/pages.yml` deploys `web/out/` to Cloudflare Pages: a `v*` release tag is production, and each `dev` commit that passes CI goes to staging. After a change to the bake or a lens bump, re-run `make tape` against the tape's stores and commit `web/public/data-tape/`.

| Variable | Default | Purpose |
|---|---|---|
| `NEXT_PUBLIC_DATA_URL` | `<basePath>/data` | Where `index.json` and the renditions live. Point it at an R2/CDN URL to host the data separately from the app; that origin must send CORS headers for `index.json`. |
| `NEXT_PUBLIC_BASE_PATH` | (none) | Serve the app under a sub-path. |
| `NEXT_PUBLIC_SUITE_URL` | argus-studio repo | The "see the whole pipeline" link. |
| `NEXT_PUBLIC_CURATOR_URL` | argus-cull repo | The faces / content-rating cross-link. |
| `NEXT_PUBLIC_DEMO_BANNER` | (none) | Any value shows the Dragonhound Labs demo strip at the top and marks the caption-choice save "Not in this demo". |
| `NEXT_PUBLIC_SITE_URL` | (none) | Absolute origin for `og:image` and the canonical link. |
| `NEXT_PUBLIC_DEFAULT_CAPTION` | `zeroshot` | The caption variant the grid and the photo view show first, or `final` for lens's own pick (`final_caption`). A photo without that variant shows its final caption. Display only: the recorded `final_caption`, the `.txt` download and the XMP sidecar don't change. Compose passes it as a build arg from `.env`. |

These are build-time variables (inlined by Next.js), so rebuild after changing them.

`npm run build` also gives every page a strict, hash-based Content-Security-Policy (`web/scripts/csp.mjs`). It adds a `<meta>` that lists the sha256 of each inline script Next emitted and allows `NEXT_PUBLIC_DATA_URL`'s origin for fetches and images. Trusted Types is enforced, with one `default` policy that lets Next load its own `/_next/static/` chunks and nothing else. It also writes `out/_headers` (Cloudflare Pages / Netlify format) for what a `<meta>` can't set: `frame-ancestors 'none'`, `X-Frame-Options`, `nosniff`, `Referrer-Policy`, `Permissions-Policy` and `Cross-Origin-Opener-Policy`, plus a year of immutable caching for the content-hashed `/_next/static/` files. On another host, send those headers yourself.

## Develop

```bash
make test        # bake pytest + web vitest (runs against the committed fixture)
make lint        # ruff + eslint + tsc
make check       # lint + test + build: what CI runs
make fixture     # re-bake the fixture after changing bake/ or moving a pin in bake/constraints.txt
```

## Roadmap

- Move the tape bake to R2 if it outgrows the repo (`NEXT_PUBLIC_DATA_URL` already supports it).

## License

MIT
