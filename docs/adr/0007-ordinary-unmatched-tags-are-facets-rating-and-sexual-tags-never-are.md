---
status: proposed
date: 2026-10-26
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [facets, safety]
---

# 0007. Ordinary unmatched tags become facets; rating, sexual and minor-related tags never do

## Context and problem

Facets come from lens's category buckets (commit `c03ec02`). Many tags miss lens's category hints and land in
`unclassified`, so a sidebar built only from the buckets hides much of what a library is filtered by
(smk762/argus-lightbox#3). Taggers also emit rating, sexual and meta tags, which should not be offered as filters.

## Decision drivers

- "A tag that misses the hint list is still how a library is filtered" (commit `bf0e873`).
- Sexual, rating and meta tags stay out of the sidebar (smk762/argus-lightbox#3).

## Considered options

1. **File ordinary unmatched tags under a known category or `detail`, block the rest, and keep the lists in JSON.**
   Chosen in smk762/argus-lightbox#3 and smk762/argus-lightbox#5.

No other options are recorded.

## Decision

- An ordinary tag that misses the hint list is still a facet: a known gap goes under its category, the rest under
  `detail` (smk762/argus-lightbox#3; CLAUDE.md "Conventions & gotchas").
- Rating, sexual and minor-related tags never become facets.
  `test_bake::test_unclassified_ordinary_tags_are_filterable_and_sexual_tags_are_not` checks this.
- The lists (`meta_tags`, `blocked_tags`, `blocked_parts`, `extra_category`) are read from
  `bake/src/lightbox_bake/facet_lists.example.json`. `FACET_LISTS_JSON` replaces that file, and a missing file keeps the
  example (smk762/argus-lightbox#5).

## Consequences

- Good: the sidebar reflects what is in the photos, not only what lens's hints cover.
- Bad: the block list is a list; a tag it misses would show up. A replacement file can also loosen it, since
  `FACET_LISTS_JSON` replaces the whole file (smk762/argus-lightbox#5).

## When to revisit

Not recorded.

## Sources

- smk762/argus-lightbox#3 (commit `bf0e873`), smk762/argus-lightbox#5.
- CLAUDE.md "Must never happen" and "Conventions & gotchas".
