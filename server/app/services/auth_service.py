from __future__ import annotations

import logging
import secrets

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import hash_password, verify_password
from app.core.config import get_settings
from app.models.user import User

logger = logging.getLogger(__name__)


async def ensure_initial_admin(db: AsyncSession) -> None:
    settings = get_settings()
    username = settings.INIT_ADMIN_USERNAME.strip()
    if not username:
        return

    stmt = select(User).where(User.username == username, User.deleted_at.is_(None))
    user = (await db.execute(stmt)).scalar_one_or_none()

    if user is None:
        configured_pw = settings.INIT_ADMIN_PASSWORD.strip()
        raw_pw = configured_pw or secrets.token_urlsafe(12)
        user = User(
            username=username,
            display_name="Administrator",
            password_hash=hash_password(raw_pw),
            is_admin=True,
            must_change_password=not bool(configured_pw),
        )
        db.add(user)
        await db.commit()
        if not configured_pw:
            logger.warning(
                "\n========================================\n"
                "  bee-work 初始管理员账号\n"
                "  账号: %s\n"
                "  密码: %s\n"
                "  远程登录后请及时修改密码\n"
                "========================================",
                username,
                raw_pw,
            )
        return

    if settings.RESET_ADMIN_PASSWORD:
        configured_pw = settings.INIT_ADMIN_PASSWORD.strip()
        raw_pw = configured_pw or secrets.token_urlsafe(12)
        user.password_hash = hash_password(raw_pw)
        user.must_change_password = not bool(configured_pw)
        await db.commit()
        if not configured_pw:
            logger.warning("bee-work 管理员 %s 密码已重置为: %s", username, raw_pw)


async def authenticate_user(db: AsyncSession, username: str, password: str) -> User | None:
    stmt = select(User).where(User.username == username.strip(), User.deleted_at.is_(None))
    user = (await db.execute(stmt)).scalar_one_or_none()
    if not user or not verify_password(password, user.password_hash):
        return None
    return user
