"""
Chat history HTTP endpoints, mounted on the main FastAPI app.

Read-only from the REST side - chats/messages are actually created by the
WebSocket chat loop (see main.py's _run_chat_loop). These endpoints exist so
the sidebar can list past chats and so reopening one can hydrate the
transcript before the websocket connects.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from auth import get_current_user
from chats import chat_store
from users import User

router = APIRouter(prefix="/api/chats", tags=["chats"])


class ChatSummary(BaseModel):
    id: str
    title: str
    updated_at: str


class ChatMessageOut(BaseModel):
    kind: str
    text: str | None = None
    payload: dict | None = None
    tone: str | None = None


@router.get("", response_model=list[ChatSummary])
async def list_chats(current_user: User = Depends(get_current_user)) -> list[ChatSummary]:
    chats = await chat_store.list_chats(current_user.id)
    return [ChatSummary(id=c.id, title=c.title, updated_at=c.updated_at) for c in chats]


@router.get("/{chat_id}/messages", response_model=list[ChatMessageOut])
async def get_chat_messages(chat_id: str, current_user: User = Depends(get_current_user)) -> list[ChatMessageOut]:
    chat = await chat_store.get_chat(chat_id, current_user.id)
    if chat is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat not found.")
    messages = await chat_store.list_messages(chat_id)
    return [ChatMessageOut(**m) for m in messages]


@router.delete("/{chat_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_chat(chat_id: str, current_user: User = Depends(get_current_user)) -> None:
    deleted = await chat_store.delete_chat(chat_id, current_user.id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat not found.")
