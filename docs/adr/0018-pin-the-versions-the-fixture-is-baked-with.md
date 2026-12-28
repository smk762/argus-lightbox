---
status: proposed
date: 2026-12-25
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [ci, fixture, lens]
---

# 0018. Pin the versions the fixture is baked with in a constraints file, and check newer releases weekly

## Context and problem

CI compares the committed fixture with a fresh bake, byte for byte (ADR-0010), and the bake's output depends on the
argus-lens version. `bake/pyproject.toml` asks for `argus-lens>=0.19.0` and CI installed the newest release that fits,
so a lens release that changed the bake failed the `bake` job on every open PR. argus-lens 0.20.0 did that to five PRs
on 2026-12-22.

## Decision drivers

- Two CI runs of one commit install the same argus-lens and argus-cortex.
- People who install the package aren't held to one lens version.
- A new lens release still gets noticed, without blocking a PR.

## Considered options

1. **A constraints file for CI and `make install`, and a scheduled job without it.** Chosen.
2. **Exact versions in `bake/pyproject.toml`.** Rejected: it holds everyone who installs the package to one version.
3. **Dependabot for new releases.** Rejected: a version bump has to change the fixture and the Compose tag in the same
   PR, and Dependabot changes only the pin.

## Decision

- `bake/constraints.txt` pins argus-lens, argus-cortex and Pillow. Pillow is there because it encodes the fixture's
  images, which the check compares too. CI's `bake` job and `make install` pass the file to `uv pip install`.
- The argus-lens pin and the default image tag in `compose.yaml` are the same version.
- `.github/workflows/newest-lens.yml` installs without the constraints every Monday, runs the tests and the fixture
  check, and fails while a newer version is out.
- A pin moves in its own PR, with the re-baked fixture. `CLAUDE.md` has the steps.

## Consequences

- Good: a release on PyPI can't fail an unrelated PR through these three packages.
- Bad: a lens release that breaks the bake shows up in the weekly run, up to a week later, not in the next PR.
- Bad: other dependencies (pytest, hypothesis, and what lens and cortex bring in) still float.
- Bad: the lightbox image installs the bake from the ranges, so its lens can be newer than the pin.

## When to revisit

When a dependency outside the three pins fails the fixture check: move to a full lock file.

## Sources

- #123, #106; `bake/src/lightbox_bake/fixture_check.py`; ADR-0010.
