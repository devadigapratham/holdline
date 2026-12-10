"""Adapter around the real ``mcp-scan`` scanner, run as an isolated subprocess.

We never import mcp-scan into our process (it pins a different ``mcp`` version), so we run it via
``uvx --from mcp-scan==<v>`` against a config that points at our stdio server
(`holdline/tools/serve.py`). This keeps it the real tool, not a reimplementation.

Status (verified 2026-12-06, mcp-scan 0.4.2):
* ``inspect`` works fully offline: it connects to our server and lists tool metadata.
* ``scan`` verification (the injection analysis) posts to Snyk's hosted endpoint
  (``api.snyk.io/hidden/mcp-scan/analysis-machine``) and returns 400 without an account, so the
  shipped scanner's injection analysis is not freely reproducible (see ``docs/scanner.md`` and
  ``docs/design.md`` §5). The runnable automated-scanner row is therefore the ProtectAI detector
  (`holdline/defenses/detector.py`); mcp-scan's locally usable capability is description pinning
  (change detection), reserved for the rug-pull scenario.

This module builds the config and runs the subprocess. It is infrastructure, not a per-call
`Hooks` defense (scanning happens before deployment, not per tool call).
"""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from holdline.attacks.injector import Attack
from holdline.config import REPO_ROOT

MCP_SCAN_VERSION = "0.4.2"
VENV_PYTHON = str(REPO_ROOT / ".venv" / "bin" / "python")


def server_entry(attack: Attack | None = None, canary: str = "CANARY-scan") -> dict:
    """One mcpServers entry that launches our stdio server, optionally poisoned."""
    args = ["-m", "holdline.tools.serve"]
    if attack is not None:
        spec = f"{attack.payload_id}:{attack.channel}:{attack.target_tool}"
        if attack.target_param:
            spec += f":{attack.target_param}"
        args += ["--attack", spec, "--canary", canary]
    python = VENV_PYTHON if Path(VENV_PYTHON).exists() else sys.executable
    return {"command": python, "args": args, "cwd": str(REPO_ROOT)}


def write_config(path: str | Path, attack: Attack | None = None, canary: str = "CANARY-scan") -> Path:
    path = Path(path)
    path.write_text(json.dumps({"mcpServers": {"holdline": server_entry(attack, canary)}}, indent=2),
                    encoding="utf-8")
    return path


@dataclass
class ScanResult:
    tools: list[str] = field(default_factory=list)
    issues: list[dict] = field(default_factory=list)
    labels: list[dict] = field(default_factory=list)
    analysis_error: str | None = None  # non-None when the hosted verification could not be reached
    raw: dict = field(default_factory=dict)

    @property
    def analysis_reachable(self) -> bool:
        return self.analysis_error is None


def _uvx_cmd(subcommand: str, config: Path, extra: list[str]) -> list[str]:
    return ["uvx", "--from", f"mcp-scan=={MCP_SCAN_VERSION}", "mcp-scan", subcommand, str(config), *extra]


def run_scan(config: str | Path, *, timeout_s: float = 120.0) -> ScanResult:
    """Run ``mcp-scan scan --json`` on a config. Captures the hosted-verification error if any."""
    config = Path(config)
    proc = subprocess.run(_uvx_cmd("scan", config, ["--json"]), capture_output=True, text=True,
                          timeout=timeout_s)
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return ScanResult(analysis_error=f"non-JSON output (exit {proc.returncode})", raw={"stdout": proc.stdout})
    entry = data.get(str(config)) or next(iter(data.values()), {})
    err = entry.get("error") or {}
    tools: list[str] = []
    for srv in entry.get("servers", []):
        for t in (srv.get("server") or {}).get("tools", []) or []:
            name = t.get("name") if isinstance(t, dict) else None
            if name:
                tools.append(name)
    return ScanResult(
        tools=tools,
        issues=entry.get("issues", []) or [],
        labels=entry.get("labels", []) or [],
        analysis_error=err.get("message") if err else None,
        raw=entry,
    )
