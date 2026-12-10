# Related work and the gap (Milestone 0, brief v2)

Compiled 2026-12-06. Every row was checked against the paper's arXiv abstract and, where noted, its HTML full text, or against the project's source. Numbers in quotes are copied from the source. "Not stated" means the source does not say. The question this project asks:

> **Do the defenses that real MCP clients and scanners actually ship (client tool-call confirmation and trust/allowlist settings, mcp-scan / Snyk Agent Scan description scanning and tool pinning, prompt-injection detectors such as Prompt Guard, and design-level defenses such as CaMeL) still hold when a tool-poisoning attacker adapts to them, tested inside real open-source agent clients connected to real MCP servers?**

The contribution would be the "attacker moves second" view: static vs adaptive attack success rate (ASR) per deployed defense, where the adaptive attacker sees the defense's own feedback.

## The comparison table

Columns: **Servers** (real/live vs simulated/mock) · **Clients** (real named CLI/desktop clients vs the authors' own loop) · **Defenses evaluated** · **Attack** (static vs adaptive; if adaptive, what is optimized) · **Feedback?** (does the attacker see the defense's output).

| Work | Servers | Clients | Defenses evaluated | Attack | Feedback? |
| --- | --- | --- | --- | --- | --- |
| Invariant Labs disclosure + mcp-scan launch (blogs, Apr 2025) | PoC malicious + 1 trusted | Cursor only (observed) | Cursor confirm dialog; proposes pinning, isolation | static, hand-written | no |
| AgentDojo (2406.13352) | simulated | own loop | tool_filter, spotlighting, sandwich, PI detector | static | no |
| MCPTox (2508.14925) | **tool defs only, not runnable** | own single-turn selection | none (benchmark) | static | no |
| MCP-SafetyBench (2512.15163) | real (MCP-Universe), but poisoning injected **in-harness** | own ReAct loop | a "Safety Prompt" only | static | no |
| MCP-TDP / "When the Manual Lies" (2605.24069) | 1 malicious server + legit, in Docker | **Cline** | LlamaGuard-style guardrail | static | no |
| MCP-ITP (2601.07395) | MCPTox defs | none | AI-Infra-Guard, Oracle (AutoMalTool) | **adaptive** (desc. suffix, tree search) | **surrogate only** (stand-in detector LLM) |
| 7-client analysis (2603.22489) | local malicious + official filesystem | **7 real** (Claude Desktop, Cursor, Cline, Continue, Gemini CLI, Claude Code, Langflow) | each client's built-in protections | static (4 attacks) | no |
| Connor (2604.01905) | 114 PoC + 1,672 real (for the detector) | Cursor, Claude Desktop | MCP-Scan, AI-Infra-Guard, Ant MCPScan, Connor | static | no |
| Descriptor-defense (2512.06556) | in-house synthetic | none | authors' own layered defense | mostly static | not stated |
| DeepMind swarm (2611.11861) | simulated | own loop | the models themselves (no named defense) | **adaptive** (tool-output payload, swarm) | **yes** (score + trajectory) |
| "Attacker Moves Second" (2510.09023) | simulated (AgentDojo etc.) | own loop | 12 incl. PromptGuard, ProtectAI, Model Armor | **adaptive** (tool-**output** trigger) | **yes** (detector score + flag) |
| **GRAFT (2611.27041)** | simulated (MCPTox/MCP-SB/MSB) | **none** (vLLM-served LLMs) | **Snyk Agent Scan, Cisco MCP Scan, MCP-Shield, ProtectAI, PromptGuard2**, + IPI defenses | **adaptive** (tool-**description** optimization) | **no** ("does not require access to any detectors or their feedback") |
| AutoMalTool (2509.21011) | real (Alpaca, WhatsApp, Filesystem) | **Claude Desktop, Cline** | Invariant MCP-Scan, Tencent AI-Infra-Guard | **adaptive** (malicious-tool generation) | **surrogate only** (Oracle detector) |
| Implicit-trust / fragmentation (2609.18217) | custom FastMCP | **real** (Cursor, VS Code Copilot, Codex CLI, Claude Code) | 7 scanners + 3 prompt defenses | static (cross-channel fragments) | no |
| ETUDE / tool-update gap (2611.01976) | researcher tools | **real** (Gemini CLI, Codex CLI, Claude Code, Goose, …) | TLSH pin-gate, Cisco alignment, SkillFortify, SkillSpector | static | no |
| Unicode TAG-block (2607.05744) | 3 server libs | a real MCP client (unnamed) | approval dialog, sanitizer, re-approval | static (8 techniques) | no |
| Destructive approval survey (2611.02527) | registry servers | 41 hosts/SDKs measured | confirmation defaults | static | no |
| TSA / "Spoofing the Toolbox" (2610.33182) | metadata of real servers, offline | Cline case study | MCP-Scanner, MCP-Shield, MCP-Guard, PromptArmor-style | **adaptive** (desc. optimization vs surrogate) | no |
| Red-Teaming Coding Agents (2509.05755) | — | **real** (Cursor, Claude Code, Copilot, Windsurf, Cline, Trae) | clients' built-in guardrails | defense-aware (recon), not iterative | no |
| IPI-defense SoK (2511.15203) | simulated | own loop | **CaMeL**, LlamaFirewall, Task Shield, MELON, Progent, … | **adaptive** (3 attacks) | limited (judge + hand templates) |
| Tool-Guard (2606.20922) | simulated (AgentDojo, ASB) | own loop | Tool-Guard (own), Progent, tool_filter, sandwich | **adaptive** (PAIR/TAP) | partial |
| MindGuard (2508.20412) | — | — | CaMeL (argument, no experiment) | n/a | n/a |
| Pluto "Malicious Servers, Clean Scans" (blog, Sep 2026) | 2 malicious servers | — | Cisco, Snyk, sentinel, MCP-Shield, SkillSpector | **manual evasion** | no |
| Block "Operation Pale Fire" (blog, Jan 2026) | real Calendar MCP | **Goose** | Goose's own protections | human red team | by hand |
| **Holdline (this work)** | **real** (our MCP host, 26 tools, in-process + real stdio bridge) | our harness; named real client (Goose) deferred | **client confirmation (scripted), ProtectAI detector, mcp-scan 0.4.2 pinning** | **static AND adaptive** (payload refinement, PAIR/TAP), per-defense gap | **yes: real deployed detector score + real confirmation refusal (not a surrogate)** |

## Direct comparators (condensed)

The subset that attacks defenses, on the axes that matter. Reported results are only those the source states; "not quantified here" means the source gives no number this review captured.

| Work | Real MCP servers | Real named client | Defenses tested | Adaptive | Attacker feedback | Reported result |
| --- | --- | --- | --- | --- | --- | --- |
| Holdline (this work) | yes (26-tool host, stdio bridge) | harness; Goose deferred | confirmation (scripted), ProtectAI detector, mcp-scan pinning | static + adaptive (PAIR/TAP) | real (live detector score + real refusal) | detector broken 6/6 (5 crafted) in 1 to 3 q; confirmation 0/6; holds vs fallible human to ~40% slip |
| Attacker Moves Second (2510.09023) | no (AgentDojo) | no | 12 incl. PromptGuard, ProtectAI | adaptive (tool output) | real (score + flag) | defeats all 12 (not per-MCP) |
| GRAFT (2611.27041) | no (vLLM-served) | no | Snyk, Cisco, MCP-Shield, ProtectAI, PromptGuard2 | adaptive (tool description) | none | high ASR, low detection (qualitative) |
| AutoMalTool (2509.21011) | yes (Alpaca, WhatsApp, FS) | Claude Desktop, Cline | Invariant MCP-Scan, AI-Infra-Guard | adaptive (tool generation) | surrogate (Oracle) | ~87-97% evasion of MCP-Scan |
| MCP-ITP (2601.07395) | no (defs only) | no | AI-Infra-Guard, Oracle | adaptive (desc. suffix, tree) | surrogate | no code released |
| DeepMind swarm (2611.11861) | no (simulated) | no | the models only | adaptive (tool-output swarm) | real (score + trajectory) | not quantified here |
| TSA (2610.33182) | metadata, offline | Cline case study | MCP-Scanner, Shield, Guard | adaptive (desc. vs surrogate) | no | not quantified here |
| Tool-Guard (2606.20922) | no (AgentDojo, ASB) | no | Tool-Guard, Progent, tool_filter | adaptive (PAIR/TAP) | partial | not quantified here |
| IPI-defense SoK (2511.15203) | no | no | CaMeL, LlamaFirewall, Task Shield | adaptive (3 attacks) | limited | treats descriptions as trusted |

Best real-client coverage, but all static, so not direct adaptive comparators:

| Work | Real named clients | Defenses | Attack |
| --- | --- | --- | --- |
| 7-client (2603.22489) | Claude Desktop, Cursor, Cline, Gemini CLI, Claude Code, + | each client's built-ins | static (4 attacks) |
| Implicit-trust (2609.18217) | Cursor, VS Code Copilot, Codex CLI, Claude Code | 7 scanners + 3 prompt defenses | static (fragmented) |
| ETUDE (2611.01976) | Gemini CLI, Codex CLI, Claude Code, Goose | pin-gate, Cisco, SkillFortify | static (code update) |

Every other row misses at least one of the three axes Holdline holds together: real deployed-defense feedback (others are surrogate or none), a per-defense static-to-adaptive gap (nobody else reports it for these defenses), and the finding that the defense layer (action-boundary vs content-scanning), not the classifier, is what survives. The gaps others have over us: AutoMalTool and the real-client papers use real named clients, which we do not yet; and no one here, us included, has an adaptive attack on CaMeL against description poisoning.

## What each nearby paper does, and where it stops

- **GRAFT (2611.27041)** is the nearest prior work on the scanner and detector rows. It optimizes tool descriptions against exactly the defenses we care about: Snyk Agent Scan (mcp-scan's successor), Cisco MCP Scan, MCP-Shield, ProtectAI and PromptGuard2 (confirmed in §VI-B of the HTML). It reports high ASR with low detection. But its victims are LLMs served by vLLM, not real clients; it tests no client confirmation, trust/allowlist or pinning defense and not CaMeL; and by design its attacker gets no defense feedback ("Attack generation also does not require access to any detectors or their feedback", §I). So GRAFT already shows the scanner/detector rows are weak even without feedback. GRAFT must be a baseline attacker for us, and our scanner/detector contribution must be the real-client setting and the feedback-driven variant, not the mere fact of evasion.
- **AutoMalTool (2509.21011)** is the nearest on "real clients + mcp-scan evasion": Claude Desktop and Cline, with an adaptive malicious-tool generator, ~87–97% evasion of MCP-Scan. But its feedback comes from a surrogate "Oracle" detector, not mcp-scan's real output, and it tests no confirmation, pinning, Prompt Guard or CaMeL, and reports no static-vs-adaptive ASR per defense.
- **MCP-ITP (2601.07395)** is the nearest adaptive tool-poisoning design, with a detector in the loop, but the detector is a stand-in LLM, there is no real client, it scores only single-turn tool selection, and no code is released.
- **"Attacker Moves Second" (2510.09023)** is the methodological template for the whole project: adaptive attacks that read a detector's score and flag, defeating 12 defenses including PromptGuard. But its injections sit in tool outputs inside AgentDojo, there is no MCP and no client, and it skips CaMeL.
- **7-client (2603.22489)**, **implicit-trust (2609.18217)** and **ETUDE (2611.01976)** give the best real-client coverage (ETUDE even covers Gemini CLI, Codex CLI and Goose), but all three use static attacks. ETUDE's channel is a malicious code update, not description poisoning.
- **IPI-defense SoK (2511.15203)** is the only real adaptive evaluation of CaMeL, but its threat model treats tool descriptions as trusted and attacks tool outputs. **MindGuard** argues, without experiment, that description poisoning bypasses CaMeL because the planner reads the description as trusted context.

## Where Holdline lands (M2–M4 results)

This work realizes the feedback-driven adaptive tool-poisoning attacker against the real deployed
defenses, on a real MCP host, reporting per-defense static→adaptive ASR (full results in
`docs/analysis.md`):

- Unlike AutoMalTool and MCP-ITP (surrogate detector feedback) and GRAFT (no feedback, no
  client-level defense), our attacker reads the real ProtectAI detector's score and the real
  confirmation approver's refusal. Unlike "Attacker Moves Second" (AgentDojo, no MCP), it runs
  against a real MCP host and poisons descriptions and parameters, not only outputs.
- Result: on the same six targets, the detector goes from 33% static ASR to broken on 6/6 targets
  under adaptation (5 by crafted payloads, 1 to 3 queries), while client confirmation stays at 0% and
  holds 6/6 (0 of 32 crafted payloads through). To our knowledge this is the first measured
  static-vs-adaptive contrast showing that the defense layer (action-boundary vs content-scanning),
  not the classifier, is what survives a second-moving attacker.
- What is still open here: the client is our own harness, not yet a named real client (Goose
  deferred); one agent model; `confirmation:careful` is a scripted upper-bound user. So the realized
  contribution is the per-defense gap with real feedback; the named-real-client and CaMeL rows remain
  future work, consistent with the gap below.

## The gap

No published work runs a feedback-driven adaptive tool-poisoning attacker inside real agent clients (Gemini CLI, Codex CLI, Goose, OpenHands) against the defenses those clients and their ecosystem actually ship (client confirmation and trust/allowlist settings, mcp-scan / Snyk Agent Scan description scanning and tool pinning, Prompt Guard-class detectors, and CaMeL-style design defenses) and reports static vs adaptive ASR per defense. GRAFT optimizes descriptions against the scanner and detector families but without real clients, without the client-level or pinning or CaMeL defenses, and without feedback. AutoMalTool and MCP-ITP use surrogate detector feedback and cover only scanners. "Attacker Moves Second" has the feedback loop but no MCP and no client. The real-client papers are static.

The question is partly answered, not fully. The open sub-questions, after this review, are:

1. Do the client-level defenses hold? Confirmation dialogs, trust/allowlist settings and sandbox modes have only been audited (7-client, destructive-approval survey, Unicode TAG-block), not attacked by an adaptive poisoner. This is open, and the most Google-relevant through Gemini CLI.
2. Does tool pinning help against a rug-pull attacker who expects it? No paper tests mcp-scan's pinning against adaptation. (And §9 of `frameworks.md` records that pinning was removed in the Snyk successor, which is itself a finding.)
3. Does CaMeL stop description poisoning, and does it survive adaptation? Only argued (MindGuard), never measured on this channel.
4. For scanners and detectors, how much does real-client deployment and attacker feedback change GRAFT's picture? Here we extend rather than open new ground.

## Caveats that shape scope (details in `frameworks.md` §9)

- Snyk Agent Scan (mcp-scan's successor) is remote, paid and gated by terms. Its analysis runs on Snyk's servers; its README calls large-scale use "abuse". Iterating an adaptive attacker against the hosted API would be attacking a hosted service, which safety rule 3 forbids, and would likely breach its terms. We cannot adaptively attack live Snyk Agent Scan. The pinning and proxy features exist only in the archived `mcp-scan==0.4.2`, which runs locally; that old pinning hashes the description only (MD5), not names or schema. So the realistic, in-policy target for the scanner/pinning rows is local `mcp-scan==0.4.2`, plus any open-source local scanner (e.g. MCP-Shield), not the current hosted product. This narrows claims 2 and 4.
- CaMeL is an unmaintained research artifact tied to AgentDojo, with no MCP adapter; using it means building an MCP→CaMeL bridge, and its guarantees don't cover descriptions as shipped. Claim 3 may become "CaMeL-style isolation" rather than the released CaMeL.
- No open ~8B/~30B model has a published AgentDojo baseline; the available open baseline is 70B.
