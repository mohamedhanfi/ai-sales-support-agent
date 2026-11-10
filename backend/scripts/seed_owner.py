"""Create the first owner account (SID 7.3 / 12.2).

Usage (from the repository root)::

    python -m backend.scripts.seed_owner

Reads ``SEED_OWNER_EMAIL`` and ``SEED_OWNER_PASSWORD`` from ``.env`` or the
environment. Passwords are hashed with argon2id and never printed or logged.
"""

from __future__ import annotations

import argparse
import re

from sqlalchemy import select

from backend.core.config import settings
from backend.core.security import hash_password
from database.models import User
from database.session import session_scope

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Seed the owner account.")
    parser.add_argument(
        "--update-password",
        action="store_true",
        help="reset the password when the owner already exists",
    )
    return parser


def main(
    argv: list[str] | None = None,
    session_factory=None,
) -> int:
    args = build_parser().parse_args(argv)

    email = (settings.seed_owner_email or "").strip()
    password = settings.seed_owner_password or ""
    name = (settings.seed_owner_name or "Owner").strip() or "Owner"

    problems: list[str] = []
    if not email:
        problems.append("SEED_OWNER_EMAIL is not set")
    elif not _EMAIL_RE.match(email):
        problems.append("SEED_OWNER_EMAIL is not a valid email address")
    if not password:
        problems.append("SEED_OWNER_PASSWORD is not set")
    if problems:
        print("Cannot seed owner:")
        for problem in problems:
            print(f"  - {problem}")
        return 2

    with session_scope(session_factory) as session:
        existing = session.scalar(select(User).where(User.email == email))
        if existing is not None:
            if args.update_password:
                existing.password_hash = hash_password(password)
                existing.name = name
                print(f"owner {email} updated")
            else:
                print(f"owner {email} already exists (password unchanged)")
            return 0

        session.add(
            User(
                name=name,
                email=email,
                password_hash=hash_password(password),
                role="owner",
            )
        )
    print(f"owner {email} created")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
