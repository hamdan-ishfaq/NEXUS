# NEXUS — Autonomous Inbound Intelligence System

A LangGraph multi-agent pipeline that processes every inbound item a business receives — email, document, support ticket — through five specialist agents with real-time dashboard visibility. Auto-handles high-confidence items. Routes everything else to human review with full context already prepared.

## Stack
LangGraph · LangChain · FastAPI · PostgreSQL · Redis · FAISS · React · Grok API · Docker Compose

## Quick start
```bash
cp backend/.env.example backend/.env
# Fill in GROK_API_KEY and SECRET_KEY in backend/.env
docker compose up -d
```

Backend: `http://localhost:8002`

## Development

### Backend
```bash
cd backend
uv sync
uv run uvicorn src.main:app --reload --port 8002
```

### Frontend
```bash
cd frontend
npm install
npm run dev
```

## Status
🚧 Active development
