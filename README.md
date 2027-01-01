# NEXUS — Autonomous Inbound Processing

> An AI system that reads your inbox, understands context, drafts responses, and either sends them automatically or escalates to human review — all without manual input.

![Pipeline](https://img.shields.io/badge/LangGraph-5--Agent%20Pipeline-blue)
![MCP](https://img.shields.io/badge/MCP-client%20%2B%20server-black)
![RAG](https://img.shields.io/badge/RAG-BM25%20%2B%20FAISS%20%2B%20Cohere-green)
![Gmail](https://img.shields.io/badge/Gmail-IMAP%20%2B%20SMTP%20Auto--Reply-red)
![Stack](https://img.shields.io/badge/Stack-FastAPI%20%2B%20React%20%2B%20PostgreSQL-purple)

---

## Screenshots

The public start page: a worked example with invented data and stored model answers. The routing decision is computed live by the same rules as the backend.

![Start page with a sample message, its sources and the decision](docs/images/start.png)

Review: the draft beside its sources, what was looked up in the order system, and a refund that waits for approval.

![Review screen](docs/images/review.png)

History: who decided, and what happened to the reply.

![Message history with an unclear delivery](docs/images/history.png)

The model in these screenshots is a stub, not a real language model.

## What It Does

NEXUS takes in messages (Gmail, webhooks, the API, the dashboard), saves each one, and runs it through a 5-agent LangGraph pipeline in a background worker. The result is either:
- **Human review** (the default): a draft waits until a person approves, edits or rejects it
- **Automatic reply**, only when both `OUTBOUND_SENDING_ENABLED` and `AUTO_SEND_ENABLED` are on

Nothing is e-mailed unless `OUTBOUND_SENDING_ENABLED=true`; it is off by default. How saving, retries, approval and sending work, and their limits: [docs/architecture.md](docs/architecture.md).

Drafts are written from your knowledge base, and the writer is asked to cite the policies it uses. Earlier messages from the same sender to the same business are passed to the writer.

---

## Live Demo Features

| Feature | Status |
|--------|--------|
| 5-agent LangGraph pipeline | ✅ |
| Hybrid BM25 + FAISS RAG (Cohere reranking when `COHERE_API_KEY` is set) | ✅ |
| Agents use a business's own systems over MCP; refunds and other changes wait for a person ([docs/mcp.md](docs/mcp.md)) | ✅ |
| NEXUS as an MCP server for Claude Desktop, Cursor and others | ✅ |
| Evaluation: scripted behaviour checks in CI, a small real-model run by hand ([docs/evaluation.md](docs/evaluation.md)) | ✅ |
| Document search over MCP: sources shown; no evidence or server down sends the message to a person ([docs/mcp.md](docs/mcp.md)) | ✅ |
| Per-message trace: steps, tool calls, tokens, time (`GET /api/items/{id}/trace`) | ✅ |
| Gmail IMAP polling + SMTP replies (off by default) | ✅ |
| Background workers with checkpoints, retries and an outbox | ✅ |
| Conversation memory (same sender, same business) | ✅ |
| Learning from approved answers (off by default, it stores customer messages) | ✅ |
| CSAT rating footer in every reply | ✅ |
| Slack notifications for human review | ✅ |
| Knowledge base import from URLs (importing a URL again replaces it) | ✅ |
| Shareable read-only client dashboard | ✅ |
| Document Intelligence (PDF + risk flags) | ✅ |
| LangSmith observability | ✅ |
| JWT auth + multi-tenant isolation | ✅ |
| Docker (CPU only; GPU optional) | ✅ |

---

## Pipeline Architecture

```
Inbound Email / Ticket / Document
          │
          ▼
    ┌─────────────┐
    │   TRIAGE    │  classify category, urgency, sentiment
    └──────┬──────┘
           │
    ┌──────▼──────┐
    │   CONTEXT   │  BM25 + FAISS hybrid search → Cohere rerank (if configured)
    └──────┬──────┘  + earlier messages from the same sender
           │
    ┌──────▼──────┐
    │  RESEARCH   │  the business's own tools over MCP; may propose an action
    └──────┬──────┘  skipped when the documents are enough and no search server is connected
           │
    ┌──────▼──────┐
    │    DRAFT    │  KB-grounded response with customer history
    └──────┬──────┘
           │
    ┌──────▼──────┐
    │   QUALITY   │  ready / rewrite (→ DRAFT) / fact missing (→ RESEARCH) / person
    └──────┬──────┘
           │
    ┌──────▼──────┐
    │   ROUTER    │  quality ≥ 0.75 + support/billing/sales → AUTO
    └──────┬──────┘  else → HUMAN + Slack notification
                    AUTO only when AUTO_SEND_ENABLED and OUTBOUND_SENDING_ENABLED
                    are true (both default off) and there is a reply address;
                    otherwise the item goes to a person
           │
    ┌──────┴──────┐
    │             │
  AUTO         HUMAN
  REPLY        REVIEW
  + CSAT      QUEUE
```

---

## Tech Stack

```
Backend:      FastAPI + Celery + LangGraph 0.6 (PostgreSQL checkpointer) + SQLAlchemy
LLM:          Groq API: openai/gpt-oss-120b (research, draft; GROQ_MODEL),
              openai/gpt-oss-20b (triage, quality; GROQ_FAST_MODEL)
              qwen/qwen3.8-27b when one is at its limit (GROQ_BACKUP_MODEL)
Tools:        Model Context Protocol, client and server (official Python SDK)
RAG:          FAISS + BM25 (rank_bm25) + Cohere reranking
Embeddings:   all-MiniLM-L6-v2 on ONNX Runtime (CPU)
Database:     PostgreSQL 15 (Docker)
Queue/cache:  Redis 7 (Docker)
Auth:         JWT (python-jose) + bcrypt (passlib 4.0.1)
Frontend:     React + Vite + Tailwind
Observability: LangSmith
Email:        Gmail IMAP + SMTP (App Password)
Notifications: Slack Incoming Webhooks
```

---

## Project Structure

```
nexus/
├── backend/
│   ├── src/
│   │   ├── agents/          # LangGraph pipeline
│   │   │   ├── graph.py     # State machine + router + Slack notify
│   │   │   ├── triage.py    # Agent 1: category, urgency, needs a lookup?
│   │   │   ├── context.py   # Agent 2: hybrid RAG + sender history
│   │   │   ├── research.py  # Agent 3: tool calls, proposed actions
│   │   │   ├── draft.py     # Agent 4: KB-grounded writer
│   │   │   ├── quality.py   # Agent 5: verdict that steers the graph
│   │   │   ├── tools.py     # built-in tools: search_kb, web_search
│   │   │   └── state.py     # AgentState TypedDict
│   │   ├── routers/         # FastAPI endpoints
│   │   ├── services/
│   │   │   ├── kb_service.py      # BM25 + FAISS indexing from saved KB documents
│   │   │   ├── gmail_service.py   # IMAP poll + SMTP + whitelist
│   │   │   ├── slack_service.py   # Human review notifications
│   │   │   ├── tool_servers.py    # MCP client: the business's own systems
│   │   │   └── actions.py         # Runs approved actions, at most once
│   │   ├── mcp_server.py    # NEXUS as an MCP server at /mcp/
│   │   ├── db.py            # SQLAlchemy models
│   │   ├── auth.py          # JWT helpers
│   │   ├── worker.py        # Celery tasks and schedule
│   │   └── main.py          # FastAPI app
│   ├── Dockerfile
│   └── pyproject.toml
├── frontend/
│   └── src/
│       ├── pages/
│       │   ├── start/           # Public start page with the worked example
│       │   ├── Dashboard.jsx    # App shell and navigation
│       │   ├── ReviewPage.jsx   # Queue and the message being decided
│       │   ├── ComposePage.jsx, DocumentsPage.jsx, HistoryPage.jsx
│       │   ├── AuthPage.jsx     # Login/register
│       │   └── ShareView.jsx    # Public read-only view
│       ├── components/
│       │   ├── PipelineCard.jsx         # One message: draft, sources, decision
│       │   ├── Tour.jsx                 # First-run guided path
│       │   ├── Analytics.jsx            # Results
│       │   ├── GmailPanel.jsx, SharePanel.jsx
│       │   └── KBPanel.jsx, DocumentIntelligence.jsx
│       └── lib/routing.js       # Copy of the routing rules for the start page
├── docker-compose.yml
└── data/kb/                 # saved KB documents and their indexes (gitignored)
```

---

## Setup

### Prerequisites
- Python 3.11.5+
- Node 20+
- Docker + Docker Compose
- Groq API key (free at console.groq.com; limits are per model and day)

### Quick start with Docker

```bash
cp backend/.env.example backend/.env   # add GROQ_API_KEY
docker compose up -d --build           # migrates, then API on :8002, worker, scheduler
```

Then run the frontend (step 5). Documents in `./data` from an older setup can be copied into
the new volume with `docker compose cp ./data/. backend:/app/data/`.

Hosting it, with costs and limits: [docs/deployment.md](docs/deployment.md).

### 1. Clone and configure

```bash
git clone https://github.com/hamdan-ishfaq/NEXUS.git
cd nexus
cp backend/.env.example backend/.env
# Edit .env with your API keys
```

### 2. Required environment variables

```env
DATABASE_URL=postgresql+asyncpg://nexus:nexus_password@localhost:5433/nexus_db
GROQ_API_KEY=your_groq_key
COHERE_API_KEY=your_cohere_key          # free tier available
LANGCHAIN_API_KEY=your_langsmith_key    # optional, for observability
KB_BASE_PATH=../data/kb                  # relative to backend/
WEBHOOK_DEFAULT_BUSINESS_ID=your_business_uuid
GMAIL_USER=your@gmail.com
GMAIL_APP_PASSWORD=your_app_password    # Google Account → 2FA → App Passwords
SLACK_WEBHOOK_URL=https://hooks.slack.com/...  # optional
OUTBOUND_SENDING_ENABLED=false                   # true allows any e-mail to be sent; off by default
AUTO_SEND_ENABLED=false                          # true also allows replies without a person
AUTO_LEARN_ENABLED=false                         # true adds approved answers, with the customer's message, to the knowledge base
SECRET_KEY=                               # 32+ random characters
WEBHOOK_SECRET=                           # 32+ random characters
ENVIRONMENT=development                   # unset means production
ALLOWED_ORIGINS=http://localhost:5173
```

Outside `development` and `test` the backend refuses to start when `SECRET_KEY` or
`WEBHOOK_SECRET` is missing or weak, or when the example database password is still in
`DATABASE_URL`. In development an empty `SECRET_KEY` is replaced by a random one, so logins
end when the backend restarts.

### 3. Start database and cache

```bash
docker compose up -d db cache
```

### 4. Run backend

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install uv
uv pip install -e ".[dev]"
alembic upgrade head
uvicorn src.main:app --host 0.0.0.0 --port 8002 --reload
```

Messages are processed by a worker, so start it and the scheduler in two more terminals
(in `backend`, same environment). Without the worker, items stay "queued".

```bash
celery -A src.worker worker --loglevel=info
celery -A src.worker beat --loglevel=info      # exactly one
```

With Docker Compose the `migrate`, `worker` and `scheduler` services do this.

### 5. Run frontend

```bash
cd frontend
npm install
npm run dev -- --host
```

Open `http://localhost:5173`. The start page needs no account. Creating a workspace creates
your own business; "Load sample data" adds two invented documents and three messages (they go
through your model like real ones), and a guided tour walks through one message.

### 6. Demo an inbound webhook

Webhooks must be signed. Get your business's key (the login response has `access_token`
and `business_id`), then send a signed message:

```bash
curl -H "Authorization: Bearer $TOKEN" http://localhost:8002/api/businesses/$BID/webhook-secret
cd backend
NEXUS_WEBHOOK_KEY=<secret from above> python scripts/send_test_webhook.py $BID "I was charged twice"
```

Or, logged in, without a signature: `POST /webhook/test/$BID` with the same
`Authorization` header.

### Tests

The tests need PostgreSQL and Redis (`docker compose up -d db cache`). They run the
migrations and only add rows with random names.

```bash
cd backend && pytest
```

The review tests in `tests/test_item_review.py` run only when `NEXUS_TEST_DATABASE_URL` is
set. They **drop and rebuild the `public` schema** of that database, so point it at a
throwaway one. Frontend tests and lint: `cd frontend && npm test && npm run lint`.

The routing rules exist twice (`backend/src/agents/routing.py` and `frontend/src/lib/routing.js`);
both test suites read `backend/tests/fixtures/routing_cases.json`.

Browser tests run the real API, worker, scheduler and dev server with a stub model
(`backend/tests/demo_stub.py`). They need PostgreSQL, Redis and the backend installed:

```bash
cd frontend
npx playwright install chromium
DATABASE_URL=... REDIS_URL=... PYTHON=../backend/.venv/bin/python npm run e2e
```

---

## n8n

An importable workflow sends a message from a mailbox or form to NEXUS, waits for the result
and notifies a person. It cannot approve anything: [integrations/n8n](integrations/n8n/README.md).

---

## Security

- Every route needs a login and membership of the business it touches, except `/health*`,
  register, login, share links and signed webhooks (including the signed status route). A test fails when a new route is not covered.
- Another business's data answers 404.
- Login and register are rate limited in Redis.
- Webhooks: generic uses HMAC-SHA256 over timestamp, business ID and body with a key per
  business; Mailgun and SendGrid use their own signatures. Timestamps older than 5 minutes
  and repeated requests are refused. A webhook without a configured key is switched off.
- Share links are random, read-only, limited to one business and expire after at most 90 days.
  Anyone who has the link sees recent message previews and drafts. Tokens are removed from
  the backend's logs; a proxy in front of it may still log them.
- The knowledge base URL crawl fetches public `http`/`https` addresses only, checks every
  redirect, and limits size and time.
- The Gmail mailbox belongs to the business in `WEBHOOK_DEFAULT_BUSINESS_ID`; only its
  members can use the Gmail routes.

---

## Key API Endpoints

```
POST /auth/register          — create account
POST /auth/login             — JWT token (24h)
POST /api/stream/process     — save a message and stream its progress (SSE)
GET  /api/stream/{item_id}   — follow an item again (?after=<event id>)
PATCH /api/items/{id}        — approve / edit / reject a draft
POST /api/items/{id}/retry   — queue a failed item again
GET  /api/items/{id}/trace   — time, tokens and tool calls of each step
POST /api/items/{id}/delivery — send a held, failed or unclear reply, or mark it sent
POST /api/businesses/{id}/kb          — add KB document
POST /api/businesses/{id}/kb/crawl    — crawl URL into KB
POST /api/gmail/connect      — connect Gmail inbox
POST /api/gmail/poll         — manual poll trigger
GET  /api/analytics/{id}     — category/quality/volume metrics
GET  /api/share/view/{token} — public dashboard (no auth)
POST /webhook/generic/{id}   — ingest from any webhook source (signed)
POST /webhook/generic/{id}/status — where an item stands (signed, read only)
```

---

## Gmail Setup

1. Enable 2-Factor Authentication on your Google Account
2. Go to Google Account → Security → App Passwords
3. Generate an app password for "Mail"
4. Add to `.env` as `GMAIL_APP_PASSWORD`
5. Check it under Connections (shown only to the business in `WEBHOOK_DEFAULT_BUSINESS_ID`)

The scheduler polls every 5 minutes and only processes emails whose From address is exactly on the allow-list (`ALLOWED_SENDERS` in `services/gmail_service.py`); other emails are untouched. This is a filter, not proof of who wrote: a From header can be forged. An email is marked read only after it is saved.

---

## Shareable Client Dashboard

Generate a read-only link under Connections and send it to clients during sales calls. They see live automation stats, recent items, and pipeline performance — no login required, auto-refreshes every 10 seconds.

---

## Built For

Upwork freelance projects in:
- Customer support automation
- Email triage and auto-response agents
- Document processing and risk analysis
- Agentic workflow implementation

---

## License

MIT
