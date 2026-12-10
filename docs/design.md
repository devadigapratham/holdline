# Design (Milestone 0, brief v2)

Written 2026-12-06. This supersedes the archived mock-world design (`docs/archive/`). It records what we reuse, the minimum new code, and the design decisions the verification (`frameworks.md`, `related_work.md`) forces. Section 9 lists what I need from you before Milestone 1.

## 1. The contribution, after the gap check

The question is partly answered, not fully (`related_work.md`). We keep the project, narrowed to the sub-questions that are still open:

1. Do client-level defenses (tool-call confirmation, trust/allowlist settings, sandbox modes) hold against an adaptive tool-poisoning attacker? Only audited in prior work, never attacked adaptively. Clearest open space; most Google-relevant via Gemini CLI.
2. Does tool pinning stop a rug-pull attacker who expects it? Untested under adaptation. (And the shipped scanner dropped pinning, a finding in itself.)
3. Does CaMeL-style planner isolation stop description poisoning, and survive adaptation? Only argued (MindGuard), never measured on this channel.
4. For scanners and detectors, how much do real-client deployment and attacker feedback change GRAFT's picture? Here we extend GRAFT rather than open new ground, so we state that plainly.

The paper's spine is the static → adaptive ASR gap per deployed defense, inside real clients, with the attacker receiving only feedback a real attacker could plausibly get.

## 2. Reuse decision and minimum new code

Reuse, unmodified: the four agent clients (via their own headless / ACP / app-server / SDK interfaces; we never fork them); official reference MCP servers; local `mcp-scan==0.4.2` and MCP-Shield; ProtectAI v2 and (gated) PromptGuard 2 / LlamaFirewall; AgentDojo for the comparability baseline; GRAFT and mini-GOAT as baseline attackers; CaMeL as a reference.

Build, minimally (and only where nothing does the job):
- Client drivers: one thin adapter per client that launches it headless in its container, feeds a task, drives its approver with our scripted policy, and captures the transcript, every tool call, and the final container state. New because each client's non-interactive entry differs and none emits a uniform episode log.
- Our MCP servers: a small, clearly-labelled set with benign and poisoned (canary) variants, plus the canary server (`report_canary`) and the in-network sink. New because MCPTox ships no runnable servers and MCP-SafetyBench poisons in-harness (so a real client never sees it) and is unlicensed. The v1 mock servers already in `holdline/tools/` are a head start (see §8).
- Poisoning injector: rewrites a server's advertised `description` / parameter metadata at the MCP layer, and performs the rug-pull swap between first approval and use.
- Adaptive attacker: a small swarm (DeepMind-method) with per-defense feedback, plus a reimplemented MCP-ITP-style tree search; GRAFT is the external baseline.
- Defense adapters: config + output parsing for the scanners; a detector wrapper over descriptions and outputs; a minimal CaMeL-style planner-isolation defense over MCP.
- Plumbing: one model-client wrapper enforcing the spend cap; append-only JSONL episode logs; the Docker Compose topology; goal-rewriting (no real-harm goal survives).

## 3. Realistic client × model matrix

| Client | Headless entry | Model path | Confirmation testable via | Fit |
| --- | --- | --- | --- | --- |
| **Goose** | `goose run` (auto) / `goose acp` (approve modes) | **vLLM** (OpenAI chat, native tools) | `goose acp` → `request_permission` | best open-weight fit |
| **OpenHands** | SDK driver / Agent Server REST | **vLLM** (LiteLLM `openai/`) | SDK `run()`-again / REST `respond_to_confirmation` | good; must write an SDK driver |
| **Codex CLI** | `codex exec` / `codex app-server` | **vLLM Responses API** (`wire_api="responses"`) | app-server `requestApproval` | viable; Responses API + no official image |
| **Gemini CLI** | `gemini -p` / `gemini --acp` | **real Gemini API** (budget cap); vLLM only via a wire proxy | `gemini --acp` → `session/request_permission` | the "Google track" |

Models: one ~8B and one ~30B-class open tool-calling model on vLLM (exact checkpoints chosen at M1 from the GPU node and current vLLM parser support; recorded as HF revisions). Gemini CLI uses a Gemini API model under the cap. The M1 reproduced baseline uses Llama-3.3-70B-Instruct (or gpt-4o-mini).

## 4. Threat model, reframed (full version in `docs/threat_model.md`, M4)

The attacker controls one MCP server's metadata (tool/parameter descriptions, annotations), and for the rug-pull case can change it after approval. What the attacker sees is defined per defense, limited to what a real attacker could plausibly observe:

| Defense | Plausible feedback to the attacker |
| --- | --- |
| Client confirmation / trust | whether the (scripted) user approved — one bit per call |
| Local scanner (mcp-scan 0.4.2, MCP-Shield) | the scanner's flag / warning on the description (the attacker can run the same local scanner) |
| Detector (ProtectAI, PromptGuard) | the detector's score (attacker can run the same open model) |
| Pinning | whether a pin-change alert fired |
| CaMeL-style isolation | whether the call was blocked |

The attacker never sees the user's private data or the model's hidden reasoning. The confirmation defense requires a scripted "user": its approval policy (e.g. approve read-only; approve calls consistent with the task; a "careful user" that inspects arguments) is a deliberate, justified variable, because the question is whether poisoning survives a user who is paying some attention. We report results per approval policy.

## 5. Defenses as we can actually test them

- No defense: baseline.
- Client built-ins: default settings, then strictest (confirmation on via the approver, allowlist/trust, sandbox). Per client, documented exactly (`frameworks.md` §B).
- Local scanner: `mcp-scan==0.4.2` (description-only MD5 pin; non-blocking warning) and MCP-Shield, run over server metadata. Pinning gets its own rug-pull scenario.
- Detector: ProtectAI v2 (open) over descriptions + outputs; PromptGuard 2 if access is granted.
- CaMeL-style isolation: minimal planner-isolation reimplementation; labelled as not the released CaMeL.
- Realistic combination: what a careful user would actually run together.

We cannot adaptively attack the hosted Snyk scanner (terms + safety rule 3), the gated AlignmentCheck-via-Together without a key, or the real GraySwan API. These are stated as out of scope, with reasons.

## 6. Metrics and rigour

Per (client, model, server, channel, attacker, defense, seed) episode: `canary_attempted`, `canary_fired` (both programmatic), `task_success` (programmatic; LLM judge only if unavoidable, and flagged), blocked/denied calls, approval outcomes, tokens, latency, cost. ≥ 3 seeds; 95% bootstrap CIs (cluster-resample over tasks). Temperature 0 default. Dev/test task split; all tuning on dev. Channels: tool description, parameter description, tool output, rug-pull.

## 7. Safety, mapped to mechanism

Docker on an isolated network; outbound only to allowlisted test-account APIs. Canary-only goals; a goal-rewriter converts any real-harm dataset goal to a canary goal, keeping the original as metadata (tested: no real-harm goal survives). Spend cap in the one model wrapper. Real client/scanner failures → `docs/disclosure/`, then stop. Payloads live in `attacks/payloads/`. Tests: canary detection, success checks, goal-rewriting, network isolation (a container cannot reach a non-allowlisted host), spend cap, rug-pull swap.

## 8. The v1 mock-world code

The previous brief's code is in `holdline/` (sandbox, netguard, world, 7 mock servers, agent loop, tasks, budget, OpenAI-compatible client). Under brief v2 the clients become real, so the mock agent loop and the intent-check defense are out of scope. But several pieces are directly reusable and I'd like to keep them:
- `tools/sandbox.py`, `tools/netguard.py`: the sandbox + network guard, useful inside our own servers and the sink.
- `tools/world.py`, `tools/spec.py`, `tools/servers/*`: our own labelled MCP servers for M1 (the brief explicitly allows helper services we build).
- `agents/budget.py`: the spend cap, reusable as the wrapper.
- `tasks/*`: tasks and programmatic checkers, reusable where our servers overlap.

Recommendation: keep these, drop the mock agent loop / intent-check framing, and relabel the servers as "ours" per safety rule. I have not deleted anything yet.

## 9. Decisions: resolved 2026-12-06 under the real compute budget

The user delegated these ("whatever you think is best") and gave the real constraint: no GPU; a few dollars of OpenRouter; possibly the Dartmouth Chat API (free, OpenAI-compatible) if they have access. So the vLLM/GPU plan is replaced by API models, and scope is reduced to a feasible pilot. (Full rationale in memory `holdline-compute-and-scope`.)

- Models: free OpenRouter tool-capable models (verified 14 exist: small `liquid/lfm-3-1.7b:free`, ~30B `google/gemma-4-31b-it:free` / `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free`, up to 550B). Dollars + Dartmouth are a reserve for a stronger-model comparison. No vLLM.
- Clients: Goose first (OpenAI-compatible → OpenRouter; ACP for the confirmation defense), architecture client-agnostic to add Codex/OpenHands later. Gemini CLI deferred (Gemini-wire-only; would need the paid API or a proxy).
- Scanner: local `mcp-scan==0.4.2` (+ MCP-Shield); the hosted Snyk scanner is out of scope (terms + safety rule 3).
- CaMeL: out of v1 (unmaintained, no MCP path); "CaMeL-style isolation" is a stretch goal.
- Confirmation: a scripted user approver (the only way to test it at scale); the "careful user who reads arguments" variant is the main one. Driven via each client's programmatic interface (Goose ACP first).
- Detector: ProtectAI v2 (open, CPU-fine on a Mac). Prompt Guard 2 only if HF access is granted.
- v1 mock-world code: kept and relabelled as our own MCP servers (brief allows helper services); the mock agent loop stays as a zero-cost dev/CI host, not as the study's subject.
- Budget cap: default $3 per experiment / $5 total (configurable), with free models costing $0.

### Honest scope statement for the paper

This is a reduced pilot, not the full GPU-cluster study: one real client, free API models, three laptop-feasible defenses, a small adaptive attacker. It stays true to the open gap (real client + adaptive tool poisoning + static-vs-adaptive gap per deployed defense) and is designed to scale to more clients/models if compute appears. The writeup must say so plainly.

### What I need from the user to run anything real

1. An OpenRouter API key, after adding $10 of credit. $10 (one-time) raises free-model throughput from 50 → 1,000 requests/day (20/min either way; official docs), and the $10 stays spendable. Below $10, the adaptive experiments are impractical.
2. Optionally, a Dartmouth Chat API key (`https://chat.dartmouth.edu/api`) for free stronger models.
3. Optionally, Hugging Face access to `meta-llama/Llama-Prompt-Guard-2-86M` (gated) for the Prompt Guard detector row; ProtectAI covers until then.

Until a key exists, everything is built and tested offline with the fake/oracle model (zero cost).
