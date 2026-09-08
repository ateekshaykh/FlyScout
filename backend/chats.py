"""
Chat history: persisted transcripts for the sidebar and page-reload resume,
backed by Postgres (see the `chats` / `chat_messages` tables in schema.sql).

IMPORTANT - this store is DISPLAY-ONLY. Nothing here is ever read back into
the agent's own context (its SQLiteSession/SessionState in main.py). Flight
prices, availability, and Google's booking tokens are all live and go stale
within minutes - reopening an old chat must never let the model answer (or
book) off of what it found last time. main.py enforces this structurally: a
fresh SQLiteSession + SessionState is built for every WebSocket connection
regardless of which chat_id it's attached to, so there is nothing here for
the agent to accidentally rehydrate even if this store were more than plain
rows the frontend renders.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

import asyncpg

_TITLE_MAX_LEN = 60


@dataclass(frozen=True)
class Chat:
    id: str
    title: str
    updated_at: str  # ISO 8601 - asyncpg gives us a datetime; str() it at the edge


def derive_title(first_message: str) -> str:
    """First user message, trimmed to a short sidebar-friendly title.

    Breaks on the last word boundary before the limit when there's a
    reasonable one to break on, so titles don't end mid-word - otherwise a
    hard cut. Either way an ellipsis marks that it was shortened.
    """
    text = " ".join(first_message.split())  # collapse whitespace/newlines
    if len(text) <= _TITLE_MAX_LEN:
        return text or "New chat"

    cut = text[:_TITLE_MAX_LEN]
    last_space = cut.rfind(" ")
    # Only break on the space if it doesn't throw away most of the budget.
    if last_space > _TITLE_MAX_LEN * 0.6:
        cut = cut[:last_space]
    return cut.rstrip() + "…"


class ChatStore:
    def __init__(self) -> None:
        self._pool: asyncpg.Pool | None = None

    async def connect(self, dsn: str | None = None) -> None:
        self._pool = await asyncpg.create_pool(dsn or os.environ["DATABASE_URL"])

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    async def create_chat(self, user_id: str, title: str) -> Chat:
        assert self._pool is not None, "call connect() before create_chat()"
        row = await self._pool.fetchrow(
            "INSERT INTO chats (user_id, title) VALUES ($1, $2) RETURNING id, title, updated_at",
            user_id,
            title,
        )
        return Chat(id=str(row["id"]), title=row["title"], updated_at=row["updated_at"].isoformat())

    async def list_chats(self, user_id: str) -> list[Chat]:
        assert self._pool is not None, "call connect() before list_chats()"
        rows = await self._pool.fetch(
            "SELECT id, title, updated_at FROM chats WHERE user_id = $1 ORDER BY updated_at DESC",
            user_id,
        )
        return [Chat(id=str(r["id"]), title=r["title"], updated_at=r["updated_at"].isoformat()) for r in rows]

    async def get_chat(self, chat_id: str, user_id: str) -> Chat | None:
        """Ownership-scoped lookup - used both by the REST routes and to
        validate a chat_id the websocket is asked to resume into. Returns
        None for a chat_id that doesn't exist OR belongs to someone else -
        deliberately not distinguishing the two, same reasoning as
        users.py's verify_credentials (don't leak existence to a non-owner)."""
        assert self._pool is not None, "call connect() before get_chat()"
        row = await self._pool.fetchrow(
            "SELECT id, title, updated_at FROM chats WHERE id = $1 AND user_id = $2",
            chat_id,
            user_id,
        )
        if row is None:
            return None
        return Chat(id=str(row["id"]), title=row["title"], updated_at=row["updated_at"].isoformat())

    async def append_message(
        self,
        chat_id: str,
        kind: str,
        *,
        text: str | None = None,
        payload: dict | None = None,
        tone: str | None = None,
    ) -> None:
        assert self._pool is not None, "call connect() before append_message()"
        payload_json = json.dumps(payload) if payload is not None else None
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    """
                    INSERT INTO chat_messages (chat_id, kind, text, payload, tone)
                    VALUES ($1, $2, $3, $4::jsonb, $5)
                    """,
                    chat_id,
                    kind,
                    text,
                    payload_json,
                    tone,
                )
                await conn.execute("UPDATE chats SET updated_at = now() WHERE id = $1", chat_id)

    async def delete_chat(self, chat_id: str, user_id: str) -> bool:
        """Deletes a chat (and, via ON DELETE CASCADE, its messages) if it
        exists and belongs to user_id. Returns whether a row was actually
        deleted, so the caller can 404 on a missing/not-owned chat."""
        assert self._pool is not None, "call connect() before delete_chat()"
        result = await self._pool.execute("DELETE FROM chats WHERE id = $1 AND user_id = $2", chat_id, user_id)
        # asyncpg's execute() returns a status string like "DELETE 1" / "DELETE 0".
        return result.split()[-1] != "0"

    async def list_messages(self, chat_id: str) -> list[dict]:
        """Rows shaped for direct JSON-response use - `kind`/`text`/`payload`/
        `tone`, ready for the frontend to map into ChatItem[] with no
        further translation."""
        assert self._pool is not None, "call connect() before list_messages()"
        rows = await self._pool.fetch(
            "SELECT kind, text, payload, tone FROM chat_messages WHERE chat_id = $1 ORDER BY created_at",
            chat_id,
        )
        return [
            {
                "kind": r["kind"],
                "text": r["text"],
                "payload": json.loads(r["payload"]) if r["payload"] is not None else None,
                "tone": r["tone"],
            }
            for r in rows
        ]


# Module-level singleton, matching users.py's pattern.
chat_store = ChatStore()
