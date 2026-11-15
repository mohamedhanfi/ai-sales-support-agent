"""Privacy and secrets policy checks (SID 12.6).

The repository is private, but the real catalog and store identity live only in
the untracked ``Data/private/`` folder. What remains is a secrets policy:

* no ``.env`` file, database, or local working folder is tracked;
* ``Data/private/``, ``Data/work/`` and the legacy ``Data/source/`` /
  ``Data/clean/`` paths stay ignored;
* ``backend.scripts.scan_secrets`` finds no credentials in tracked files.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from backend.scripts.scan_secrets import scan

REPO_ROOT = Path(__file__).resolve().parents[2]


def _tracked(*paths: str) -> list[str]:
    result = subprocess.run(
        ["git", "ls-files", *paths],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return [line for line in result.stdout.splitlines() if line.strip()]


def test_gitignore_blocks_local_folders_and_secrets() -> None:
    text = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    for entry in (
        ".env",
        "Data/private/",
        "Data/work/",
        "Data/archive/",
        "database/storage/*",
        "ai/evals/results/",
    ):
        assert entry in text


def _is_ignored(path: str) -> bool:
    result = subprocess.run(
        ["git", "check-ignore", "-q", path],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    return result.returncode == 0


def test_real_data_paths_are_ignored() -> None:
    assert _is_ignored("Data/source/products.json")
    assert _is_ignored("Data/clean/products_clean.json")
    assert _is_ignored("Data/private/anything.json")
    assert _is_ignored("Data/work/anything.json")
    assert _is_ignored("Data/archive/anything.json")


def test_no_private_or_work_files_are_tracked() -> None:
    assert _tracked("Data/private") == []
    assert _tracked("Data/work") == []
    assert _tracked("Data/archive") == []


def test_no_database_files_are_tracked() -> None:
    tracked = _tracked()
    leaked = [
        path
        for path in tracked
        if Path(path).suffix.lower() in {".db", ".sqlite", ".sqlite3"}
        or path.endswith(".db.bak")
    ]
    assert leaked == []


def test_no_real_env_file_is_tracked() -> None:
    leaked = [
        path
        for path in _tracked()
        if Path(path).name.startswith(".env") and not path.endswith(".env.example")
    ]
    assert leaked == []


def test_secrets_scan_finds_nothing() -> None:
    findings = scan(REPO_ROOT)
    assert [str(finding) for finding in findings] == []
