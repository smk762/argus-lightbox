---
status: proposed
date: 2026-12-06
deciders: [smk762]
supersedes: []
superseded-by: []
tags: [docker, security]
---

# 0014. Publish the gallery and lens on loopback by default

## Context and problem

`compose.yaml` published both host ports on every interface: `${PORT:-3000}:3000` for the gallery and
`${LENS_PORT:-8100}:8100` for lens. The gallery serves the whole photo folder (by default `~/Pictures`) with no login.
Lens's `POST /caption` has no authentication, and it runs inference on the host's GPU or spends whatever provider keys
are set (`OPENAI_API_KEY`, `REPLICATE_API_TOKEN`, refine keys). So anyone on the same LAN or Wi-Fi could browse the
library or caption on the owner's account. The ai-code-auditor flagged both (packs `pack-argus-lightbox-e600b80d6b`,
`pack-argus-lightbox-34555d76a1` and `pack-argus-lightbox-9d720c3871`).

## Decision drivers

- A personal photo library should not be on the network unless its owner chooses that.
- Lightbox reaches lens as `http://lens:8100` on the compose network, so lens's host port only serves direct use,
  such as a suite service on another host.
- Opening a port to the network should stay a one-variable change, with no edits to the Compose file.

## Considered options

1. **Bind both ports to `127.0.0.1`, with `LIGHTBOX_BIND` and `LENS_BIND` to override.**
2. **Drop lens's host port entirely.** Rejected: iris's suite directory and other hosts' services may call lens on
   its host port (`argus.port: "8100"`), and those setups would then need an override file.
3. **Add authentication to the gallery server.** Rejected for now: `serve.py` is a small static server, and an
   authenticating reverse proxy already does this job better.
4. **Keep `0.0.0.0` and document a firewall rule.** Rejected: the unsafe default would stay.

## Decision

Both ports are published as `${LIGHTBOX_BIND:-127.0.0.1}:${PORT:-3000}:3000` and
`${LENS_BIND:-127.0.0.1}:${LENS_PORT:-8100}:8100`. Inside the container, lens still listens on `0.0.0.0`
(`docker/lens-backend.sh`) so the lightbox container can reach it.
`test_rules::test_compose_publishes_lens_and_the_gallery_on_loopback_unless_told_otherwise` enforces the defaults, and
INVARIANTS.md lists the rule.

## Consequences

- Good: a fresh `docker compose up` exposes nothing beyond the host.
- Bad: anyone who opened the gallery from a phone or another machine must now set `LIGHTBOX_BIND=0.0.0.0` (README,
  `.env.example`, CHANGELOG). A cross-host suite that calls lens needs `LENS_BIND=0.0.0.0`.

## When to revisit

When lens gains authentication on `POST /caption`, or the gallery gets a login of its own.

## Sources

- The ai-code-auditor packs listed above, and the PR that makes this change.
