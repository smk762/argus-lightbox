# Architecture decision records

argus-lightbox's own decisions, one per file, in the MADR format that argus-cortex's
[ADR-0001](https://github.com/smk762/argus-cortex/blob/dev/docs/adr/0001-record-architecture-decisions.md) sets out.
Suite-wide decisions live in argus-cortex's [`docs/adr/`](https://github.com/smk762/argus-cortex/tree/dev/docs/adr).

Start a new record from [`0000-template.md`](0000-template.md) with the next free number, and add it to this table. An
accepted ADR is never edited: a change of mind is a new ADR that supersedes it, and only the old one's `status` and
`superseded-by` change.

The records below were backfilled from CLAUDE.md, the CHANGELOG, the first commit and merged PRs
(smk762/argus-lightbox#64). They were accepted on 2026-12-02.

| ADR | Title | Status | Date |
|---|---|---|---|
| [0001](0001-a-static-export-that-filters-client-side.md) | Ship the gallery as a static export that filters client-side from one baked index | accepted | 2026-10-25 |
| [0002](0002-the-only-write-promotes-a-variant-lens-already-wrote.md) | The only write path promotes a caption variant lens already wrote, through the folder server | accepted | 2026-10-26 |
| [0003](0003-publish-the-recorded-caption-recomposition-only-explains.md) | Publish the recorded caption; recomposition only explains it | accepted | 2026-10-25 |
| [0004](0004-trace-each-variant-from-the-buckets-not-removed-phrases.md) | Trace each caption variant from the buckets, not from `removed_phrases` | accepted | 2026-10-25 |
| [0005](0005-caption-keeps-lens-captionresult-field-names.md) | `caption` keeps lens's `CaptionResult` field names | accepted | 2026-10-25 |
| [0006](0006-published-output-carries-no-location-source-metadata-or-folder-path.md) | Published output carries no GPS, no source metadata and no photo-folder path, and the folder is never written | accepted | 2026-10-25 |
| [0007](0007-ordinary-unmatched-tags-are-facets-rating-and-sexual-tags-never-are.md) | Ordinary unmatched tags become facets; rating, sexual and minor-related tags never do | accepted | 2026-10-26 |
| [0008](0008-face-grouping-and-content-rating-stay-out-of-scope.md) | Face grouping and content rating stay out of scope; the gallery links to argus-cull | accepted | 2026-10-25 |
| [0009](0009-read-the-lineage-store-with-sql-and-cortex-only-for-blobs.md) | Read the lineage store with SQL, import cortex only for the blob store, and no lens server internals | superseded by [0015](0015-send-lens-its-service-token-through-cortex-peers.md) | 2026-10-25 |
| [0010](0010-index-json-is-a-versioned-contract-tested-through-the-fixture.md) | `index.json` is a versioned contract, and the committed fixture tests both sides of it | accepted | 2026-10-25 |
| [0011](0011-a-strict-hash-based-csp-with-trusted-types-generated-at-build.md) | Generate a strict hash-based CSP with Trusted Types at build time | accepted | 2026-11-12 |
| [0012](0012-prerender-and-split-the-index-only-for-the-hosted-demo.md) | Prerender and split the index only for the hosted demo | accepted | 2026-11-14 |
| [0013](0013-run-the-image-as-uid-1000-and-hand-it-the-cache-volume.md) | Run the image as uid 1000, and give it the cache volume from a one-shot root service | proposed | 2026-12-06 |
| [0014](0014-publish-the-gallery-and-lens-on-loopback-by-default.md) | Publish the gallery and lens on loopback by default | proposed | 2026-12-06 |
| [0015](0015-send-lens-its-service-token-through-cortex-peers.md) | Send lens its service token through `argus_cortex.peers`, the one cortex import besides the blob store | superseded by [0017](0017-pass-lens-its-new-setting-names-and-require-0-20.md) | 2026-12-09 |
| [0016](0016-link-lens-docs-instead-of-importing-them.md) | Link lens's docs at the baked version and in the handbook; don't import them | proposed | 2026-12-22 |
| [0017](0017-pass-lens-its-new-setting-names-and-require-0-20.md) | Pass lens only its `ARGUS_LENS_*` settings, and require lens 0.20 in Compose | proposed | 2026-12-22 |
| [0018](0018-pin-the-versions-the-fixture-is-baked-with.md) | Pin the versions the fixture is baked with in a constraints file, and check newer releases weekly | proposed | 2026-12-25 |

`0000-template.md` is the template, not a decision.
