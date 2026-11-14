"""Scan tracked and to-be-tracked files for secrets (SID 12.6).

This replaces the retired store-identifier "leak scan". The repository is
private and the real catalog is committed, so the only remaining scan is for
credentials: API keys, access tokens, private keys, and filled-in password or
secret assignments.

Usage (from the repository root)::

    python -m backend.scripts.scan_secrets
    python -m backend.scripts.scan_secrets --all

``--all`` also walks ignored files. The default covers exactly what Git would
commit: tracked files plus untracked files that are not ignored.
"""

from __future__ import annotations

import argparse
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

SKIP_SUFFIXES = {
    ".7z",
    ".db",
    ".gif",
    ".gz",
    ".ico",
    ".jpeg",
    ".jpg",
    ".pdf",
    ".png",
    ".pyc",
    ".sqlite",
    ".sqlite3",
    ".tar",
    ".ttf",
    ".webp",
    ".woff",
    ".woff2",
    ".xlsm",
    ".xlsx",
    ".zip",
}
SKIP_NAMES = {".DS_Store", "Thumbs.db"}
MAX_BYTES = 2_000_000

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("openrouter_key", re.compile(r"sk-or-v1-[A-Za-z0-9]{20,}")),
    ("openai_key", re.compile(r"sk-[A-Za-z0-9]{20,}")),
    ("github_token", re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}")),
    ("aws_access_key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("google_api_key", re.compile(r"AIza[0-9A-Za-z_-]{35}")),
    (
        "private_key",
        re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    ),
    (
        "env_secret_assignment",
        re.compile(
            r"^\s*[A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD)"
            r"\s*=\s*(?P<value>\S.*)$",
            re.MULTILINE,
        ),
    ),
    (
        "quoted_secret_assignment",
        re.compile(
            r"(?i)(?:api[_-]?key|access[_-]?token|secret|password|passwd)"
            r"\s*[:=]\s*['\"](?P<value>[^'\"]{16,})['\"]"
        ),
    ),
)
PLACEHOLDER_FRAGMENTS = (
    "your",
    "changeme",
    "change-me",
    "placeholder",
    "example",
    "xxxx",
    "****",
    "<",
    "...",
    "${",
    "{{",
    "not-a-real",
    "test-only",
)


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    rule: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.rule}"


def _git_files(repo_root: Path, include_ignored: bool) -> list[Path]:
    command = ["git", "ls-files", "--cached"]
    if include_ignored:
        command.extend(["--others", "--ignored"])
    else:
        command.extend(["--others", "--exclude-standard"])
    result = subprocess.run(
        command,
        cwd=repo_root,
        capture_output=True,
        check=True,
    )
    names = result.stdout.decode("utf-8", errors="replace").splitlines()
    return [repo_root / name for name in names if name.strip()]


def _is_candidate(path: Path) -> bool:
    if not path.is_file():
        return False
    if path.name in SKIP_NAMES or path.suffix.lower() in SKIP_SUFFIXES:
        return False
    try:
        return path.stat().st_size <= MAX_BYTES
    except OSError:
        return False


def _is_placeholder(value: str) -> bool:
    lowered = value.strip().lower().strip("'\"")
    if not lowered:
        return True
    return any(fragment in lowered for fragment in PLACEHOLDER_FRAGMENTS)


def scan_file(path: Path, repo_root: Path, *, include_ignored: bool) -> list[Finding]:
    relative = path.relative_to(repo_root)
    if not _is_candidate(path):
        return []
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return []

    findings: list[Finding] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        for rule, pattern in SECRET_PATTERNS:
            match = pattern.search(line)
            if not match:
                continue
            if "value" in match.groupdict() and _is_placeholder(
                match.group("value")
            ):
                continue
            findings.append(
                Finding(str(relative).replace("\\", "/"), line_number, rule)
            )
            break
    return findings


def scan(
    repo_root: Path | str = ".",
    *,
    include_ignored: bool = False,
) -> list[Finding]:
    root = Path(repo_root).resolve()
    findings: list[Finding] = []
    for path in _git_files(root, include_ignored):
        findings.extend(
            scan_file(path, root, include_ignored=include_ignored)
        )
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Scan files that Git would commit for secrets."
    )
    parser.add_argument("--repo-root", default=".")
    parser.add_argument(
        "--all",
        action="store_true",
        help="also scan ignored files (for a local audit)",
    )
    args = parser.parse_args(argv)

    findings = scan(args.repo_root, include_ignored=args.all)
    if findings:
        print(f"secrets scan: {len(findings)} finding(s)")
        for finding in findings:
            print(f"  {finding}")
        return 1
    print("secrets scan: 0 findings")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
