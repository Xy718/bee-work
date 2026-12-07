from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import (
    AuthContext,
    create_access_token,
    hash_password,
    is_local_loopback_request,
    require_auth,
    resolve_optional_auth,
    verify_password,
)
from app.core.config import get_settings
from app.core.database import get_db
from app.models.user import User
from app.services.auth_service import authenticate_user

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class ChangePasswordRequest(BaseModel):
    old_password: str | None = None
    new_password: str = Field(min_length=6, max_length=256)


@router.get("/session")
async def get_session(
    request: Request,
    ctx: AuthContext | None = Depends(resolve_optional_auth),
):
    settings = get_settings()
    local = is_local_loopback_request(request)
    auth_required = settings.AUTH_MODE == "required" or (settings.AUTH_MODE == "auto" and not local)
    if ctx is None:
        return {
            "auth_required": auth_required,
            "authenticated": False,
            "mode": "unauthenticated",
            "user": None,
        }
    return {
        "auth_required": auth_required,
        "authenticated": True,
        "mode": ctx.mode,
        "user": {
            "id": ctx.user_id,
            "username": ctx.username,
            "display_name": ctx.display_name,
            "is_admin": ctx.is_admin,
            "must_change_password": ctx.must_change_password,
        },
    }


@router.post("/login")
async def login(payload: LoginRequest, db: AsyncSession = Depends(get_db)):
    user = await authenticate_user(db, payload.username, payload.password)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password")
    token = create_access_token(user, purpose="access")
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user.id,
            "username": user.username,
            "display_name": user.display_name,
            "is_admin": user.is_admin,
            "must_change_password": user.must_change_password,
        },
    }


@router.post("/sse-token")
async def issue_sse_token(
    ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    if ctx.mode in ("local_bypass", "disabled"):
        return {"sse_token": ""}
    stmt = select(User).where(User.id == ctx.user_id, User.deleted_at.is_(None))
    user = (await db.execute(stmt)).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    settings = get_settings()
    token = create_access_token(
        user,
        purpose="sse",
        expires_delta=timedelta(seconds=settings.SSE_TOKEN_EXPIRE_SECONDS),
    )
    return {"sse_token": token}


@router.put("/password")
async def change_password(
    payload: ChangePasswordRequest,
    ctx: AuthContext = Depends(require_auth),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(User).where(User.id == ctx.user_id, User.deleted_at.is_(None))
    user = (await db.execute(stmt)).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if not user.must_change_password and ctx.mode == "jwt":
        if not payload.old_password or not verify_password(payload.old_password, user.password_hash):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Old password is incorrect")
    user.password_hash = hash_password(payload.new_password)
    user.must_change_password = False
    await db.commit()
    return {"ok": True}
