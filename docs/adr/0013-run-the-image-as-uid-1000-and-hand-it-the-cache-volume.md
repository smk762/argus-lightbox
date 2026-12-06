---
status: proposed
date: 2026-12-06
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [docker, security]
---

# 0013. Run the image as uid 1000, and give it the cache volume from a one-shot root service

## Context and problem

The lightbox image ran the folder bake and the gallery server as root. A bug in either one, such as an image decoder
reading a hostile photo, would then run as root in the container. The ai-code-auditor flagged the missing `USER`
(pack `pack-argus-lightbox-5773f1a909`).

A non-root user has two things to read or write. The photo folder is a host bind mount, `~/Pictures` by default,
mounted `:ro`. The `lightbox-cache` named volume at `/var/lib/lightbox` holds captions and renditions. Earlier images
wrote that volume as root, so a non-root user can't replace or delete what is in it after an upgrade.

## Decision drivers

- Least privilege for code that decodes untrusted images (the audit pack above).
- Existing installs must keep working after `docker compose up`, without a manual step (sibling practice:
  smk762/argus-cull's `labels-owner` service, commit 4dc756f).
- Photos that only their owner can read should stay readable.

## Considered options

1. **A fixed `lightbox` user, uid 1000, plus a one-shot root service that chowns the volume.** uid 1000 is usually the
   desktop user who owns `~/Pictures`.
2. **A system uid such as 10001.** Rejected: owner-only photos on a desktop host would become unreadable.
3. **Compose `user: ${UID}:${GID}`.** Rejected: Compose doesn't set `UID` itself, so it needs shell or `.env` setup, and
   the volume would still hold root-owned files from older images.
4. **Start as root, chown in the entrypoint, then drop privileges.** Rejected: the image still starts as root, and it
   needs a privilege-drop tool such as gosu.

## Decision

The runtime stage of `Dockerfile` adds `lightbox` (uid/gid 1000), which owns `/var/lib/lightbox`, and ends with
`USER lightbox`. In `compose.yaml`, `lightbox-cache-owner` runs as root and chowns anything in the volume that isn't
already uid 1000's, then exits. `lightbox` waits for it (`service_completed_successfully`), and `make purge` runs it
first. `test_rules::test_the_lightbox_image_runs_as_a_non_root_user_that_owns_its_cache` enforces all three.

## Consequences

- Good: the bake and the server no longer run as root. A new volume starts owned by uid 1000, and an old one is fixed
  on the next start.
- Bad: the photos must be readable by uid 1000 or world-readable. Running the image without Compose against an old
  volume needs a manual `chown -R 1000:1000` first (README "A folder of your own photos"). The owner service pulls
  `python:3.12-slim-bookworm`, which is the image's own base.

## When to revisit

When a deployment can't give uid 1000 access to its photos, for example a NAS that maps another uid. A configurable
uid would then be worth its cost.

## Sources

- smk762/argus-lightbox#75 (this change).
- smk762/argus-cull commits 73794ec and 4dc756f (the same pattern for cull's web container).
