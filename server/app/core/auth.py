from __future__ import annotations

import hashlib
import ipaddress
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Query, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.models.user import User

bearer_scheme = HTTPBearer(auto_error=False)
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]"}


@dataclass
class AuthContext:
    user_id: str
    username: str
    display_name: str
    is_admin: bool
    must_change_password: bool
    mode: str  # "local_bypass" | "jwt" | "disabled"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except Exception:
        return False


def hash_bridge_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_bridge_token() -> str:
    return f"bw_{secrets.token_urlsafe(32)}"


def _is_loopback_ip(raw_ip: str | None) -> bool:
    if not raw_ip:
        return False
    cleaned = raw_ip.strip().strip("[]")
    if "%" in cleaned:
        cleaned = cleaned.split("%", 1)[0]
    try:
        return ipaddress.ip_address(cleaned).is_loopback
    except ValueError:
        return False


def _is_trusted_proxy(raw_ip: str | None, cidrs: list[str]) -> bool:
    if not raw_ip:
        return False
    cleaned = raw_ip.strip().strip("[]")
    try:
        addr = ipaddress.ip_address(cleaned)
    except ValueError:
        return False
    for cidr in cidrs:
        try:
            if addr in ipaddress.ip_network(cidr, strict=False):
                return True
        except ValueError:
            continue
    return False


def _extract_host_without_port(host_header: str | None) -> str:
    if not host_header:
        return ""
    host = host_header.strip().lower()
    if host.startswith("["):
        end = host.find("]")
        return host[: end + 1] if end != -1 else host
    if ":" in host:
        return host.split(":", 1)[0]
    return host


def is_local_loopback_request(request: Request) -> bool:
    """仅当真实来源 IP 和 Host 均为本机回环地址时放行，严防 X-Forwarded-For 伪造。"""
    settings = get_settings()
    client_host = request.client.host if request.client else None
    if not client_host:
        return False

    host_name = _extract_host_without_port(request.headers.get("host"))
    if host_name not in LOOPBACK_HOSTS:
        return False

    xff = request.headers.get("x-forwarded-for")
    x_real_ip = request.headers.get("x-real-ip")

    if not xff and not x_real_ip:
        return _is_loopback_ip(client_host)

    # 存在代理头时，仅当直连来源属于受信任代理且整条转发链均为回环地址才视为本机请求
    if not _is_trusted_proxy(client_host, settings.trusted_proxy_cidrs):
        return False

    forwarded_ips: list[str] = []
    if xff:
        forwarded_ips.extend(part.strip() for part in xff.split(",") if part.strip())
    if x_real_ip:
        forwarded_ips.append(x_real_ip.strip())

    return bool(forwarded_ips) and all(_is_loopback_ip(ip) for ip in forwarded_ips)


def create_access_token(user: User, *, purpose: str = "access", expires_delta: timedelta | None = None) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    delta = expires_delta or timedelta(hours=settings.JWT_EXPIRE_HOURS)
    payload = {
        "sub": user.id,
        "username": user.username,
        "purpose": purpose,
        "iat": int(now.timestamp()),
        "exp": int((now + delta).timestamp()),
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def decode_token(token: str, *, expected_purpose: str | None = None) -> dict:
    settings = get_settings()
    try:
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token") from exc
    if expected_purpose and payload.get("purpose") != expected_purpose:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token purpose")
    return payload


async def _load_default_admin(db: AsyncSession) -> User | None:
    stmt = select(User).where(User.deleted_at.is_(None), User.is_admin.is_(True)).order_by(User.created_at.asc()).limit(1)
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def resolve_optional_auth(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    sse_token: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> AuthContext | None:
    settings = get_settings()
    raw_token = credentials.credentials if credentials else sse_token

    if raw_token:
        expected_purpose = "sse" if (sse_token and not credentials) else "access"
        try:
            payload = decode_token(raw_token, expected_purpose=expected_purpose)
            user_id = str(payload.get("sub") or "")
            stmt = select(User).where(User.id == user_id, User.deleted_at.is_(None))
            user = (await db.execute(stmt)).scalar_one_or_none()
            if user:
                return AuthContext(
                    user_id=user.id,
                    username=user.username,
                    display_name=user.display_name,
                    is_admin=user.is_admin,
                    must_change_password=user.must_change_password,
                    mode="jwt",
                )
        except HTTPException:
            if settings.AUTH_MODE == "required" or not is_local_loopback_request(request):
                return None

    if settings.AUTH_MODE == "disabled":
        admin = await _load_default_admin(db)
        return AuthContext(
            user_id=admin.id if admin else "local-owner",
            username=admin.username if admin else "local-owner",
            display_name=admin.display_name if admin else "Local Owner",
            is_admin=True,
            must_change_password=False,
            mode="disabled",
        )

    if settings.AUTH_MODE == "auto" and is_local_loopback_request(request):
        admin = await _load_default_admin(db)
        return AuthContext(
            user_id=admin.id if admin else "local-owner",
            username=admin.username if admin else "local-owner",
            display_name=admin.display_name if admin else "Local Owner",
            is_admin=True,
            must_change_password=False,
            mode="local_bypass",
        )

    return None


async def require_auth(
    ctx: AuthContext | None = Depends(resolve_optional_auth),
) -> AuthContext:
    if ctx is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    return ctx
