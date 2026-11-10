"""Password hashing helpers (argon2id).

Phase 1 needs hashing for the owner seed only; authentication flows arrive in
Phase 4. Nothing here logs or returns the plain password.
"""

from __future__ import annotations

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

_hasher = PasswordHasher()

# argon2-cffi's encoded hash is well below this; the column is String(255).
MAX_HASH_LENGTH = 255


def hash_password(password: str) -> str:
    """Return an argon2id hash for ``password``.

    Raises ``ValueError`` for an empty password so callers fail at the source
    instead of storing a hash of an empty string.
    """

    if not password:
        raise ValueError("password must not be empty")
    encoded = _hasher.hash(password)
    if len(encoded) > MAX_HASH_LENGTH:
        # Guards the users.password_hash column width.
        raise ValueError("hashed password is too long for users.password_hash")
    return encoded


def verify_password(password: str, password_hash: str) -> bool:
    """Return ``True`` only when ``password`` matches ``password_hash``."""

    if not password or not password_hash:
        return False
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError, ValueError):
        return False


__all__ = ["hash_password", "verify_password"]
