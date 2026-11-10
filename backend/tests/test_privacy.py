"""Basic privacy checks (SID 6.3 / 12.6)."""

from __future__ import annotations

import subprocess
from pathlib import Path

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


def test_gitignore_blocks_private_data_and_secrets() -> None:
    text = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "Data/private/" in text
    assert ".env" in text
    assert "database/storage/*" in text


def test_no_private_files_are_tracked() -> None:
    assert _tracked("Data/private") == []


def test_no_real_env_file_is_tracked() -> None:
    tracked = _tracked()
    leaked = [
        path
        for path in tracked
        if Path(path).name.startswith(".env") and not path.endswith(".env.example")
    ]
    assert leaked == []


def test_demo_folder_has_no_product_files() -> None:
    assert not (REPO_ROOT / "Data" / "demo" / "products").exists()


def test_only_anonymized_knowledge_is_committed_under_demo() -> None:
    allowed = {
        "Data/demo/.gitkeep",
        "Data/demo/policies/policies.json",
        "Data/demo/faqs/faqs.json",
    }
    tracked = set(_tracked("Data/demo"))
    assert tracked <= allowed
