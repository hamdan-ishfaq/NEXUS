#!/usr/bin/env bash
# One part of the local stack for the browser test: api, worker, scheduler or web.
# The language model is a stub; PostgreSQL and Redis are real (DATABASE_URL, REDIS_URL).
set -euo pipefail
cd "$(dirname "$0")/.."

export DATABASE_URL="${DATABASE_URL:-postgresql+asyncpg://nexus:nexus_password@localhost:5433/nexus_db}"
export REDIS_URL="${REDIS_URL:-redis://localhost:6380/0}"
export ENVIRONMENT=test
export SECRET_KEY=browser-test-secret-key-0123456789abcdef
export WEBHOOK_SECRET=browser-test-webhook-secret-0123456789abcdef
export ALLOWED_ORIGINS="http://127.0.0.1:${E2E_WEB_PORT:-5173}"
export KB_BASE_PATH="${KB_BASE_PATH:-$PWD/test-results-kb}"
export CELERY_QUEUE="${CELERY_QUEUE:-nexus-e2e}"
export GMAIL_USER="" GMAIL_APP_PASSWORD="" SLACK_WEBHOOK_URL="" GROQ_API_KEY=""
export DEMO_MODE=true
export AUTO_SEND_ENABLED=false OUTBOUND_SENDING_ENABLED=false

PYTHON="${PYTHON:-python}"
cd ../backend
export PYTHONPATH="$PWD:$PWD/tests"
# The worker and scheduler log to stderr: Playwright stops reading stdout once they are
# ready, and a worker that cannot write its log stops working.
case "$1" in
  api)
    "$PYTHON" -m alembic upgrade head
    exec "$PYTHON" -m uvicorn demo_api:app --port "${E2E_API_PORT:-8002}" ;;
  worker) exec "$PYTHON" -m celery -A demo_worker worker --pool=threads --concurrency=1 --loglevel=info 1>&2 ;;
  scheduler) exec "$PYTHON" -m celery -A src.worker beat --loglevel=info -s "${TMPDIR:-/tmp}/nexus-e2e-beat" 1>&2 ;;
  web)
    cd ../frontend
    export API_URL="http://127.0.0.1:${E2E_API_PORT:-8002}"
    exec npx vite --host 127.0.0.1 --port "${E2E_WEB_PORT:-5173}" --strictPort ;;
esac
