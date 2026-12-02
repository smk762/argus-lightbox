---
status: accepted
date: 2026-10-25
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [privacy, bake]
---

# 0006. Published output carries no GPS, no source metadata and no photo-folder path, and the folder is never written

## Context and problem

The bake's output is published as is: the hosted demo serves it, and a folder gallery serves a person's own photos
(`c03ec02` CLAUDE.md; smk762/argus-lightbox#1). Photos carry EXIF, XMP, ICC and IPTC, including GPS. A folder gallery
also knows where the photos live on disk.

## Decision drivers

- The output is published as is (`c03ec02` CLAUDE.md, "Privacy").
- A folder gallery reads someone's photo library, which should not be changed by viewing it (smk762/argus-lightbox#1;
  `compose.yaml` mounts it `:ro`).

## Considered options

1. **Normalise EXIF without GPS, re-encode every rendition, keep paths out of the index, and never write to the
   folder.** Chosen in `c03ec02` and smk762/argus-lightbox#1.

No other options are recorded.

## Decision

- GPS never reaches the published output; `exif.py` emits display-ready EXIF only (`c03ec02`).
  `test_bake::test_exif_is_normalised_and_never_includes_gps` checks it.
- Renditions are re-encoded, so no EXIF, XMP, ICC or IPTC survives (`c03ec02`).
  `test_rules::test_renditions_carry_no_source_metadata` checks it (smk762/argus-lightbox#44).
- The photo folder's path never appears in the published index, and folder mode writes nothing into the folder.
  `test_folder::test_folder_bake_caches_captions_and_hides_the_path` checks both, snapshotting the folder before and
  after (smk762/argus-lightbox#44). Compose mounts the folder read-only. Captions are cached in a volume, not beside the
  photos (`compose.yaml` header; README "A folder of your own photos").

## Consequences

- Good: a gallery can be shared without leaking where a photo was taken or where the library lives.
- Bad: the Metadata tab shows less than the source holds, and captions can't be written back beside the files (`compose.yaml` header).

## When to revisit

Not recorded.

## Sources

- Commit `c03ec02` and its CLAUDE.md "Conventions & gotchas" ("Privacy").
- smk762/argus-lightbox#1 (folder galleries); smk762/argus-lightbox#44 (the checks).
- CLAUDE.md "Must never happen"; `compose.yaml`; README.
