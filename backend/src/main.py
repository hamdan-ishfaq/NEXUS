"""
NEXUS Backend — FastAPI entry point
"""

import os
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

load_dotenv()

from src.db import init_db, close_db
from src.routers.items import router as items_router
from src.routers.businesses import router as businesses_router
from src.routers.stream import router as stream_router
from src.routers.documents import router as documents_router
from src.routers.auth import router as auth_router
from src.routers.webhook import router as webhook_router
from src.routers.analytics import router as analytics_router
from src.routers.share import router as share_router
from src.routers.gmail import router as gmail_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    db_url = os.getenv("DATABASE_URL", "postgresql+asyncpg://nexus:nexus_password@localhost:5433/nexus_db")
    await init_db(db_url)
    yield
    await close_db()


app = FastAPI(
    title="NEXUS",
    version="0.1.0",
    description="Autonomous inbound processing — LangGraph multi-agent pipeline",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:5173", "*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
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
