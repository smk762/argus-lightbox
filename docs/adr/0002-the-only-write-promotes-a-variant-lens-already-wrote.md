---
status: accepted
date: 2026-10-26
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [architecture, captions, folder]
---

# 0002. The only write path promotes a caption variant lens already wrote, through the folder server

## Context and problem

Lens writes every caption variant for every photo, and the final caption is just the one it picked. In a folder
gallery a person may prefer another variant as the final caption (smk762/argus-lightbox#7). The web app is a static
export with no API routes ([ADR-0001](0001-a-static-export-that-filters-client-side.md)), so a change has to be
written somewhere else, and it must not undo the rule that the published caption is the recorded one
([ADR-0003](0003-publish-the-recorded-caption-recomposition-only-explains.md)).

## Decision drivers

- A choice should survive a restart, so it has to reach the index, the XMP sidecar and the caption cache
  (smk762/argus-lightbox#7).
- Choosing a variant should not call the model again (commit `2faf38a`).

## Considered options

1. **`POST /api/caption-choice` on the folder server (`bake/.../serve.py`), which promotes an existing variant.**
   Chosen in smk762/argus-lightbox#7.

No other options are recorded.

## Decision

- `serve.py`, which serves a folder gallery, handles `POST /api/caption-choice`. It sets `final_caption` and
  `selected_category` to a variant lens already wrote, and rewrites `index.json`, the XMP sidecar and the caption cache
  (smk762/argus-lightbox#7; README "Choosing the final caption").
- It is refused (HTTP 409) while captions are still queued (smk762/argus-lightbox#7).
- On a static host there is no such route, so the request fails and the UI shows the error next to the buttons
  (README "Choosing the final caption"; CLAUDE.md "What this is").
- A build-time display default (`NEXT_PUBLIC_DEFAULT_CAPTION`) changes only what is shown. It never rewrites
  `final_caption`, the `.txt` download or the XMP description (smk762/argus-lightbox#18).

## Consequences

- Good: the static export stays read-only, and a person's choice is the only thing that changes a recorded caption.
- Bad: the feature exists only in folder mode; the hosted demo can't offer it (README "Choosing the final caption").
- `serve.py` takes writes, so it checks the request's origin; behind a proxy that rewrites `Host` this needed a fix
  (smk762/argus-lightbox#47).

## When to revisit

Not recorded.

## Sources

- smk762/argus-lightbox#7, "feat: let a chosen caption variant become the final caption", and commit `2faf38a`.
- smk762/argus-lightbox#18 (display-only default caption); smk762/argus-lightbox#47 (origin check behind a proxy).
- README "Choosing the final caption"; CLAUDE.md "What this is".
