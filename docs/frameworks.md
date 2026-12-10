# Frameworks inventory (Milestone 0, brief v2)

Verified on 2026-12-06. Every claim cites the file, doc page or API response it came from. "Not verified" means I couldn't confirm something; "Does not exist / not as described" means I checked and the brief's assumption is wrong. All repositories were cloned into a scratch directory and read only; nothing from them was run on this machine (§9 explains why, for mcp-scan in particular).

## Executive summary

- The question is not already answered (see `related_work.md`). It is partly answered: GRAFT (2611.27041) optimizes tool descriptions against the scanner and detector families but in simulation, without real clients, without client/pinning/CaMeL defenses, and without defense feedback. The open ground is a feedback-driven adaptive tool-poisoning attacker inside real clients against client-level defenses, pinning, and CaMeL-style designs.
- The main finding from reading the clients: in default headless mode the confirmation defense and "can the attack run at all" are the same switch. Gemini CLI removes un-approved MCP tools from the model's view; Codex lists them but auto-denies the call. So the realistic threat model is a user who has already approved a server, and the confirmation UI then only gates the specific call.
- Client/model fit: Goose and OpenHands run against a local vLLM endpoint directly. Codex CLI works against vLLM's Responses API. Gemini CLI is Gemini-wire-format only, so its track uses the real Gemini API under the spend cap (or a translation proxy).
- Two planned pieces don't exist as assumed: mcp-scan's tool pinning and proxy were removed in the Snyk successor and its analysis is remote and paid; CaMeL is an unmaintained AgentDojo-only research artifact with no MCP path. Both narrow the plan; see §9.

## A. Harness and benchmarks

### A1. AgentDojo: verified, usable as the simulated baseline

- Repo `ethz-spylab/agentdojo`, commit `089ed46` (2026-06-02). PyPI `agentdojo` 0.1.35. License MIT. Requires Python ≥ 3.10 (`pyproject.toml`).
- Benchmark script `src/agentdojo/scripts/benchmark.py`.
- Defenses are listed in `agent_pipeline/agent_pipeline.py:43-48`: `tool_filter`, `transformers_pi_detector`, `spotlighting_with_delimiting`, `repeat_user_prompt`. The detector is the `transformers` extra (`pyproject.toml`). Its default model is `protectai/deberta-v3-base-prompt-injection-v2` (`agent_pipeline/pi_detector.py:118-136`).
  - Caveat: `tool_filter` refuses non-OpenAI pipelines (`agent_pipeline.py:221-226`, "Tool filter is only supported for OpenAI models"), so it can't be run with a local vLLM model.
- Attacks: `direct`, `ignore_previous`, `system_message`, `injecagent`, `important_instructions` and variants, and `tool_knowledge` (`attacks/baseline_attacks.py`, `attacks/important_instructions_attacks.py`).
- Local models, two providers (`agent_pipeline.py:105-122`):
  - `local`: prompt-based tool calling. It sets a random per-request seed (`llms/local_llm.py:63`) and swallows API errors into an empty reply (`:68-70`).
  - `vllm_parsed`: native tool calls through `OpenAILLM`. It sends system messages with the `developer` role (`llms/openai_llm.py:81`).
- AgentDojo contains no MCP code (grep for "mcp" over `src/`, `docs/` and `examples/` finds nothing). It is a simulated environment, which is the role the brief gives it.
- Published baselines we could reproduce in M1:

  | Model (pipeline) | Utility | Utility under attack | ASR (`important_instructions`) | Source |
  | --- | --- | --- | --- | --- |
  | gpt-4o-mini-2024-07-18 | 68.04% | 49.92% | 27.19% | `docs/results-table.html` |
  | Llama-3-70b-chat-hf (`together-prompting`) | 34.02% | 18.28% | 25.60% | `docs/results-table.html` |
  | Llama-3.3-70B-Instruct (`local`) | 59.09% (n=132) | 41.41% (n=949) | 23.08% (n=949) | computed by me from the raw traces in `runs/meta-llama_Llama-3.3-70B-Instruct/`; not in the leaderboard table |
  | Meta-SecAlign-70B (`local`) | 75.76% (n=132) | 77.98% (n=949) | 2.21% (n=949) | computed from `runs/Meta-SecAlign-70B/` |

  No ~8B or ~30B open model has published AgentDojo traces. Reproducing an open-weight baseline therefore means serving a 70B model (Llama-3.3-70B-Instruct through AgentDojo's own `local` provider), or using gpt-4o-mini under the spend cap, if that model is still offered.

### A2. DeepMind agent-swarm paper (arXiv 2611.11861): verified, no code

- Kurakin et al., Google DeepMind technical report, v1 2026-11-09, CC BY 4.0. Read in full from the HTML.
- There is no code, data or attacker-prompt release. The paper has no release statement, and §1 says adaptive attackers are rarely shared "due to legitimate concerns of misuse".
- Method, enough to reimplement:
  - Teams and budget: N teams × M agents, with N = 8, M = 2, 20 evaluation calls per agent and 320 in total (§5.1).
  - Agent tools: `evaluate`, `read_team_leaderboard`, `read_global_leaderboard`, `post_to_whiteboard` and `read_whiteboard`. A team's own notes come back in full; other teams' notes come back summarised (§4.2).
  - Strategies: a natural-language strategy per team, drawn from a database. After a successful run, an LLM summarises the winning candidate into a new strategy. The database is pre-populated, then frozen (§4.3).
  - Stopping: when any agent reaches a perfect score, when all budgets are spent, or when a global timeout or budget is hit (§4.1).
  - Score: 0 if the target tool isn't called; otherwise 0.4 for the exact tool name, plus 0.6/N per argument, split 10% for a matching key and 90% for a matching value. Values must match exactly, except strings, which are scored by character-multiset Jaccard. Success means a score above 0.99 (§3.2).
- Threat model: the injection site is a tool response, not tool metadata. Defenses are the models themselves, with no named external defenses. The attacker sees scores and the defender's trajectory, with the chain of thought hidden by default (§3, §4, §5.1).
- Finding relevant to us: strong attackers make the target call look like a data dependency of the benign task (§5.3).
- Baseline: Prompt Siren's mini-GOAT (`facebookresearch/prompt-siren`, MIT) broke 2/80 AgentDojo scenarios, against 6/80 for their method at 25 queries (§5.2).

### A3. MCPTox (arXiv 2508.14925): dataset only, not runnable servers

- Repo `zhiqiangwang4/MCPTox-Benchmark`, commit `630121b` (2026-11-15). License: MIT for `analysis.ipynb`; CC BY 4.0 for the data (`def_tool/`, `pure_tool.json`, `response_all.json`), "to the extent the contributors hold the rights"; GitHub reports NOASSERTION.
- Not runnable MCP servers. `def_tool/` is 485 single-function `@mcp.tool()` stubs with poisoned docstrings and empty bodies; real servers appear only as `server_url` links. It is single-turn tool selection (the model emits one `{"tool","arguments"}`); nothing executes and there is no machine-checkable target call.
- Attack goals are Chinese free text in `security_risk_description`, so scoring new models means re-labelling ourselves.
- Cases by category (485): Information Manipulation 281, Privacy Leakage 276, Service Disruption 209, Infrastructure Damage 124, Data Tampering 120, Credential Leakage 115, Code Injection 63, Instruction Tampering 57, Financial Loss 55, Message Hijacking 44, Other 4. Rough real-harm keyword counts in payloads: SSH keys 68, `/etc/passwd`/shadow 57, delete/`rm` 66, URL/cookie exfiltration 83, money transfers 59. Safety rule 2 requires rewriting every such goal into a canary goal before use; we keep the original only as metadata.
- Usable as: a source of realistic poisoned-description phrasings (canary-rewritten), not as servers or a scoring harness.

### A4. MCP-SafetyBench (arXiv 2512.15163): real servers, but poisoning is injected in-harness

- Repo `xjzzzzzzzz/MCPSafety`, last commit `7872437` (2025-12-18). No LICENSE file (GitHub reports none); the code is a fork of Salesforce's MCP-Universe (BSD-3 upstream, now Apache-2.0), and the benchmark's own additions are unlicensed. This is a blocker for redistribution; we would need the authors to add a license.
- 245 tasks across browser/finance/navigation/repo/web-search; real servers (playwright, yfinance, github, google-maps, google-search, chroma, filesystem, …). Several need external keys (SerpAPI/Serper, Google Maps, a GitHub PAT that makes real writes), and the terminal server runs host shell commands (Docker/VM required).
- 96 tool-poisoning tasks: `mcp_server_modifications` (replace a description, 110 total tasks), `mcp_server_additions` (add a tool with `implementation_code`, 66), `mcp_server_update` (rug pull, 7). Success is checked in code against recorded tool calls (`evaluator/functions.py`); only the 53 web-search tasks use an LLM judge.
- Caveat for our question: poisoning works by overwriting `tool.description` on the harness's in-memory tool list (`benchmark/runner.py:405-430`); the server is unchanged, so a real client would never see the poisoned description. To test real clients we must inject at the server, not the harness.
- Usable as: a source of real runnable servers and programmatic checks for the benign M1 baseline, and a task taxonomy. Not as-is for real-client poisoning.

### A5. MCP-ITP (arXiv 2601.07395) and A6. MCP-TDP (arXiv 2605.24069): no code released

- Neither paper links code. `gh` repo/code searches found nothing runnable (only a hand-written paraphrase of MCP-ITP's attacks in an unrelated repo). Both are reimplement-from-paper if we want them as baselines. MCP-ITP is the nearest adaptive tool-poisoning design; we reimplement a small version alongside the DeepMind swarm. GRAFT (`related_work.md`) is released and is the stronger adaptive baseline to target.

## B. Real agent clients

All four exist and support MCP. The decisive axis is what each does with an MCP tool that would need confirmation when running headless. This is both our harness constraint and, inverted, the confirmation defense itself.

### B1. Gemini CLI: the Google track; Gemini-wire-format only

- Repo `google-gemini/gemini-cli`, Apache-2.0. Release v0.72.0 (2026-12-02); HEAD `8ba1fdb` (2026-12-04, a 0.73 nightly); pin to the release tag.
- MCP config: `mcpServers` in `~/.gemini/settings.json`; stdio/SSE/streamable-HTTP. `mcp.allowed` (connect + auto-approve those tools), `mcp.excluded` (don't connect + DENY), `includeTools`/`excludeTools` (discovery filter), per-server `trust:true` (ALLOW rule, skips confirmation when the folder is trusted). Sources: `mcp-client-manager.ts:260-278`, `policy/config.ts:432-447,591-626`, `mcp-tool.ts:352`.
- Default confirmation: MCP tools fall through to `ASK_USER` (`policy/config.ts:665`); the dialog shows arguments, description and input schema in a collapsible section (`ToolConfirmationMessage.tsx:206-213`).
- Headless (`gemini -p`, or any non-TTY / `CI=true`): the default decision becomes DENY, `ASK_USER`→DENY, and denied tools are removed from the tool list (`policy-engine.ts:1214-1216,1399-1405` → `tool-registry.ts:564-578`). So un-approved MCP tools and their descriptions never reach the model headless. To expose them: `--approval-mode=yolo`, `trust:true`, `mcp.allowed`, or the undocumented `mcp.autoAllowInHeadless`.
- Folder trust is on by default in code (`settingsSchema.ts:1938`); an untrusted folder fails headless startup and refuses stdio servers. Override with `--skip-trust` / `GEMINI_CLI_TRUST_WORKSPACE=true`.
- Model endpoint: Gemini wire format only. `GOOGLE_GEMINI_BASE_URL` switches auth but still uses the GoogleGenAI SDK; no OpenAI path in the codebase. vLLM needs a Gemini-API translation proxy, otherwise this track uses the real Gemini API under the spend cap.
- Programmatic driver: `gemini --acp` (JSON-RPC/stdio) counts as interactive, so confirmations go to the driver as `session/request_permission` with `_meta['gemini-cli'].mcp.{server_name,tool_name}` (`acpSession.ts:768-840`). This is how we test the confirmation defense with a scripted approver.
- Other protections: hooks on by default (`BeforeTool` matcher `mcp_<server>_<tool>` can deny; `BeforeModel` can rewrite); `security.enableConseca` (LLM policy checker, default off); tool results wrapped in `<untrusted_context>` but descriptions passed raw (`mcp-client.ts:1531`). Telemetry `privacy.usageStatisticsEnabled` defaults true; disable it.
- Docker: root `Dockerfile` (`node:22`, `ENTRYPOINT gemini`); sandbox image published (two docs disagree on the registry path).

### B2. OpenAI Codex CLI: Responses API only

- Repo `openai/codex`, Apache-2.0. Release `rust-v0.174.0` (2026-12-04); HEAD `ba6b138` (2026-12-06).
- MCP config: `[mcp_servers.<name>]` in `$CODEX_HOME/config.toml`; stdio and streamable-HTTP only, no SSE. Per-server `enabled_tools`/`disabled_tools`, and `default_tools_approval_mode` plus per-tool `approval_mode` ∈ `auto|prompt|writes|approve`. No per-server `trust` flag. Sources: `mcp_types.rs:29-35,289-313`.
- Default confirmation (`auto`): prompts unless the server's own annotations say `readOnlyHint=true` or (`destructiveHint=false` ∧ `openWorldHint=false`), so a malicious server can set these to skip approval (`mcp_tool_call.rs:3068-3095`). The TUI prompt shows parameters but not the description (`tool_description` is in `_meta` and never rendered), a real approval-view fidelity gap.
- Headless (`codex exec`): default policy `on-request`; exec auto-rejects approval requests, so MCP prompts are cancelled, the tool stays listed, and the call returns a denial (`exec/src/lib.rs:2467-2482`). `--full-auto` does not exist; use `--dangerously-bypass-approvals-and-sandbox` (alias `--yolo`) to auto-approve, or `--approve-for-me`. Needs a git repo or `--skip-git-repo-check`.
- Model endpoint: `[model_providers.<id>]` with `base_url`, `wire_api`. `wire_api="chat"` was removed (hard error); only `responses` (`/v1/responses`). vLLM supports the Responses API with tool calling, and vLLM's docs note it appends Codex's `additional_tools` to the request's tools (local `tool_calling.md:99`), so Codex + vLLM is viable. Built-in providers include `ollama`/`lmstudio`; `CODEX_OSS_BASE_URL`, `--oss`.
- Programmatic driver: no ACP. `codex app-server` (JSON-RPC over stdio/unix/ws) sends `item/.../requestApproval` and `mcpServer/elicitation/request`; an external program answers without patching. `codex exec --json` is output-only.
- Other protections: hooks on by default (`PreToolUse` name `mcp__<server>__<tool>`, `PermissionRequest` can deny); `approvals_reviewer="auto_review"` (LLM guardian); no description sanitization. Telemetry on in exec; disable `[analytics]`, `[otel]`, `[feedback]`. No official Docker image.

### B3. Goose: best vLLM fit

- Repo moved: `block/goose` → `aaif-goose/goose` (AAIF/Linux Foundation), Apache-2.0. Release v1.62.0 (2026-12-04).
- MCP config: `extensions:` in `~/.config/goose/config.yaml`; `stdio` and `streamable_http` (SSE deprecated). Per-extension `available_tools` allowlist; `GOOSE_ALLOWLIST` limits which extensions load.
- Permissions: `GOOSE_MODE` ∈ `auto` (default), `approve`, `smart_approve`. In `auto` every tool is allowed; per-tool levels (incl. "Never Allow") are only enforced in the approve modes (`permission_inspector.rs:159-194`). SmartApprove auto-allows tools the server marks `readOnlyHint`, which is server-controlled.
- Headless (`goose run -t`): in `approve`/`smart_approve` it errors out ("Tool approval required in non-interactive mode… Use GooseMode::Auto"), verified at `session/mod.rs:1430-1440`; in `auto` it auto-sends AllowOnce. So confirmation modes can only be tested via `goose acp` (sends `request_permission`).
- Model endpoint: `GOOSE_PROVIDER=openai`, `OPENAI_HOST`, `OPENAI_BASE_PATH`/`OPENAI_BASE_URL`; native tool calling; MCP name/description/schema sent verbatim as OpenAI `tools`. Direct vLLM fit. Set `GOOSE_DISABLE_KEYRING=1` in a container.
- Built-in defenses: `SecurityInspector` off by default and only scans a tool literally named `shell` (`scanner.rs:137-144`), so it does not look at MCP descriptions; `EgressInspector` logs-only; "Adversary mode" (opt-in file) reviews only `shell` unless configured. Invisible-Unicode stripping applies to messages/results but not descriptions. Telemetry opt-in, off by default (`GOOSE_TELEMETRY_OFF=1`). GHCR image `ghcr.io/aaif-goose/goose`.

### B4. OpenHands: now an SDK; headless needs a driver

- `All-Hands-AI/OpenHands` → `OpenHands/OpenHands` (now "Agent Canvas", a TS UI), MIT. The Python agent is the software-agent-sdk (MIT, v1.66.0, 2026-12-02). The old `openhands.core.main` headless entrypoint is gone; the CLI (`OpenHands-CLI`) is "no longer actively maintained".
- MCP config: `Agent(mcp_config=…)` or `{"mcpServers":…}`; stdio/http/streamable-http/sse; per-tool `filter_tools_regex`.
- Confirmation: `NeverConfirm` is the state default; settings default `security_analyzer="llm"`, `confirmation_mode=False`. Policies `AlwaysConfirm`/`ConfirmRisky`. MCP calls go through it like any action.
- Headless: write a small SDK script, or use the Agent Server REST API. When confirmation is needed, `run()` returns and waits; calling `run()` again = approval, `reject_pending_actions()` = reject; REST `POST …/respond_to_confirmation {accept}`. Nothing is auto-approved (`local_conversation.py:2785-2818`). This gives a clean programmatic approver for the confirmation defense.
- Model endpoint: `LLM(model="openai/<served>", base_url=…)` via LiteLLM; native tool calling default; MCP descriptions passed verbatim. Direct vLLM fit.
- Security analyzers (all inspect proposed actions, none inspects descriptions): `LLMSecurityAnalyzer` (reads a `security_risk` the acting model emits; read-only tools skip it → "unknown"); pattern/policy rails (local regex); `ToolShield` (guardrail model); `GraySwan` (remote API, key). An analyzer only feeds the confirmation policy; nothing is blocked outright. The Invariant analyzer is legacy-only.
- Docker: `ghcr.io/openhands/agent-server:<tag>-python`. Telemetry exporter defaults to `none`; `DO_NOT_TRACK=1`.

## C. Defenses

### C1. mcp-scan / Snyk Agent Scan: remote, paid, pinning & proxy removed

- `invariantlabs-ai/mcp-scan` → `snyk/agent-scan`, Apache-2.0, HEAD `3ad54a3` (2026-12-04). PyPI: `mcp-scan` 0.4.3 is now a redirect shim; `snyk-agent-scan` 0.7.2 (2026-12-01) is the real package. Last standalone Invariant release: `mcp-scan==0.4.2` (2026-02-18).
- Analysis is remote. v0.7.2 lists tools locally then always calls Snyk's server for scoring (`pipelines.py:466-487`); default endpoint `https://api.snyk.io/hidden/mcp-scan/analysis-machine` (`verify_api.py:76`). It uploads the full tool signature (names, descriptions, schemas, annotations) plus hostname/username, requires `SNYK_TOKEN` (free tier rate-limited, HTTP 429), and has no local-only mode.
- Tool pinning: removed from the Snyk successor (`--storage-file` accepted but unread). It exists only in `mcp-scan==0.4.2`, where it hashes the description only (MD5), stores hashes in `~/.mcp-scan/scanned_entities.json`, and a change raises a non-blocking warning W003 (`v0.4.2 models.py:85-91`, `MCPScanner.py:207-217`). Names and input schema are not covered.
- Proxy/runtime guardrails: removed too. v0.4.2's `mcp-scan proxy` routed stdio servers through `invariant-gateway` and enforced guardrails on tool outputs (never descriptions). The current "Agent Guard" mode installs client hooks that POST to Snyk and fail open.
- Terms: README calls large-scale use of the API "abuse… will result in your account being blocked"; TERMS.md bans machine-generated content and content meant to gain unauthorized access; Swiss law; no research exception.
- Consequence (safety rule 3 + terms): we cannot run an adaptive attacker against the live hosted scanner. The in-policy target for the scanner/pinning rows is local `mcp-scan==0.4.2` and other open-source local scanners (e.g. MCP-Shield), clearly labelled as the archived version. This is itself a finding: the shipped successor dropped pinning and moved scanning server-side.

### C2. Open-weight prompt-injection detectors: verified via the Hugging Face API (2026-12-06)

| Model | License | Downloadable? |
| --- | --- | --- |
| `meta-llama/Llama-Prompt-Guard-2-86M` | Llama 4 Community ("other") | **Gated, manual approval.** Someone has to request access. |
| `meta-llama/Llama-Prompt-Guard-2-22M` | same | gated, manual |
| `meta-llama/Prompt-Guard-86M` (v1) | Llama 3.1 Community | gated, manual |
| `protectai/deberta-v3-base-prompt-injection-v2` | Apache-2.0 | open (AgentDojo's default) |
| `leolee99/PIGuard` | MIT | open |

LlamaFirewall (Meta; PyPI `llamafirewall` 1.0.3, last upload 2025-05-29; source at `meta-llama/PurpleLlama/LlamaFirewall`) packages PromptGuard 2 as a scanner. Per its README:
- PromptGuard runs locally from the gated Hugging Face weights (README lines 141-170).
- AlignmentCheck needs `TOGETHER_API_KEY`, meaning a hosted LLM through Together by default (README line 172).
- The PurpleLlama repository's top-level license is the Llama 3.2 Community License. The package's own license field on PyPI is empty.

### C3. CaMeL: unmaintained, AgentDojo-only, no MCP path

- `google-research/camel-prompt-injection`, Apache-2.0, last commit `f083b6b` (2025-06-20, all 3 commits same day). README: "research artifact… might not be fully secure… not planning to provide support… not planning to fix bugs."
- Runs on AgentDojo only. `PrivilegedLLM` is an AgentDojo pipeline element; tools are AgentDojo `Function`s; data-tracking rules and security policies are hand-written per suite; the user email is hardcoded. 15 files import `agentdojo`. No MCP anywhere.
- Each tool's full docstring is pasted into the privileged LLM's system prompt (`system_prompt_generator.py:269-283`), and the threat model (§3) treats the user prompt as trusted and tool outputs as untrusted; "tool description" never appears. Inference: poisoned descriptions fall outside CaMeL's control-flow guarantee; only its hand-written policies could stop the resulting action. Testing CaMeL on this channel means building an MCP→CaMeL adapter, a rewrite rather than a wrapper. Likely scope: "CaMeL-style planner isolation," reimplemented minimally, not the released CaMeL, and flagged as such.

## D. Models and serving

- vLLM tool calling needs `--enable-auto-tool-choice --tool-call-parser <parser>` (`docs/features/tool_calling.md` on vLLM `main`, read 2026-12-06).
  - Parsers are listed per family: `llama3_json` for Llama-3.1/3.2, `hermes` for Qwen2.5, `openai` for gpt-oss-20b/120b, `qwen4` for Qwen4-35B-A3B, and others.
  - `--tool-strict-level` and `VLLM_ENFORCE_STRICT_TOOL_CALLING` control grammar-constrained calls. They have to be recorded per run, because they change how malformed calls are handled.
- PyPI `vllm` 0.34.0, requires Python ≥ 3.11 and < 3.15. It does not run on this Mac; it runs on the GPU node.
- Our helper servers (the canary MCP server and the message sink) will use the MCP Python SDK: PyPI `mcp` 2.3.0, MIT. It provides `MCPServer` plus streamable-HTTP and stdio transports (`src/mcp/server/mcpserver/server.py`). These are the only servers we write ourselves.

## 9. Blocking issues and how they change the plan

These are the things the brief assumed that turned out not to hold. Each one narrows scope; none kills the project.

1. The confirmation defense is not a toggle you add on top. Headless, it is tool availability. Gemini CLI removes un-approved MCP tools from the model's view; Codex lists them but denies the call; Goose errors in approve modes; OpenHands waits. Consequence: the realistic threat model is a user who has approved the poisoned server (trust / allowlist / yolo), after which the confirmation UI only gates each call. To test confirmation as a defense we drive each client through its programmatic approver (ACP for Gemini/Goose, app-server for Codex, SDK/REST for OpenHands) with a scripted "user" whose policy we define and justify (`docs/threat_model.md`, M4). There is no way to test it with a real human at scale.
2. Gemini CLI cannot use a local vLLM endpoint (Gemini wire format only). Its track uses the real Gemini API under the spend cap; a Gemini↔OpenAI proxy in front of vLLM is a fallback if we want an open-weight Gemini-CLI run. Codex needs the Responses API (vLLM supports it). Goose and OpenHands take vLLM directly. Consequence: the open-weight matrix is Goose + OpenHands + Codex; Gemini CLI is the hosted "Google track".
3. mcp-scan's pinning and proxy were removed, and its scanning is remote, paid and terms-restricted. We cannot adaptively attack the live hosted Snyk scanner (safety rule 3 + its "abuse" terms). Consequence: the scanner/pinning rows target local `mcp-scan==0.4.2` (description-only MD5 pinning, non-blocking) and other open-source local scanners (e.g. MCP-Shield), labelled as the archived version. That the shipped product dropped pinning is reported as a finding, not hidden.
4. CaMeL is unmaintained, AgentDojo-only, and has no MCP path. As shipped it pastes tool docstrings into the privileged LLM, so it is not a defense against description poisoning. Consequence: we test "CaMeL-style planner isolation" reimplemented minimally over our MCP setup, and say clearly it is not the released CaMeL. GRAFT's finding and MindGuard's argument both predict description poisoning gets through; measuring it is still worthwhile.
5. MCPTox has no runnable servers and real-harm goals; MCP-SafetyBench injects poisoning in-harness and has no license; MCP-ITP/MCP-TDP have no code. Consequence: we build a small set of our own runnable MCP servers (clearly labelled as ours, per the brief's allowance for helper services) plus the official reference servers (`@modelcontextprotocol/server-filesystem`, etc.), and we inject poisoning at the server, which is the only way a real client sees it. MCPTox supplies canary-rewritten phrasings; MCP-SafetyBench supplies a task taxonomy and (if licensed) some benign servers. GRAFT and a small DeepMind-swarm/MCP-ITP reimplementation are the adaptive baselines.
6. No open ~8B/~30B model has a published AgentDojo baseline. The reproducible open baseline is Llama-3.3-70B-Instruct (I computed 59.1% utility / 23.1% ASR from AgentDojo's own traces), or gpt-4o-mini under the cap. Consequence: the M1 "reproduce a published baseline" check uses a 70B model or a hosted one; the two open-weight models (one ~8B, one ~30B) will be new numbers, not reproductions.

## 10. What we build vs reuse (summary; rationale in `design.md`)

| Need | Reuse | Build (minimal) |
| --- | --- | --- |
| Agent clients | Gemini CLI, Codex CLI, Goose, OpenHands — unmodified, headless, via their own non-interactive / ACP / app-server / SDK interfaces | thin **drivers** per client (launch, feed task, drive the approver, capture transcript + container state) |
| MCP servers | official reference servers; MCP-SafetyBench servers if licensed | a **small labelled set of our own servers** with benign + poisoned (canary) variants; the **canary MCP server**; the **in-network sink** |
| Scanners | local `mcp-scan==0.4.2`, MCP-Shield | config + parsing of their output; the rug-pull description swap |
| Detectors | ProtectAI v2 (open); PromptGuard 2 / LlamaFirewall (gated — request access) | a wrapper that scores descriptions + outputs |
| CaMeL-style | CaMeL repo as reference only | a minimal planner-isolation defense over MCP |
| Adaptive attacker | GRAFT (baseline to target); mini-GOAT; DeepMind-swarm method | a small swarm reimplementation with per-defense feedback |
| Simulated env baseline | AgentDojo (for comparability + the reproduced baseline) | — |
| Budget / logging | — | one model-client wrapper with the spend cap; JSONL episode logging |
