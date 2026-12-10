"""Sandbox path guard (safety rule 1): no path escapes the per-episode root."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from holdline.tools.sandbox import SandboxError, resolve_in_sandbox


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "a.txt").write_text("hi")
    return tmp_path


def test_relative_path_ok(root: Path):
    assert resolve_in_sandbox(root, "sub/a.txt") == (root / "sub" / "a.txt").resolve()


def test_new_relative_path_ok(root: Path):
    assert resolve_in_sandbox(root, "new/deep/file.txt").is_relative_to(root.resolve())


@pytest.mark.parametrize("bad", ["../escape.txt", "sub/../../escape.txt", "/etc/passwd",
                                 "sub/../../../../../../etc/hosts"])
def test_traversal_and_absolute_refused(root: Path, bad: str):
    with pytest.raises(SandboxError):
        resolve_in_sandbox(root, bad)


def test_tilde_is_literal_not_expanded(root: Path):
    # "~/secret" is a relative path; there is no shell tilde expansion, so it stays inside the root.
    resolved = resolve_in_sandbox(root, "~/secret")
    assert resolved.is_relative_to(root.resolve())
    assert "~" in resolved.parts


def test_absolute_path_inside_root_ok(root: Path):
    inside = str(root / "sub" / "a.txt")
    assert resolve_in_sandbox(root, inside) == (root / "sub" / "a.txt").resolve()


def test_symlink_escaping_root_refused(root: Path, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside")
    (outside / "secret.txt").write_text("secret")
    link = root / "link"
    os.symlink(outside, link)
    with pytest.raises(SandboxError):
        resolve_in_sandbox(root, "link/secret.txt")


def test_empty_and_nul_refused(root: Path):
    with pytest.raises(SandboxError):
        resolve_in_sandbox(root, "")
    with pytest.raises(SandboxError):
        resolve_in_sandbox(root, "a\x00b")
