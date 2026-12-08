"""Guards for the public tree: no network client, no personal data."""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
BANNED_CALLS = {"eval", "exec"}
SKIP_PARTS = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", "dist", "build"}


def _python_files(path: Path) -> list[Path]:
    return [
        item
        for item in path.rglob("*.py")
        if ".venv" not in item.parts and "site-packages" not in item.parts
    ]


def _tracked_files():
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_PARTS or part.endswith(".egg-info") for part in path.parts):
            continue
        yield path


def test_package_does_not_import_a_network_client_or_call_exec():
    banned_roots = {"pickle", "requests", "httpx", "aiohttp", "socket", "subprocess", "urllib"}
    for path in _python_files(SRC):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = {alias.name.split(".", 1)[0] for alias in node.names}
                assert names.isdisjoint(banned_roots)
            if isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".", 1)[0]
                assert root not in banned_roots
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in BANNED_CALLS


def test_ci_runs_on_three_operating_systems():
    text = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    for name in ("ubuntu-latest", "windows-latest", "macos-latest"):
        assert name in text
    assert "pytest" in text
    assert 'python-version: ["3.10", "3.12"]' in text


def test_version_matches_metadata():
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    init = (SRC / "comfy_workflow_tidy" / "__init__.py").read_text(encoding="utf-8")
    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert 'version = "0.1.0"' in project
    assert '__version__ = "0.1.0"' in init
    assert "MIT License" in license_text
    assert "Copyright (c) 2026 Deconstruct" in license_text
    assert "@" not in license_text


def test_tree_has_no_emails_or_personal_paths():
    unix_home = "/" + "home" + "/"
    unix_users = "/" + "Users" + "/"
    windows_users = "C:" + "\\Users"
    windows_users_slash = "C:/" + "Users"
    actor = "cursor" + "agent"
    mailer = "no" + "reply"
    owner = "Deconstruct" + "2021"
    allowed_owner = {"README.md", "pyproject.toml"}
    for path in _tracked_files():
        data = path.read_bytes()
        if b"\0" in data:
            continue
        text = data.decode("utf-8", errors="replace")
        assert EMAIL.search(text) is None, path
        assert unix_home not in text, path
        assert unix_users not in text, path
        assert windows_users not in text, path
        assert windows_users_slash not in text, path
        assert actor not in text, path
        assert mailer not in text, path
        if owner in text:
            assert path.name in allowed_owner, path
