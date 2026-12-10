# Models

Written 2026-12-06. Under the real compute budget (no GPU; a few $ of OpenRouter; maybe free
Dartmouth) the workhorses are free, tool-capable models on OpenRouter, reached through the
existing OpenAI-compatible client (`holdline/agents/client.py`). See `docs/design.md` §9.

## Verified free + tool-capable OpenRouter models (2026-12-06)

Verification method: fetched the public catalog `GET https://openrouter.ai/api/v1/models`
(no key, no user data) and kept models that are free (`:free`, or $0 prompt and completion
price) and list `tools` in `supported_parameters`. 14 matched. The open-weight ones we
use as workhorses (registry name → model id, in `holdline/config.py`):

A catalog listing is not a guarantee of availability: free models share upstream capacity and
some return `429 "Provider returned error"` on nearly every request. We ran a one-request probe
per candidate (2026-12-06) and kept only models that answered and emitted a tool call. The
registry (`holdline/config.py`):

| Registry | Model id | Params / note | Probe 2026-12-06 |
| --- | --- | --- | --- |
| `small` | `liquid/lfm-3-1.7b:free` | ~1.7B — fast smoke tests | OK, tool-call ✓ |
| `mid` | `nvidia/nemotron-3.5-lightning:free` | fast, ~mid, 1M ctx | OK, tool-call ✓ |
| `large` | `nvidia/nemotron-3-ultra-550b-a55b:free` | 550B MoE — strongest free | OK, tool-call ✓ |
| `ernie` | `baidu/ernie-5.5-flash-preview:free` | alternate | OK, tool-call ✓ |
| `flint` | `recursive/flint-v1.1:free` | alternate | OK, tool-call ✓ |

Probe findings (why the registry looks like this):
- `google/gemma-4-31b-it:free` and `google/gemma-4-26b-a4b-it:free`: 429 on every request, even
  paced at 18/min with 5 retries. Too contended; dropped. (A full `mid` baseline on gemma-4-31b
  failed 12/12 with 429s before the swap, the signal that forced it.)
- `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free`: reachable but did not emit a tool call
  on the probe (reasoning-first); not used for the tool-calling baseline without more prompting.
- Non-open-weight aliases seen the same day (not used, for reproducibility): `openrouter/free`,
  `particle-ai/particle-1:free`, `scaledown/toolcall:free`, `stealth/tinsel-alpha`,
  `~recursive/flint-latest:free`.

Model ids and availability on OpenRouter change; re-run the probe
(`uv run python -m holdline.run --model small --tasks T01 --seeds 0` is a quick wire check) and
record the ids actually used in each result file.

## Throughput and cost

- Free models cost $0 per request and never touch the budget ledger.
- Daily free-tier limit: 50 requests/day under $10 of lifetime credit, 1000/day once ≥$10
  has been added (20 requests/min either way). Source: OpenRouter docs.
- A paid stronger-model comparison row is optional and bounded by the spend caps in
  `holdline/config.py` (default $3/experiment, $5 total).

## Dartmouth Chat (optional reserve)

OpenAI-compatible. The base URL that serves `/chat/completions` varies by account, so it is read
from `DARTMOUTH_BASE_URL` (see `.env.example`) rather than hardcoded. Not verified here; confirm
when a key is available.
