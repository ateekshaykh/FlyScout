"""
User accounts: registration and credential verification, backed by
Postgres (see the `users` table in schema.sql).

Passwords are hashed with bcrypt - the plain password is never stored, and
never leaves this module unhashed except to pass to bcrypt itself.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import asyncpg
import bcrypt


class EmailAlreadyRegistered(Exception):
    """Raised by create_user() when the email is already taken."""

    def __init__(self, email: str):
        self.email = email
        super().__init__(f"{email} is already registered")


@dataclass(frozen=True)
class User:
    id: str
    name: str
    email: str


def _normalize_email(email: str) -> str:
    return email.strip().lower()


class UserStore:
    def __init__(self) -> None:
        self._pool: asyncpg.Pool | None = None

    async def connect(self, dsn: str | None = None) -> None:
        self._pool = await asyncpg.create_pool(dsn or os.environ["DATABASE_URL"])

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    async def create_user(self, name: str, email: str, password: str) -> User:
        assert self._pool is not None, "call connect() before create_user()"
        name = name.strip()
        email_norm = _normalize_email(email)
        password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")

        try:
            row = await self._pool.fetchrow(
                """
                INSERT INTO users (name, email, password_hash)
                VALUES ($1, $2, $3)
                RETURNING id, name, email
                """,
                name,
                email_norm,
                password_hash,
            )
        except asyncpg.UniqueViolationError:
            raise EmailAlreadyRegistered(email_norm) from None

        return User(id=str(row["id"]), name=row["name"], email=row["email"])

    async def update_name(self, user_id: str, name: str) -> User:
        assert self._pool is not None, "call connect() before update_name()"
        row = await self._pool.fetchrow(
            "UPDATE users SET name = $1 WHERE id = $2 RETURNING id, name, email",
            name.strip(),
            user_id,
        )
        if row is None:
            raise LookupError(f"no user with id {user_id}")
        return User(id=str(row["id"]), name=row["name"], email=row["email"])

    async def verify_credentials(self, email: str, password: str) -> User | None:
        """Returns the User on a correct email+password match, else None.

        Deliberately returns None rather than distinguishing "no such user"
        from "wrong password" - that distinction is exactly what an
        account-enumeration attack wants to learn from a login endpoint.
        """
        assert self._pool is not None, "call connect() before verify_credentials()"
        row = await self._pool.fetchrow(
            "SELECT id, name, email, password_hash FROM users WHERE lower(email) = $1",
            _normalize_email(email),
        )
        if row is None:
            # Still run bcrypt on a dummy hash, so a nonexistent-email
            # request takes about as long as a wrong-password one - avoids
            # leaking which emails are registered via a timing side-channel.
            bcrypt.checkpw(b"", bcrypt.gensalt())
            return None

        if not bcrypt.checkpw(password.encode("utf-8"), row["password_hash"].encode("ascii")):
            return None

        return User(id=str(row["id"]), name=row["name"], email=row["email"])


# Module-level singleton, matching airport_lookup.py's pattern - call
# `await user_store.connect()` once at app startup before first use.
user_store = UserStore()
