---
status: superseded
date: 2026-10-25
deciders: [smk762]
supersedes: []
superseded-by: [15]
tags: [bake, dependencies, suite]
---

# 0009. Read the lineage store with SQL, import cortex only for the blob store, and no lens server internals

## Context and problem

The `tape` bake reads a recorded pipeline run: the latest caption for each asset from cortex's lineage store, and the
image bytes from its blob store (commit `c03ec02`). The bake also uses lens's assembly to recompose captions. Both
packages have much more surface than the bake needs.

## Decision drivers

- Lens's replay backend already reads the lineage schema with SQL (`c03ec02` CLAUDE.md, "like lens's replay
  backend").
- Lightbox is not a pip package and only consumes lens and cortex output (CLAUDE.md "What this is").

## Considered options

1. **Join the documented lineage schema with SQL, take only the blob store from cortex, behind the `[tape]` extra.**
   Chosen in `c03ec02`.

No other options are recorded.

## Decision

- `sources.py`'s `tape_records()` runs one SQL query over the lineage tables and imports cortex only for the blob store,
  behind the `[tape]` extra. A blob miss falls back to the record's local URI (`c03ec02`).
- The bake imports none of lens's server or CLI internals, and nothing from cortex but the blob store.
  `test_rules::test_bake_imports_no_lens_server_internals_and_only_cortex_blobs` checks this (smk762/argus-lightbox#44).

## Consequences

- Good: the fixture and folder bakes need neither Postgres nor cortex's store layer, and lens's server can change
  without breaking the bake.
- Bad: the SQL depends on cortex's lineage schema, which no test here pins. A schema change breaks `make tape`, the
  one bake that needs `CORTEX_PG_URL` (CLAUDE.md "Layout").

## When to revisit

Not recorded.

## Sources

- Commit `c03ec02` and its CLAUDE.md "Layout" and "Conventions & gotchas".
- smk762/argus-lightbox#44 (the import check).
- CLAUDE.md "Must never happen" and "Conventions & gotchas".
