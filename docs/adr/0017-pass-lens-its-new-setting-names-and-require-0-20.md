---
status: proposed
date: 2026-12-22
deciders: [smk762]
supersedes: [15]  # token-order decision only; the rest of ADR-0015 stands
superseded-by: []
tags: [compose, lens, settings]
---

# 0017. Pass lens only its `ARGUS_LENS_*` settings, and require lens 0.20 in Compose

## Context and problem

Lens 0.20 renamed its settings to `ARGUS_LENS_<NAME>` and reads the old names as aliases. `compose.yaml` and
`docker/lens-backend.sh` used the old names, and people have those in their `.env` files. Two old names also carried a
hazard: the bake read `LENS_API_TOKEN` before `ARGUS_LENS_API_TOKEN` (ADR-0015), while lens 0.20 reads them the other
way round, so two different values made lens refuse every caption.

## Decision drivers

- An existing `.env` keeps working, and renaming a setting in it doesn't caption the whole folder again.
- The value lens uses and the value in `CAPTION_CACHE_KEY` are always the same one.
- Lens and the bake always pick the same token.

## Considered options

1. **Fold each old name into the new one in `compose.yaml` (`${ARGUS_LENS_X:-${X:-}}`) and pass lens only the new
   name.** Chosen.
2. **Pass both names and let lens choose.** Rejected: the start script and the cache key would each need the same
   precedence rule, and lens logs a warning for every ignored alias.
3. **Keep the old names until lens drops them.** Rejected: it leaves the token mismatch, and lens warns on every start.

## Decision

- `compose.yaml` resolves every renamed setting once, new name first, for lens and for `CAPTION_CACHE_KEY`. The two
  containers get one token, as `ARGUS_LENS_API_TOKEN`.
- `docker/lens-backend.sh` reads and exports only the new names.
- `LENS_TAG` has to be 0.20.0 or later, because an older lens ignores the new names.
- `lens_auth_headers` asks for `ARGUS_LENS_API_TOKEN`, then `LENS_API_TOKEN`. This replaces the order in ADR-0015; the
  rest of that decision stands.

## Consequences

- Good: one precedence rule, in one file, checked by `test_rules`.
- Bad: a `.env` that pins `LENS_TAG` below 0.20.0 runs that lens with its own default backend. The CHANGELOG, README and
  `compose.yaml` say so; nothing stops it.

## When to revisit

When lens drops the old names: remove the fallbacks here too, in a release that says so.

## Sources

- argus-lens 0.20.0 CHANGELOG and `src/argus_lens/declared.py`; argus-cortex ADR-0010; #116; ADR-0015.
