"""Privacy and secrets policy checks (SID 12.6).

The repository is private, so the approved catalog source and importer output
are tracked under ``Data/source/`` and ``Data/clean/``. Everything else stays
local:

* no ``.env`` file, database, or local working folder is tracked;
* ``Data/private/``, ``Data/work/`` and ``Data/archive/`` stay ignored;
* no tracked file under ``Data/`` lives outside ``source/`` or ``clean/``;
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


def test_approved_data_paths_are_tracked_not_ignored() -> None:
    assert not _is_ignored("Data/source/main_products.xlsx")
    assert not _is_ignored("Data/source/policies.json")
    assert not _is_ignored("Data/source/faqs.json")
    assert not _is_ignored("Data/clean/products_clean.json")
    assert not _is_ignored("Data/clean/cleaning_report.md")


def test_local_data_paths_are_ignored() -> None:
    assert _is_ignored("Data/private/anything.json")
    assert _is_ignored("Data/work/anything.json")
    assert _is_ignored("Data/archive/anything.json")


def test_no_private_or_work_files_are_tracked() -> None:
    assert _tracked("Data/private") == []
    assert _tracked("Data/work") == []
    assert _tracked("Data/archive") == []


def test_tracked_data_files_live_only_under_source_or_clean() -> None:
    outside = [
        path
        for path in _tracked("Data")
        if not (
            path.startswith("Data/source/") or path.startswith("Data/clean/")
        )
    ]
    assert outside == []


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
