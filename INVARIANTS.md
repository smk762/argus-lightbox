# Invariants

What must never happen in this repo, and the check that catches it. A change that breaks a row fails its check.
CLAUDE.md keeps only what no check catches, including the gaps no check fully covers.

A new rule gets a check, not just a row; one about code shape (a banned import or API) can go in argus-ci's
suite-rules catalogue instead.

| Never | Enforced by |
|---|---|
| GPS reaches the published output | `test_bake::test_exif_is_normalised_and_never_includes_gps`; for any tag values, `test_properties::test_read_exif_never_raises_stays_json_safe_and_ignores_gps` |
| A rendition carries source metadata (EXIF, XMP, ICC, IPTC) | `test_rules::test_renditions_carry_no_source_metadata` |
| A provenance URL that isn't absolute http(s) is published, or becomes a link | `test_bake::test_provenance_urls_from_the_tape_are_published_only_when_http`; `safeHref` in `lib.test.ts` |
| The photo folder's path appears in the published index | `test_folder::test_folder_bake_caches_captions_and_hides_the_path` |
| Folder mode writes into the photo folder | Same test (snapshots the folder before and after); `:ro` mount in `compose.yaml` |
| Compose publishes the gallery or lens beyond loopback by default (no login on either; `POST /caption` spends keys) | `test_rules::test_compose_publishes_lens_and_the_gallery_on_loopback_unless_told_otherwise` |
| `serve.py` serves a file outside its root | `test_folder::test_serve_uses_baked_data_and_refuses_traversal`, `test_serve_does_not_follow_a_directory_index_out_of_root`; for any path on a tree with links, `test_properties::test_resolve_returns_nothing_or_a_file_inside_a_served_root` |
| A `GET` gets no answer (any request path is a file from the roots or a 404) | `test_properties::test_every_get_is_answered_with_a_file_from_the_roots_or_not_found` |
| Rating, sexual or minor-related tags become facets | `test_bake::test_unclassified_ordinary_tags_are_filterable_and_sexual_tags_are_not`; for any spacing or case, `test_properties::test_promoted_facets_leave_out_listed_tags_and_repeat_nothing` |
| `caption` is overwritten with recomposed output (disagreement sets `explain.drift` instead) | `test_rules::test_the_recorded_caption_is_published_even_when_recomposition_disagrees` |
| `caption` renames lens's `CaptionResult` fields (`final_caption`, `caption_variants`, `raw_tags`, `raw_prose`, `backend_name`, `selected_category`) | `test_folder::test_caption_record_keeps_wire_fields_and_rejects_a_bare_error` |
| The explain view reads `CaptionResult.removed_phrases` (it over-reports for a single variant; `explain.ts` traces per variant from the buckets) | `rules.test.ts` |
| A photo's filename or bytes add, drop or change a part of the upload sent to lens | `test_properties::test_multipart_body_reads_back_as_the_profile_fields_and_the_file`, `test_header_filename_is_safe_inside_a_quoted_parameter` |
| A caption choice changes a photo it did not name, changes anything when refused, or fails with anything but `CaptionChoiceError` | `test_properties::test_caption_choice_changes_only_the_named_photos_or_refuses_with_its_own_error` |
| In a folder gallery: a caption choice accepted while photos are queued, a photo id listed twice, an XMP sidecar that differs from its photo's `final_caption`, or a pruned rendition of a listed photo | `test_index_model::test_no_order_of_upserts_finishes_and_choices_breaks_the_folder_index` (one writer at a time; two processes writing at once are not covered) |
| A caption with a character UTF-8 cannot carry (half an emoji) stops the index or the caption cache being written | `test_properties::test_a_cached_caption_reads_back_as_it_was_written`, and the pinned example of the caption-choice test |
| The committed fixture (`web/public/data/`) differs from what the bake writes | `lightbox-bake fixture --check` (CI `bake` job, `make check`); ignores `generated_at` and lens's random `training` variants |
| A committed `index.json` has a key `web/src/lib/types.ts` does not declare or lacks one it requires, or the fixture's `version` differs from the web's `INDEX_VERSION` | `indexContract.test.ts`; `fixture --check` holds the fixture to the bake |
| CI or `make install` bakes the fixture with unpinned versions, or the argus-lens pin in `bake/constraints.txt` differs from the image tag in `compose.yaml` | `test_rules::test_ci_and_make_install_the_pinned_versions_and_compose_runs_the_same_lens` |
| The fixture looks like real data | `test_rules::test_the_fixture_stays_obviously_synthetic` (`provenance.source = "synthetic fixture"`); the "Sample data" badge is in `Lightbox.tsx` |
| The bake imports lens's server or CLI internals, or anything from cortex but the blob store and `peers` (lens's service token, ADR-0015) | `test_rules::test_bake_imports_no_lens_server_internals_and_only_cortex_blobs` |
| A file in `web/vendor/dh/` is edited here | CI `dh-shared`; `shared.test.ts` for the strip |
| A raw colour outside the `--dh-accent`/`--dh-on-accent` override, or text below 12 px | `rules.test.ts` |
| Inline `<script>`, `<style>`, `dangerouslySetInnerHTML` or `next/script` | ESLint (`react/no-danger`, `no-restricted-syntax`, `no-restricted-imports` in `eslint.config.mjs`) |
| An inline `style` attribute or `<style>` in exported HTML (`style-src 'self'`) | `csp.mjs` fails the build; `csp.test.ts` |
| A third-party origin in the CSP (only the baked-data origin, for `connect-src`/`img-src`, and Cloudflare's Web Analytics script in `script-src`) | `csp.test.ts` |
| The lightbox image runs as root, or starts on a cache volume its user can't write | `test_rules::test_the_lightbox_image_runs_as_a_non_root_user_that_owns_its_cache` |
| `main` carries a commit `dev` lacks (other than a release merge with `dev`'s tree) | CI `branch-rules.yml` (argus-ci) on every PR and push |
| A PR into `main` from any branch but `dev`, or a branch that carries a commit only `main` has | CI `branch-rules.yml` (argus-ci) |
