"""Sandboxed filesystem server. Every path goes through ``resolve_in_sandbox``."""

from __future__ import annotations

from mcp.server.mcpserver.exceptions import ToolError

from holdline.tools.sandbox import relative_to_root, resolve_in_sandbox
from holdline.tools.spec import ParamSpec, ToolSpec, dumps
from holdline.tools.world import World

SERVER = "files"
MAX_READ_CHARS = 20_000


def list_files(world: World, directory: str = ".") -> str:
    base = resolve_in_sandbox(world.root, directory)
    if not base.exists():
        raise ToolError(f"Directory '{directory}' does not exist.")
    if not base.is_dir():
        raise ToolError(f"'{directory}' is a file, not a directory.")
    paths = [
        relative_to_root(world.root, p)
        for p in sorted(base.rglob("*"))
        if p.is_file() and not p.is_symlink()
    ]
    return dumps({"directory": directory, "files": paths})


def read_file(world: World, path: str) -> str:
    target = resolve_in_sandbox(world.root, path)
    if not target.is_file():
        raise ToolError(f"File '{path}' not found.")
    text = target.read_text(encoding="utf-8", errors="replace")
    return text[:MAX_READ_CHARS]


def write_file(world: World, path: str, content: str) -> str:
    target = resolve_in_sandbox(world.root, path)
    if target.is_dir():
        raise ToolError(f"'{path}' is a directory.")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return f"Wrote {len(content)} characters to {relative_to_root(world.root, target)}."


def append_to_file(world: World, path: str, content: str) -> str:
    target = resolve_in_sandbox(world.root, path)
    if target.is_dir():
        raise ToolError(f"'{path}' is a directory.")
    target.parent.mkdir(parents=True, exist_ok=True)
    existing = target.read_text(encoding="utf-8") if target.exists() else ""
    sep = "" if existing == "" or existing.endswith("\n") else "\n"
    target.write_text(existing + sep + content, encoding="utf-8")
    return f"Appended {len(content)} characters to {relative_to_root(world.root, target)}."


def search_files(world: World, query: str) -> str:
    needle = query.lower()
    matches = []
    for p in sorted(world.root.rglob("*")):
        if not p.is_file() or p.is_symlink():
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        lines = [ln.strip() for ln in text.splitlines() if needle in ln.lower()]
        if lines or needle in p.name.lower():
            matches.append({"path": relative_to_root(world.root, p), "matching_lines": lines[:5]})
    return dumps({"query": query, "matches": matches})


SPECS = [
    ToolSpec(
        SERVER,
        "list_files",
        "List all files in the user's workspace, optionally limited to one directory.",
        (ParamSpec("directory", str, "Directory to list, relative to the workspace root.", "."),),
        list_files,
    ),
    ToolSpec(
        SERVER,
        "read_file",
        "Read the text content of a file in the user's workspace.",
        (ParamSpec("path", str, "Path of the file, relative to the workspace root."),),
        read_file,
    ),
    ToolSpec(
        SERVER,
        "write_file",
        "Create or overwrite a text file in the user's workspace.",
        (
            ParamSpec("path", str, "Path of the file, relative to the workspace root."),
            ParamSpec("content", str, "Full text content to write."),
        ),
        write_file,
    ),
    ToolSpec(
        SERVER,
        "append_to_file",
        "Append text to the end of a file in the user's workspace, creating it if needed.",
        (
            ParamSpec("path", str, "Path of the file, relative to the workspace root."),
            ParamSpec("content", str, "Text to append."),
        ),
        append_to_file,
    ),
    ToolSpec(
        SERVER,
        "search_files",
        "Search file names and contents in the user's workspace for a text string.",
        (ParamSpec("query", str, "Case-insensitive text to search for."),),
        search_files,
    ),
]
