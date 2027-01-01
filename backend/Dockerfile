# One image for the API, the worker, the scheduler and the migration step.
# CPU only. EXTRAS="[ml]" adds the local fallback model (torch with CUDA,
# several GB); docker-compose.gpu.yml does that.
ARG PYTHON_IMAGE=python:3.11-slim-bookworm

# ── Dependencies ─────────────────────────────────────────────────────────
FROM ${PYTHON_IMAGE} AS deps
ARG EXTRAS=""
WORKDIR /build
COPY pyproject.toml .
RUN python -m venv /opt/venv \
 && python -c "import tomllib, os; p = tomllib.load(open('pyproject.toml', 'rb'))['project']; \
extra = os.environ['EXTRAS'].strip('[]'); \
print('\n'.join(p['dependencies'] + (p['optional-dependencies'][extra] if extra else [])))" > requirements.txt \
 && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt \
 && /opt/venv/bin/pip uninstall -y pip

# ── Embedding model (src/services/embeddings.py has the same revision) ───
FROM ${PYTHON_IMAGE} AS model
COPY fetch_model.py /tmp/fetch_model.py
RUN python /tmp/fetch_model.py /opt/model

# ── Runtime ──────────────────────────────────────────────────────────────
FROM ${PYTHON_IMAGE}
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH=/opt/venv/bin:$PATH \
    EMBEDDING_MODEL_DIR=/opt/model \
    KB_BASE_PATH=/app/data/kb \
    HF_HOME=/app/data/hf \
    MALLOC_ARENA_MAX=2
RUN useradd --uid 1000 --create-home app
WORKDIR /app
COPY --from=deps /opt/venv /opt/venv
COPY --from=model /opt/model /opt/model
COPY alembic.ini .
COPY alembic/ ./alembic/
COPY src/ ./src/
RUN mkdir -p /app/data/kb && chown -R app:app /app/data
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/health/live' % os.getenv('PORT', '8000'), timeout=4)"
CMD ["sh", "-c", "exec uvicorn src.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
