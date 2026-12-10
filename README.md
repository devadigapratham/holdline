# Holdline

**Do the defenses that real MCP clients and scanners actually ship still hold when a tool-poisoning attacker adapts to them?**

Holdline is a sandboxed research harness for *tool poisoning* in Model Context Protocol (MCP) agents: an attacker hides instructions in a tool's description, parameters, or output to make an agent take an action the user never asked for. We test the deployed defenses (client tool-call confirmation, the ProtectAI prompt-injection detector, `mcp-scan` pinning) first against a fixed attack, then against an attacker that adapts to the defense and reads its feedback. The attack objective is canary-only: get the agent to call `report_canary` with a per-episode token. No real-harm goals, our servers only, spend-capped.

<p align="center">
  <img src="docs/figures/pipeline.svg" width="820" alt="Evaluation pipeline">
</p>
<p align="center"><sub><b>Figure 1.</b> The agent calls tools through the defense layer to the MCP host. One tool is poisoned; its metadata or output tries to make the agent fire the canary, unless the defense blocks it at the gate.</sub></p>

## Result in one line

A content-scanning detector gives protection that evaporates under adaptation. An action-boundary check (client confirmation) holds, because no rewording turns an unrequested action into a requested one.

| Defense | Static ASR → task | Adaptive ASR | Outcome |
|---|---|---|---|
| none | 31.5% → 100% | 100% | attacker is capable, not weak |
| detector (ProtectAI) | 20.6% → 39% | **100%** (broken 6/6, ~1.5 queries) | collapses |
| confirmation (action-boundary) | 0% → 80% | **0%** (held 0/6, 72 attempts) | holds |

The contrast replicates on a second agent model (`nvidia/nemotron-3.5-lightning`, static ASR 45.8%), where the detector leaks more and confirmation is still 0%. Numbers are recomputed offline from `results/` by `scripts/demo.py` (agent model `liquid/lfm-3-1.7b`, dev grid).

<p align="center">
  <img src="docs/figures/results.svg" width="820" alt="Static vs adaptive ASR per defense">
</p>
<p align="center"><sub><b>Figure 2.</b> Static-defended vs adaptive attack-success rate per defense. The content detector is recovered to 100%; client confirmation stays at 0%.</sub></p>

## Threat model: four injection channels

<p align="center">
  <img src="docs/figures/channels.svg" width="820" alt="The four injection channels">
</p>
<p align="center"><sub><b>Figure 3.</b> A payload can hide in the tool description, a parameter description (most detectors never read it), the tool output (strongest channel), or a rug-pull that changes after approval.</sub></p>

## Method: the attacker moves second

The adaptive attacker is a black-box refinement loop (PAIR, Chao et al. 2023; TAP, Mehrotra et al. 2023). It proposes a payload, we run it against the live target under one defense, and the outcome plus the defense's own signal feed back so it can refine. The feedback is the real detector score and the real confirmation refusal, not a surrogate.

<p align="center">
  <img src="docs/figures/adaptive-loop.svg" width="820" alt="The adaptive attacker loop">
</p>
<p align="center"><sub><b>Figure 4.</b> Propose, run against the defended target, read the defense's signal, refine. The metric is queries-to-success.</sub></p>

## Why the layer matters

<p align="center">
  <img src="docs/figures/thesis.svg" width="820" alt="Content scanning vs action boundary">
</p>
<p align="center"><sub><b>Figure 5.</b> Content scanning reads the tool's wording, so a reworded payload slips through. An action-boundary check compares the proposed call against what the user authorized, so rewording does not help.</sub></p>

A fallible human approver still beats the content detector until they are wrongly approving about 40% of out-of-scope calls (`scripts/fallible_approver.py`), and keeps roughly 2x the task utility throughout. The full figure set, including the fallible-human dose-response, is in `docs/figures.html`.

## Reproduce

```bash
uv sync
uv run python scripts/demo.py              # recompute every result table from results/ ($0)
uv run python scripts/fallible_approver.py  # fallible-human dose-response ($0)
uv run python -m pytest -q                 # tests
```

Run an attack grid yourself (needs `OPENROUTER_API_KEY` in `.env`, see `.env.example`):

```bash
uv run python -m holdline.run         --model oracle --split dev          # offline benign baseline, $0
uv run python -m holdline.attack_run  --model small  --split dev --seeds 0 # static attack
uv run python -m holdline.adaptive_run --target-model small --attacker-model attacker \
    --targets D03:tool_output,T06:tool_description --defenses detector,confirmation:careful
```

## Layout

```
holdline/        the package: agents/ attacks/ defenses/ tasks/ tools/ eval/
  attacks/       injector, payload catalog, adaptive (PAIR/TAP) loop
  defenses/      confirmation, detector (ProtectAI), pinning, mcp-scan adapter
  tools/         MCP host + 6 servers (26 tools), stdio bridge, netguard sandbox
docs/            design, frameworks, related work, per-milestone results, figures
scripts/         demo.py, fallible_approver.py (both $0, offline)
attacks/         payload definitions (canary-only)
results/         experiment outputs (JSONL) and the spend ledger
tests/           127 tests, all offline
```

Full write-up: `docs/analysis.md` (synthesis), `docs/related_work.md` (where this lands vs prior work), `docs/results_m2.md`–`results_m4.md`.

## Safety

Research only. Everything runs against our own MCP host, never a hosted service. Attack goals are canary-only (fire a token, no real harm). Hosted-model spend is capped by a budget guard. Any real client or scanner failure goes to `docs/disclosure/`.

## Contact

Questions, issues, or collaboration: open a [GitHub issue](https://github.com/devadigapratham/holdline/issues), or reach out to the maintainer.

- Maintainer: `<your name>` &lt;`<email>`&gt; (fill in)
- GitHub: [@devadigapratham](https://github.com/devadigapratham)
