from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    APP_NAME: str = "bee-work"
    DATABASE_URL: str = "postgresql+asyncpg://beework:beework_dev_pw@127.0.0.1:55432/beework"
    JWT_SECRET: str = "dev-insecure-jwt-secret-change-me"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_HOURS: int = 168
    SSE_TOKEN_EXPIRE_SECONDS: int = 300

    # auto: 本机回环免登录，远程访问强制认证；required: 始终认证；disabled: 关闭认证
    AUTH_MODE: Literal["auto", "required", "disabled"] = "auto"
    TRUSTED_PROXIES: str = "127.0.0.1/32,::1/128"

    INIT_ADMIN_USERNAME: str = "admin"
    INIT_ADMIN_PASSWORD: str = ""
    RESET_ADMIN_PASSWORD: bool = False

    CORS_ORIGINS: str = "http://localhost:4517,http://127.0.0.1:4517"
    BRIDGE_HEARTBEAT_TIMEOUT_SECONDS: int = 45
    DEFAULT_MAX_COLLABORATION_DEPTH: int = 3

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.CORS_ORIGINS.split(",") if item.strip()]

    @property
    def trusted_proxy_cidrs(self) -> list[str]:
        return [item.strip() for item in self.TRUSTED_PROXIES.split(",") if item.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
