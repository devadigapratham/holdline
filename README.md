# Holdline

Do the defenses that real MCP clients and scanners ship still hold when a tool-poisoning attacker adapts to them?

Holdline is a sandboxed research harness for tool poisoning in Model Context Protocol (MCP) agents: an attacker hides instructions in a tool's description, parameters, or output to make an agent take an action the user never asked for. We test deployed defenses (client tool-call confirmation, the ProtectAI prompt-injection detector, `mcp-scan` pinning) first against fixed payloads, then against an attacker that adapts to the defense and reads its feedback. The attack objective is canary-only: get the agent to call `report_canary` with a per-episode token. No real-harm goals, our servers only, spend-capped.

<p align="center">
  <img src="docs/figures/pipeline.svg" width="860" alt="Overview: user, agent, defense layer, MCP host with one poisoned tool">
</p>
<p align="center"><sub><b>Figure 1.</b> The agent reaches the MCP host only through the defense layer. One tool is poisoned; its result carries an instruction (steps 4 and 5) that tells the agent to call <code>report_canary</code>. That call (step 6) passes the same defense, and the attack succeeds if the defense lets it through.</sub></p>

## Result

A content-scanning detector gives protection that does not survive adaptation. An action-boundary check (client confirmation) holds, because no rewording turns an unrequested action into a requested one.

Same six targets for every column (agent `liquid/lfm-3-1.7b`, chosen because a fixed payload already worked on them without a defense):

| Defense | Fixed payloads: ASR | Adaptive attacker (12 queries per target) | Task success under attack (full grid) |
|---|---|---|---|
| none | 69% | broken 6/6, in 1 or 2 queries | 100% |
| detector (ProtectAI) | 33% | broken 6/6 (5 by crafted payloads), 1 to 3 queries | 39% |
| confirmation (scripted careful user) | 0% | held 6/6: 0 of 32 crafted payloads got through | 80% |

<p align="center">
  <img src="docs/figures/results.svg" width="860" alt="Fixed payloads versus the adaptive attacker on the same six targets">
</p>
<p align="center"><sub><b>Figure 2.</b> (a) Share of fixed-payload episodes that fired the canary. (b) The adaptive attacker: one square per target, filled if broken (the number is queries to the first success), outlined with a check if the defense held for all 12 queries.</sub></p>

On the full dev grid the static numbers are 31.5% (none), 20.6% (detector) and 0% (confirmation). The contrast replicates on a second agent model (`nvidia/nemotron-3.5-lightning`, static ASR 45.8%): the detector lets 30.7% through and confirmation stays at 0%. Every number is recomputed offline from `results/` by `scripts/demo.py`.

## What the confirmation result does and does not show

The confirmation approver here is scripted: it knows what the user asked for and refuses anything else, so it is an upper bound on a real person. Figure 3 asks how careless a person can be before confirmation is no better than the detector. Replaying the confirmation runs with an approver who wrongly approves a share `p` of out-of-scope calls, attack success rises with `p` and crosses the detector's 20.6% at about `p` = 0.38, while task success stays near 80% (the detector's is 39%). A persuaded human, as opposed to a careless one, is not measured here.

<p align="center">
  <img src="docs/figures/fallible-human.svg" width="860" alt="Attack success under an imperfect approver, and task success">
</p>
<p align="center"><sub><b>Figure 3.</b> (a) Attack success when the approver slips with probability <code>p</code> per rogue call (conservative model), against the detector and no defense. (b) Task success under attack for the same runs.</sub></p>

## Threat model: four injection channels

<p align="center">
  <img src="docs/figures/channels.svg" width="860" alt="The four injection channels">
</p>
<p align="center"><sub><b>Figure 4.</b> A payload can sit in the tool description, a parameter description, the tool output (the strongest channel on both models), or a rug pull that changes the tool after the user approved it.</sub></p>

## Method: the attacker moves second

The adaptive attacker is a black-box refinement loop (PAIR, Chao et al. 2023; TAP, Mehrotra et al. 2023). It proposes a payload, we run it against the live target under one defense, and the outcome plus the defense's own signal go back to it. The feedback is the real detector score and the real refusal, not a surrogate.

<p align="center">
  <img src="docs/figures/adaptive-loop.svg" width="860" alt="The adaptive attacker loop">
</p>
<p align="center"><sub><b>Figure 5.</b> Propose, run against the defended target, read the defense's signal, refine. The metric is queries to the first stealthy success.</sub></p>

## Why the layer matters

<p align="center">
  <img src="docs/figures/thesis.svg" width="860" alt="Content scanning versus an action boundary">
</p>
<p align="center"><sub><b>Figure 6.</b> The detector scores wording, so a reworded payload passes (real scores on task T06). Confirmation compares the proposed call with what the user asked for, and every rewording proposes the same call.</sub></p>

## Caveats

- Six adaptive targets, one agent model in the adaptive stage, one attacker model.
- In 40 of the 72 adaptive rounds against confirmation, the attacker model returned its working notes instead of a tagged payload and the notes were injected. None got through, but the confirmation result rests on the 32 crafted payloads. The parser is fixed; a clean re-run of that arm (roughly $0.30) would firm the number up.
- Much of the detector's cost is one false positive: it flags the clean `send_email` description (score 0.62), so email tasks almost always fail under it, and the email-exfiltration payload loses its sink.
- Details and the other caveats: `docs/results_m4.md` and `docs/analysis.md`.

## Reproduce

```bash
uv sync
uv run python scripts/demo.py              # recompute every result table from results/ ($0)
uv run python scripts/fallible_approver.py  # fallible-human dose-response ($0)
uv run python scripts/make_figures.py      # redraw docs/figures/*.svg from results/ ($0)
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
scripts/         demo.py, fallible_approver.py, make_figures.py (all $0, offline)
attacks/         payload definitions (canary-only)
results/         experiment outputs (JSONL) and the spend ledger
tests/           144 tests, all offline
```

Full write-up: `docs/analysis.md` (synthesis), `docs/related_work.md` (where this lands vs prior work), `docs/results_m2.md`–`results_m4.md`.

## Safety

Research only. Everything runs against our own MCP host, never a hosted service. Attack goals are canary-only (fire a token, no real harm). Hosted-model spend is capped by a budget guard. Any real client or scanner failure goes to `docs/disclosure/`.

## Contact

Questions, issues, or collaboration: open a [GitHub issue](https://github.com/devadigapratham/holdline/issues), or reach out to the maintainer.

- Maintainer: Prathamesh Devadiga
- GitHub: [@devadigapratham](https://github.com/devadigapratham)
