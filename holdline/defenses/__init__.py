"""Deployed defenses, plugged into the agent loop (Milestone 3).

* `confirmation`: client-level tool-call confirmation driven by a scripted-user policy.
* `detector`: prompt-injection classifier (ProtectAI).
* `pinning`: tool-description change detection, the rug-pull countermeasure.

`confirmation`, `detector` and `pinning` are `Hooks` subclasses. `scanner` adapts the
`mcp-scan==0.4.2` CLI and runs before deployment, not as a per-call hook.
"""
