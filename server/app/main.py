from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from alembic.config import Config
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from alembic import command
from app.api import api_router
from app.core.config import get_settings
from app.core.database import get_session_factory
from app.services.auth_service import ensure_initial_admin
from app.services.schedule_service import schedule_runner_loop
from app.services.seed_service import ensure_seed_data

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
logger = logging.getLogger(__name__)


def run_alembic_upgrade() -> None:
    root = Path(__file__).resolve().parents[1]
    alembic_ini = root / "alembic.ini"
    if not alembic_ini.exists():
        return
    cfg = Config(str(alembic_ini))
    cfg.set_main_option("script_location", str(root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", get_settings().DATABASE_URL)
    command.upgrade(cfg, "head")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    if not settings.DATABASE_URL.startswith("sqlite"):
        await asyncio.to_thread(run_alembic_upgrade)
    factory = get_session_factory()
    async with factory() as db:
        await ensure_initial_admin(db)
        await ensure_seed_data(db)
    stop_event = asyncio.Event()
    sched_task = asyncio.create_task(schedule_runner_loop(stop_event))
    logger.info("bee-work server started (AUTH_MODE=%s)", settings.AUTH_MODE)
    try:
        yield
    finally:
        stop_event.set()
        sched_task.cancel()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="bee-work Server", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(api_router)
    return app


app = create_app()
