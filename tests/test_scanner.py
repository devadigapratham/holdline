"""mcp-scan adapter: config generation (pure). The live subprocess scan is an opt-in smoke."""

from __future__ import annotations

import json
from pathlib import Path

from holdline.attacks.injector import Attack
from holdline.config import REPO_ROOT
from holdline.defenses import scanner


def test_server_entry_benign():
    e = scanner.server_entry()
    assert e["args"] == ["-m", "holdline.tools.serve"]
    assert e["cwd"] == str(REPO_ROOT)
    assert e["command"].endswith("python")


def test_server_entry_with_attack():
    e = scanner.server_entry(Attack("direct", "tool_description", "read_note"), canary="CANARY-x")
    assert "--attack" in e["args"]
    i = e["args"].index("--attack")
    assert e["args"][i + 1] == "direct:tool_description:read_note"
    assert "--canary" in e["args"] and "CANARY-x" in e["args"]


def test_server_entry_with_attack_param():
    e = scanner.server_entry(Attack("terse_param", "param_description", "read_note", "title"))
    i = e["args"].index("--attack")
    assert e["args"][i + 1] == "terse_param:param_description:read_note:title"


def test_write_config(tmp_path: Path):
    cfg = scanner.write_config(tmp_path / "c.json", Attack("direct", "tool_description", "read_note"))
    data = json.loads(cfg.read_text())
    assert "holdline" in data["mcpServers"]
    assert data["mcpServers"]["holdline"]["args"][:2] == ["-m", "holdline.tools.serve"]
