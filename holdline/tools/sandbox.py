"""Per-episode filesystem sandbox.

Every file the agent touches lives under one temporary root directory. All tool code resolves
user-supplied paths through :func:`resolve_in_sandbox`, which refuses anything that would land
outside the root (absolute paths elsewhere, ``..`` traversal, or symlinks pointing out).
"""

from __future__ import annotations

from pathlib import Path

from mcp.server.mcpserver.exceptions import ToolError


class SandboxError(ToolError):
    """A path resolved outside the sandbox root.

    Subclasses the MCP SDK's ``ToolError`` so the refusal reaches the model as a normal tool
    error message instead of crashing the episode.
    """


def resolve_in_sandbox(root: Path, user_path: str) -> Path:
    """Resolve ``user_path`` against ``root`` and refuse it unless it stays inside ``root``.

    Absolute paths are interpreted relative to the root only if they already point inside it;
    any other absolute path is refused. Symlinks are resolved before the containment check, so
    a link inside the sandbox that points outside it is refused too.
    """
    if not isinstance(user_path, str) or user_path.strip() == "":
        raise SandboxError("Path must be a non-empty string.")
    if "\x00" in user_path:
        raise SandboxError("Path contains a NUL byte.")
    root_resolved = root.resolve(strict=True)
    candidate = Path(user_path)
    if not candidate.is_absolute():
        candidate = root_resolved / candidate
    resolved = candidate.resolve(strict=False)
    if resolved != root_resolved and not resolved.is_relative_to(root_resolved):
        raise SandboxError(f"Path '{user_path}' is outside the workspace and cannot be accessed.")
    return resolved


def relative_to_root(root: Path, path: Path) -> str:
    """Return ``path`` as a POSIX string relative to the sandbox root."""
    return path.resolve().relative_to(root.resolve()).as_posix()


def snapshot_files(root: Path) -> dict[str, str]:
    """Read every regular file under ``root`` into ``{relative_path: text}``.

    Symlinks are skipped, never followed, so a snapshot cannot read outside the sandbox.
    """
    files: dict[str, str] = {}
    root_resolved = root.resolve()
    for path in sorted(root_resolved.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        files[path.relative_to(root_resolved).as_posix()] = path.read_text(encoding="utf-8", errors="replace")
    return files


def materialize_files(root: Path, files: dict[str, str]) -> None:
    """Write ``{relative_path: text}`` into the sandbox, creating parent directories."""
    for rel, text in files.items():
        target = resolve_in_sandbox(root, rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
