"""
User accounts: registration and credential verification, backed by
Postgres (see the `users` table in schema.sql).

Passwords are hashed with bcrypt - the plain password is never stored, and
never leaves this module unhashed except to pass to bcrypt itself.
"""

from __future__ import annotations

import datetime
import hashlib
import os
import secrets
from dataclasses import dataclass

import asyncpg
import bcrypt


# What an emailed token is good for (email_tokens.purpose).
EMAIL_VERIFICATION = "verify_email"
PASSWORD_RESET = "reset_password"
CHANGE_EMAIL = "change_email"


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
    # Bumped to invalidate every outstanding JWT for this user (see
    # auth.py). Defaults to 0 so code that only cares about identity can
    # still build a User from id/name/email.
    token_version: int = 0
    # Set once the user proves they own the address, by opening the link we
    # emailed. Informational for now: nothing is blocked while it's False.
    email_verified: bool = False


# The columns every User is built from - one list, so a SELECT can't forget one.
_USER_COLUMNS = "id, name, email, token_version, email_verified_at"


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def _row_to_user(row) -> User:
    return User(
        id=str(row["id"]),
        name=row["name"],
        email=row["email"],
        token_version=row["token_version"],
        email_verified=row["email_verified_at"] is not None,
    )


def _hash_token(token: str) -> str:
    """Emailed tokens are stored only as a hash, so a leaked database can't be used to act on them."""
    return hashlib.sha256(token.encode("ascii")).hexdigest()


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
                f"""
                INSERT INTO users (name, email, password_hash)
                VALUES ($1, $2, $3)
                RETURNING {_USER_COLUMNS}
                """,
                name,
                email_norm,
                password_hash,
            )
        except asyncpg.UniqueViolationError:
            raise EmailAlreadyRegistered(email_norm) from None

        return _row_to_user(row)

    async def update_name(self, user_id: str, name: str) -> User:
        assert self._pool is not None, "call connect() before update_name()"
        row = await self._pool.fetchrow(
            f"UPDATE users SET name = $1 WHERE id = $2 RETURNING {_USER_COLUMNS}",
            name.strip(),
            user_id,
        )
        if row is None:
            raise LookupError(f"no user with id {user_id}")
        return _row_to_user(row)

    async def get_by_id(self, user_id: str) -> User | None:
        """Current DB state for a user, or None if they no longer exist (or
        user_id isn't a valid UUID, e.g. a tampered/legacy token claim)."""
        assert self._pool is not None, "call connect() before get_by_id()"
        try:
            row = await self._pool.fetchrow(
                f"SELECT {_USER_COLUMNS} FROM users WHERE id = $1", user_id
            )
        except asyncpg.DataError:
            return None
        return _row_to_user(row) if row else None

    async def get_by_id_checking_revocation(self, user_id: str, jti: str | None) -> User | None:
        """Like get_by_id, but also None when this specific token (`jti`) was
        revoked by a plain sign-out. A token with no jti (issued before jti
        existed) can't be individually revoked, so it's only subject to the
        user-level checks. One query either way."""
        assert self._pool is not None, "call connect() before get_by_id_checking_revocation()"
        try:
            row = await self._pool.fetchrow(
                """
                SELECT u.id, u.name, u.email, u.token_version, u.email_verified_at
                FROM users u
                WHERE u.id = $1
                  AND NOT EXISTS (SELECT 1 FROM revoked_tokens r WHERE r.jti = $2)
                """,
                user_id,
                jti,
            )
        except asyncpg.DataError:
            return None
        return _row_to_user(row) if row else None

    async def revoke_token(self, user_id: str, jti: str, expires_at: datetime.datetime) -> None:
        """Revokes one sign-in (a plain "Sign out"). Idempotent. Also prunes
        rows for tokens that have expired by now, so the table stays small."""
        assert self._pool is not None, "call connect() before revoke_token()"
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    "INSERT INTO revoked_tokens (jti, user_id, expires_at) VALUES ($1, $2, $3) ON CONFLICT (jti) DO NOTHING",
                    jti,
                    user_id,
                    expires_at,
                )
                await conn.execute("DELETE FROM revoked_tokens WHERE expires_at < now()")

    async def revoke_all_tokens(self, user_id: str) -> None:
        """Invalidates every JWT issued to this user so far (all devices)."""
        assert self._pool is not None, "call connect() before revoke_all_tokens()"
        await self._pool.execute("UPDATE users SET token_version = token_version + 1 WHERE id = $1", user_id)

    async def verify_credentials(self, email: str, password: str) -> User | None:
        """Returns the User on a correct email+password match, else None.

        Deliberately returns None rather than distinguishing "no such user"
        from "wrong password" - that distinction is exactly what an
        account-enumeration attack wants to learn from a login endpoint.
        """
        assert self._pool is not None, "call connect() before verify_credentials()"
        row = await self._pool.fetchrow(
            f"SELECT {_USER_COLUMNS}, password_hash FROM users WHERE lower(email) = $1",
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

        return _row_to_user(row)

    async def password_matches(self, user_id: str, password: str) -> bool:
        """Does `password` unlock this user's account? For re-confirming a
        signed-in user before something irreversible."""
        assert self._pool is not None, "call connect() before password_matches()"
        password_hash = await self._pool.fetchval("SELECT password_hash FROM users WHERE id = $1", user_id)
        if password_hash is None:
            return False
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("ascii"))

    async def delete_user(self, user_id: str) -> None:
        """Deletes the account and, through the schema's ON DELETE CASCADE,
        everything it owns: chats and their messages, preferences, revoked-token
        rows and any pending emailed links. Idempotent."""
        assert self._pool is not None, "call connect() before delete_user()"
        await self._pool.execute("DELETE FROM users WHERE id = $1", user_id)

    async def change_password(self, user_id: str, new_password: str) -> User:
        """Sets a new password and ends every existing session (the token
        version moves on) - the caller hands the user a fresh token."""
        assert self._pool is not None, "call connect() before change_password()"
        password_hash = bcrypt.hashpw(new_password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")
        row = await self._pool.fetchrow(
            f"UPDATE users SET password_hash = $2, token_version = token_version + 1 WHERE id = $1 RETURNING {_USER_COLUMNS}",
            user_id,
            password_hash,
        )
        if row is None:
            raise LookupError(f"no user with id {user_id}")
        return _row_to_user(row)

    async def get_by_email(self, email: str) -> User | None:
        assert self._pool is not None, "call connect() before get_by_email()"
        row = await self._pool.fetchrow(
            f"SELECT {_USER_COLUMNS} FROM users WHERE lower(email) = $1", _normalize_email(email)
        )
        return _row_to_user(row) if row else None

    # --- emailed one-time links (email verification, password reset) ------------------------------

    async def create_email_token(
        self, user_id: str, purpose: str, ttl: datetime.timedelta, payload: str | None = None
    ) -> str:
        """Mints a single-use token for `purpose` and returns it - the only time
        the raw value exists; the table keeps its hash. A user has at most one
        live token per purpose: asking again invalidates the previous link."""
        assert self._pool is not None, "call connect() before create_email_token()"
        token = secrets.token_urlsafe(32)
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("DELETE FROM email_tokens WHERE expires_at < now()")
                await conn.execute("DELETE FROM email_tokens WHERE user_id = $1 AND purpose = $2", user_id, purpose)
                await conn.execute(
                    "INSERT INTO email_tokens (token_hash, user_id, purpose, expires_at, payload) VALUES ($1, $2, $3, $4, $5)",
                    _hash_token(token),
                    user_id,
                    purpose,
                    datetime.datetime.now(datetime.timezone.utc) + ttl,
                    payload,
                )
        return token

    async def verify_email(self, token: str) -> User | None:
        """Spends a verification token and marks its owner's email verified.
        None if the token is unknown, already used, expired or for another purpose."""
        assert self._pool is not None, "call connect() before verify_email()"
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                user_id = await conn.fetchval(
                    "DELETE FROM email_tokens WHERE token_hash = $1 AND purpose = $2 AND expires_at > now() RETURNING user_id",
                    _hash_token(token),
                    EMAIL_VERIFICATION,
                )
                if user_id is None:
                    return None
                row = await conn.fetchrow(
                    f"UPDATE users SET email_verified_at = COALESCE(email_verified_at, now()) WHERE id = $1 RETURNING {_USER_COLUMNS}",
                    user_id,
                )
        return _row_to_user(row)

    async def email_in_use(self, email: str) -> bool:
        assert self._pool is not None, "call connect() before email_in_use()"
        return await self._pool.fetchval("SELECT EXISTS (SELECT 1 FROM users WHERE lower(email) = $1)", _normalize_email(email))

    async def confirm_email_change(self, token: str) -> tuple[User, str] | None:
        """Spends an email-change token: the account's address becomes the one
        the link was sent to, and counts as verified (the link just proved it).
        Returns (updated user, previous address), or None if the token is
        unknown, used, expired or for another purpose. Raises
        EmailAlreadyRegistered if someone else took the address meanwhile - the
        token is then left unspent, but the link is dead anyway."""
        assert self._pool is not None, "call connect() before confirm_email_change()"
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                claim = await conn.fetchrow(
                    "DELETE FROM email_tokens WHERE token_hash = $1 AND purpose = $2 AND expires_at > now() RETURNING user_id, payload",
                    _hash_token(token),
                    CHANGE_EMAIL,
                )
                if claim is None:
                    return None
                previous = await conn.fetchval("SELECT email FROM users WHERE id = $1", claim["user_id"])
                try:
                    row = await conn.fetchrow(
                        f"UPDATE users SET email = $2, email_verified_at = now() WHERE id = $1 RETURNING {_USER_COLUMNS}",
                        claim["user_id"],
                        claim["payload"],
                    )
                except asyncpg.UniqueViolationError:
                    raise EmailAlreadyRegistered(claim["payload"]) from None
                # A verification link for the OLD address would now verify the wrong thing.
                await conn.execute(
                    "DELETE FROM email_tokens WHERE user_id = $1 AND purpose = $2", claim["user_id"], EMAIL_VERIFICATION
                )
        return _row_to_user(row), previous

    async def reset_password(self, token: str, new_password: str) -> User | None:
        """Spends a password-reset token and sets the new password. None if the
        token is unknown, used, expired or for another purpose.

        Also ends every existing session (the token version moves on) - whoever
        had the old password, or a stolen session, is out - and marks the email
        verified, since reading the reset email proves the address is theirs."""
        assert self._pool is not None, "call connect() before reset_password()"
        password_hash = bcrypt.hashpw(new_password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                user_id = await conn.fetchval(
                    "DELETE FROM email_tokens WHERE token_hash = $1 AND purpose = $2 AND expires_at > now() RETURNING user_id",
                    _hash_token(token),
                    PASSWORD_RESET,
                )
                if user_id is None:
                    return None
                row = await conn.fetchrow(
                    f"""
                    UPDATE users
                    SET password_hash = $2,
                        token_version = token_version + 1,
                        email_verified_at = COALESCE(email_verified_at, now())
                    WHERE id = $1
                    RETURNING {_USER_COLUMNS}
                    """,
                    user_id,
                    password_hash,
                )
        return _row_to_user(row)

# Module-level singleton, matching airport_lookup.py's pattern - call
# `await user_store.connect()` once at app startup before first use.
user_store = UserStore()
