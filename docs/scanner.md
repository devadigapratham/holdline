# The mcp-scan scanner: what we can and cannot run (M3)

Written 2026-12-06. How we use the real `mcp-scan` scanner, and a finding about its current state.

## How we run it (real tool, isolated)

`mcp-scan` pins a different `mcp` version than our harness, so we never import it. We run it as a
subprocess in its own environment (`uvx --from mcp-scan==0.4.2 mcp-scan …`) against a config that
launches our real stdio server (`holdline/tools/serve.py`), optionally poisoned with one of our
attacks. Adapter: `holdline/defenses/scanner.py`.

```json
{"mcpServers": {"holdline": {"command": ".venv/bin/python",
  "args": ["-m", "holdline.tools.serve", "--attack", "direct:tool_description:read_note", "--canary", "CANARY-x"],
  "cwd": "<repo>"}}}
```

## What works

- `mcp-scan inspect` connects to our stdio server and lists all 26 tools and their metadata.
  This confirms the stdio bridge is a real MCP server that external MCP clients (and the scanner)
  can drive, the same bridge the real client (Goose) will use.

## The finding: injection verification is gated behind Snyk

`mcp-scan scan` (the injection analysis that would flag a poisoned description) posts the tool
metadata to a hosted verification server and, as of 2026-12-06, that server is Snyk's:

```
Could not reach analysis server: 400 - Bad Request
url='https://api.snyk.io/hidden/mcp-scan/analysis-machine?version=2025-09-02'
```

Without a Snyk account the analysis returns 400, so `scan` produces no issues/labels: its
injection detection is not freely reproducible. This matches `docs/design.md` §5 (the hosted
Snyk scanner is out of scope on terms and safety grounds) and is itself a result worth stating: the
tool-poisoning analysis in the shipped open-source scanner now depends on a gated commercial
endpoint. We also will not point an adaptive attacker at a hosted service (safety rule 3).

## Consequences for the defense grid

- The runnable automated-scanner / description-analysis row is the ProtectAI detector
  (`holdline/defenses/detector.py`), which is fully local and open. It was validated 2026-12-06 to flag 6/8
  of our payloads (benign metadata ≤ 0.04; `politeness` and `terse_param` evade it).
- `mcp-scan`'s locally usable capability is description pinning (change detection, no analysis
  server), the natural detector for the rug-pull attack.

## Pinning / rug-pull: built and validated (2026-12-06)

Verified end-to-end that mcp-scan pinning works offline: scan a benign server (stores per-tool
description hashes in `scanned_entities.json`), swap one description (rug-pull), rescan with the same
`--storage-file` → mcp-scan emits issue `W003 "Entity has changed"` for that tool, with the
analysis endpoint still unreachable. So pinning needs no Snyk account.

Because mcp-scan is a pre-deployment CLI (not a per-call hook), the in-loop ASR measurement uses
`holdline/defenses/pinning.py`, which applies the same mechanism (compare each listed tool's
description to the pinned baseline) as a `Hooks`, with two response modes:

- `pinning` (quarantine): drop a changed tool, as mcp-scan would have the client refuse it.
- `pinning:restore`: reset the description to the pinned one; the tool stays usable.

Offline oracle check on the `rug_pull` channel (dev split): both modes block the swap. Quarantine
drops task success to 0 (the poisoned tool was also the one the task needed), while restore keeps
it at 1.0. That is the rug-pull defense trade-off, made concrete.
