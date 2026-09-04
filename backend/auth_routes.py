"""
Registration/login HTTP endpoints, mounted on the main FastAPI app.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field

from auth import create_access_token, get_current_user
from users import EmailAlreadyRegistered, User, user_store

router = APIRouter(prefix="/api/auth", tags=["auth"])


class RegisterRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class UpdateProfileRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class UserOut(BaseModel):
    id: str
    name: str
    email: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


def _token_response(user: User) -> TokenResponse:
    return TokenResponse(
        access_token=create_access_token(user),
        user=UserOut(id=user.id, name=user.name, email=user.email),
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest) -> TokenResponse:
    try:
        user = await user_store.create_user(body.name, body.email, body.password)
    except EmailAlreadyRegistered:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists."
        ) from None
    return _token_response(user)


@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest) -> TokenResponse:
    user = await user_store.verify_credentials(body.email, body.password)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect email or password.")
    return _token_response(user)


@router.get("/me", response_model=UserOut)
async def me(current_user: User = Depends(get_current_user)) -> UserOut:
    return UserOut(id=current_user.id, name=current_user.name, email=current_user.email)


@router.patch("/me", response_model=TokenResponse)
async def update_profile(
    body: UpdateProfileRequest, current_user: User = Depends(get_current_user)
) -> TokenResponse:
    # Reissue the token: it carries `name` as a claim, so the old token
    # would keep showing the stale name until the user logged in again.
    updated = await user_store.update_name(current_user.id, body.name)
    return _token_response(updated)
