"""
NEXUS Backend — FastAPI entry point
"""

import os
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

load_dotenv()

from src.config import get_settings  # noqa: E402  (must follow load_dotenv)

settings = get_settings()
settings.check_startup()  # refuse to start with missing or weak secrets

from src.db import init_db, close_db  # noqa: E402  (must follow load_dotenv)
from src.http import (  # noqa: E402  (must follow load_dotenv)
    RequestMiddleware, http_error_handler, validation_error_handler,
)
from src.ratelimit import close_redis  # noqa: E402  (must follow load_dotenv)
from src.routers.items import router as items_router  # noqa: E402  (must follow load_dotenv)
from src.routers.businesses import router as businesses_router  # noqa: E402  (must follow load_dotenv)
from src.routers.stream import router as stream_router  # noqa: E402  (must follow load_dotenv)
from src.routers.documents import router as documents_router  # noqa: E402  (must follow load_dotenv)
from src.routers.auth import router as auth_router  # noqa: E402  (must follow load_dotenv)
from src.routers.webhook import router as webhook_router  # noqa: E402  (must follow load_dotenv)
from src.routers.analytics import router as analytics_router  # noqa: E402  (must follow load_dotenv)
from src.routers.share import router as share_router  # noqa: E402  (must follow load_dotenv)
from src.routers.gmail import router as gmail_router  # noqa: E402  (must follow load_dotenv)


@asynccontextmanager
async def lifespan(app: FastAPI):
    db_url = os.getenv("DATABASE_URL", "postgresql+asyncpg://nexus:nexus_password@localhost:5433/nexus_db")
    await init_db(db_url)

    # Gmail auto-scheduler — polls every 5 minutes, whitelist-only
    import asyncio
    from src.services.gmail_service import poll_and_process

    GMAIL_BUSINESS_ID = os.getenv("WEBHOOK_DEFAULT_BUSINESS_ID", "")
    POLL_INTERVAL = 300  # 5 minutes — change to 60 for production

    async def gmail_scheduler():
        while True:
            try:
                gmail_user = os.getenv("GMAIL_USER", "")
                if gmail_user and GMAIL_BUSINESS_ID:
                    import logging
                    logging.getLogger(__name__).info("[SCHEDULER] Polling Gmail...")
                    loop = asyncio.get_event_loop()
                    await loop.run_in_executor(
                        None, poll_and_process, GMAIL_BUSINESS_ID, True
                    )
            except Exception as e:
                import logging
                logging.getLogger(__name__).error(f"[SCHEDULER] Error: {e}")
            await asyncio.sleep(POLL_INTERVAL)

    scheduler_task = asyncio.create_task(gmail_scheduler())

    yield

    scheduler_task.cancel()
    await close_redis()
    await close_db()


app = FastAPI(
    title="NEXUS",
    version="0.1.0",
    description="Autonomous inbound processing — LangGraph multi-agent pipeline",
    lifespan=lifespan,
    # API docs only on developer and test machines.
    docs_url="/docs" if settings.is_local else None,
    redoc_url="/redoc" if settings.is_local else None,
    openapi_url="/openapi.json" if settings.is_local else None,
)

app.add_exception_handler(StarletteHTTPException, http_error_handler)
app.add_exception_handler(RequestValidationError, validation_error_handler)

# The last middleware added is the outermost one, so CORS also covers errors.
app.add_middleware(RequestMiddleware, hsts=not settings.is_local)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.origins_list,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    expose_headers=["X-Request-ID"],
)
app.include_router(items_router)
app.include_router(businesses_router)
app.include_router(stream_router)
app.include_router(documents_router)
app.include_router(auth_router)
app.include_router(webhook_router)
app.include_router(analytics_router)
app.include_router(share_router)
app.include_router(gmail_router)


@app.get("/health")
async def health():
    return {"status": "ok", "version": "0.1.0"}
