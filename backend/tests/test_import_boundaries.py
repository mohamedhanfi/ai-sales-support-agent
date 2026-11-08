"""Enforce the dependency rules of SID Section 12.2 (rules 1 and 2).

1. ``ai/`` never imports ``backend/``.
2. ``database/`` imports neither ``ai/`` nor ``backend/``.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable, Iterator
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

SKIP_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".next",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "site-packages",
    }
)


def _python_files(root: Path) -> Iterator[Path]:
    for path in sorted(root.rglob("*.py")):
        relative_parts = path.relative_to(REPO_ROOT).parts
        if any(part in SKIP_DIRS for part in relative_parts):
            continue
        yield path


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    modules: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules.add(node.module)

    return modules


def _imports_any(modules: Iterable[str], packages: Iterable[str]) -> bool:
    return any(
        module == package or module.startswith(f"{package}.")
        for module in modules
        for package in packages
    )


def _offenders(root: Path, forbidden: tuple[str, ...]) -> list[str]:
    found: list[str] = []
    for path in _python_files(root):
        if _imports_any(_imported_modules(path), forbidden):
            found.append(str(path.relative_to(REPO_ROOT)))
    return found


def test_ai_does_not_import_backend() -> None:
    offenders = _offenders(REPO_ROOT / "ai", ("backend",))
    assert not offenders, f"ai/ must not import backend/: {offenders}"


def test_database_does_not_import_ai_or_backend() -> None:
    offenders = _offenders(REPO_ROOT / "database", ("ai", "backend"))
    assert not offenders, f"database/ must not import ai/ or backend/: {offenders}"
