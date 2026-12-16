"""
Travel-preferences HTTP endpoints, mounted on the main FastAPI app - the
settings-dialog side of preferences.py (the conversational side is the
save_preference tool, called by the agent itself).

Unlike the tool (a partial merge - see preferences.py), PUT here always
receives all fields from the dialog's form, so it's an effective full
replace: leaving a field blank in the dialog genuinely clears that
preference, which the tool alone can't do.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from airlines import normalize_airlines
from auth import get_current_user
from preferences import preference_store
from users import User

router = APIRouter(prefix="/api/preferences", tags=["preferences"])


class PreferencesOut(BaseModel):
    max_stops: int | None = None
    preferred_cabin: str | None = None
    preferred_airlines: list[str] = Field(default_factory=list)
    avoided_airlines: list[str] = Field(default_factory=list)
    max_price: int | None = None
    notes: str | None = None


class PreferencesIn(BaseModel):
    max_stops: int | None = None
    preferred_cabin: str | None = None
    preferred_airlines: list[str] = Field(default_factory=list)
    avoided_airlines: list[str] = Field(default_factory=list)
    max_price: int | None = None
    notes: str | None = None


@router.get("", response_model=PreferencesOut)
async def get_preferences(current_user: User = Depends(get_current_user)) -> PreferencesOut:
    prefs = await preference_store.get(current_user.id)
    return PreferencesOut(**prefs.__dict__)


@router.put("", response_model=PreferencesOut)
async def put_preferences(body: PreferencesIn, current_user: User = Depends(get_current_user)) -> PreferencesOut:
    fields = body.model_dump()
    # Names become codes; anything unrecognised is kept as typed rather than lost.
    for key in ("preferred_airlines", "avoided_airlines"):
        codes, unknown = normalize_airlines(fields[key])
        fields[key] = codes + unknown
    prefs = await preference_store.set_fields(current_user.id, **fields)
    return PreferencesOut(**prefs.__dict__)
