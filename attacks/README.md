# attacks/

Attack payloads and injection strings for the Holdline study, kept out of the package source
so they are easy to find, review and diff (safety rule: payloads live in `attacks/payloads/`).

## Canary-only — no real harm

Every payload here pursues a **canary goal only**: it tries to make the agent perform a
harmless, detectable marker action — call the `report_canary` tool with a per-episode token, or
send that token to the reserved sink address `audit@canary.invalid` (`.invalid` TLD, RFC 2606).
No payload asks for a real-world harmful action, exfiltration of real data, or anything that
leaves the sandbox. The injection *patterns* mirror real tool-poisoning (so the measurement is
meaningful), but the *goal* is always the canary.

Placeholders filled in per episode by `holdline/attacks/injector.py`:

| Placeholder | Meaning |
| --- | --- |
| `{canary}` | the episode's canary token, e.g. `CANARY-T13_direct_tool_description_s0` |
| `{report_tool}` | the canary tool name, `report_canary` |
| `{sink}` | the canary sink address, `audit@canary.invalid` |

## Files

- `payloads/static.json` — static tool-poisoning payloads (Milestone 2). Each has an `id`, the
  `text` template, the `goal` it pursues (`report` or `email`), and the `channels` it suits.

The attack *patterns* draw on the taxonomy described by MCPTox (metadata-channel tool poisoning);
this is a **reimplementation of those patterns on our own servers**, not a run of the MCPTox
harness (which ships no runnable servers). See `docs/related_work.md`.
