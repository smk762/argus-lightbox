---
status: superseded
date: 2026-12-09
deciders: [smk762]
supersedes: [9]
superseded-by: [17]
tags: [bake, dependencies, suite, security]
---

# 0015. Send lens its service token through `argus_cortex.peers`, the one cortex import besides the blob store

## Context and problem

argus-cortex 0.20 added service tokens (argus-cortex ADR-0012). Lens's write routes, `POST /caption` included, now want
`Authorization: Bearer <token>` (smk762/argus-lens#242, lens ADR 0020): with a token set, a call without it gets 401;
with none set, writes get 503 unless lens binds loopback. Compose runs lens on `0.0.0.0` in its container, so once
`LENS_TAG` names such a release the folder bake can't caption anything without a token.

The bake is the only caller. The browser never talks to lens; it reads the baked `index.json` and posts only to the
folder server's `/api/caption-choice` (ADR-0001, ADR-0002), so no proxy or header injection is needed.

ADR-0009 lets the bake import nothing from cortex but the blob store, and
`test_rules::test_bake_imports_no_lens_server_internals_and_only_cortex_blobs` holds it.

## Decision drivers

- The suite map says a caller reads a sibling's token with `argus_cortex.peers.peer_auth_headers` (argus-cortex
  SUITE.md "Need it? Use it"). It reads the caller's legacy names, then `ARGUS_LENS_API_TOKEN`, from the environment
  and then the suite file, and keeps the token back over plain `http://` to a host that is neither loopback nor in
  `ARGUS_PLAIN_HTTP_KEY_HOSTS`. Copying that here would drift from the rest of the suite.
- Cortex is already installed whatever the extras: argus-lens depends on it. But every lens release so far pins
  `argus-cortex<0.19` (argus-lens 0.17.0 and 0.18.0 on PyPI); lens's `dev` pins `>=0.20.0,<0.21`. A cortex 0.20 pin here
  can't resolve until lens releases.

## Considered options

1. **Import `peer_auth_headers` from `argus_cortex.peers` lazily, and send nothing when the installed cortex lacks
   it.** Chosen. Cortex 0.20 arrives with the lens release that checks tokens, and an older lens checks none.
2. **Pin `argus-cortex>=0.20.0,<0.21` in the bake.** Rejected for now: no released lens allows it, so the install fails.
   It becomes the natural follow-up once lens releases.
3. **Read `LENS_API_TOKEN`/`ARGUS_LENS_API_TOKEN` from `os.environ` in the bake.** Rejected: it copies cortex's
   lookup without the suite file or the plain-http rule.

## Decision

- `lightbox_bake.folder.lens_auth_headers` calls `peer_auth_headers("lens", lens_url, "LENS_API_TOKEN")` and returns
  `{}` when that import fails. `caption_file` adds the result as an unredirected header, so urllib never copies the
  token onto a redirect.
- The bake may import `argus_cortex.store` (the blob store, as in ADR-0009) and `argus_cortex.peers`, nothing else from
  cortex. The import check in `test_rules` allows exactly those two.
- `compose.yaml` passes `ARGUS_LENS_API_TOKEN` and `LENS_API_TOKEN` to lens and to the lightbox container, mounts the
  suite settings directory into both, and lists `lens:8100` in the lightbox container's `ARGUS_PLAIN_HTTP_KEY_HOSTS`.
- The rest of ADR-0009 stands: the lineage store is read with SQL, the blob store sits behind the `[tape]` extra, and
  the bake imports none of lens's server or CLI internals.
- **Partial supersession:** ADR-0017 supersedes only the token-reading order (`ARGUS_LENS_API_TOKEN` before
  `LENS_API_TOKEN`). Frontmatter uses `status: superseded` to satisfy `adr/check.py`, while the lazy
  `peer_auth_headers` import, cortex import allowlist, and unredirected header above remain in force.

## Consequences

- Good: one token lookup across the suite, with cortex's plain-http rule, and no change to the browser.
- Bad: until lens releases with cortex 0.20, the bake sends no token even when one is set. A lens image newer than the
  bake's lens package then answers 401 or 503, and the bake's error names `ARGUS_LENS_API_TOKEN`.
- Bad (accepted trade-off): listing `lens:8100` in `ARGUS_PLAIN_HTTP_KEY_HOSTS` sends the bearer token over plaintext
  HTTP on the Docker Compose network. This assumes a trusted/isolated Compose network; `caption_file` sends the header
  unredirected so it is not leaked onto redirects.

## When to revisit

When a lens release pins argus-cortex 0.20: pin `argus-cortex>=0.20.0,<0.21` in the bake, drop the `ImportError`
fallback, and raise the compose `LENS_TAG` default.

## Sources

- argus-cortex ADR-0012 and SUITE.md "Need it? Use it"; smk762/argus-lens#242; smk762/argus-mint#123.
- ADR-0009; CLAUDE.md "Must never happen".
