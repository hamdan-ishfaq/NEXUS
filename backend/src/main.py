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

from src.observability import setup_logging, setup_sentry  # noqa: E402

setup_logging()
setup_sentry()

from src.db import init_db, close_db  # noqa: E402  (must follow load_dotenv)
from src.http import (  # noqa: E402  (must follow load_dotenv)
    RequestMiddleware, http_error_handler, validation_error_handler,
)
from src.ratelimit import close_redis  # noqa: E402  (must follow load_dotenv)
from src.mcp_server import endpoint as mcp_endpoint  # noqa: E402  (must follow load_dotenv)
from src.routers.items import router as items_router  # noqa: E402  (must follow load_dotenv)
from src.routers.businesses import router as businesses_router  # noqa: E402  (must follow load_dotenv)
from src.routers.stream import router as stream_router  # noqa: E402  (must follow load_dotenv)
from src.routers.documents import router as documents_router  # noqa: E402  (must follow load_dotenv)
from src.routers.auth import router as auth_router  # noqa: E402  (must follow load_dotenv)
from src.routers.webhook import router as webhook_router  # noqa: E402  (must follow load_dotenv)
from src.routers.analytics import router as analytics_router  # noqa: E402  (must follow load_dotenv)
from src.routers.share import router as share_router  # noqa: E402  (must follow load_dotenv)
from src.routers.gmail import router as gmail_router  # noqa: E402  (must follow load_dotenv)
from src.routers.health import router as health_router  # noqa: E402  (must follow load_dotenv)
from src.routers.keys import router as keys_router  # noqa: E402  (must follow load_dotenv)


@asynccontextmanager
async def lifespan(app: FastAPI):
    db_url = os.getenv("DATABASE_URL", "postgresql+asyncpg://nexus:nexus_password@localhost:5433/nexus_db")
    await init_db(db_url)
    stop_jobs = None
    if settings.run_jobs_in_api:
        from src import inline

        stop_jobs = inline.start()

    async with mcp_endpoint.running():
        yield

    if stop_jobs:
        stop_jobs()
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
app.include_router(health_router)
app.include_router(keys_router)
app.mount("/mcp", mcp_endpoint)


@app.get("/health")
async def health():
    return {"status": "ok", "version": "0.1.0"}
