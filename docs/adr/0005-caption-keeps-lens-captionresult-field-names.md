---
status: accepted
date: 2026-10-25
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [contract, captions]
---

# 0005. `caption` keeps lens's `CaptionResult` field names

## Context and problem

Each photo in `index.json` carries a caption record. Lightbox gets captions from three places: the lineage store, the
synthetic fixture and, in folder mode, a live lens `/caption` response (smk762/argus-lightbox#1). Renaming the fields
would mean a mapping layer in the bake and a second vocabulary in the web types.

## Decision drivers

- A live lens `/caption` response should drop into the same shape (`c03ec02` CLAUDE.md; `bake/.../index.py`
  docstring).

## Considered options

1. **Keep `CaptionResult`'s wire names.** Chosen in `c03ec02`.

No other options are recorded.

## Decision

- `caption` keeps `final_caption`, `caption_variants`, `raw_tags`, `raw_prose`, `backend_name` and
  `selected_category` as lens names them (`c03ec02`). `test_folder::test_caption_record_keeps_wire_fields_and_rejects_a_bare_error`
  checks this (CLAUDE.md "Must never happen").
- Lightbox's own additions sit beside them under their own keys: `profile`, `version`, `refine`
  (smk762/argus-lightbox#8) and `backends` (smk762/argus-lightbox#63). The last two are lifted from lens's
  `metadata`, keeping only the fields the gallery uses.

## Consequences

- Good: lens's documentation of those fields applies unchanged, and `web/src/lib/types.ts` mirrors lens's names.
- Bad: a lens rename would ripple into the index. That would be a major `index.json` version
  ([ADR-0010](0010-index-json-is-a-versioned-contract-tested-through-the-fixture.md)).

## When to revisit

If lens renames a `CaptionResult` field. Not otherwise recorded.

## Sources

- Commit `c03ec02` and its CLAUDE.md "Conventions & gotchas"; the `bake/src/lightbox_bake/index.py` docstring.
- smk762/argus-lightbox#1, smk762/argus-lightbox#8, smk762/argus-lightbox#63.
- CLAUDE.md "Must never happen".
