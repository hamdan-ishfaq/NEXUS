import secrets
from functools import lru_cache
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Auth. No default secrets: outside development/test the app refuses to
    # start when a secret is missing or weak (see check_secrets).
    secret_key: str = ""
    webhook_secret: str = ""            # signs generic webhooks, see webhook_auth.py
    mailgun_signing_key: str = ""       # empty = Mailgun webhook disabled
    sendgrid_webhook_public_key: str = ""  # empty = SendGrid webhook disabled
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 1440

    # Database
    database_url: str = "postgresql+asyncpg://nexus:nexus_password@localhost:5433/nexus_db"

    # Redis
    redis_url: str = "redis://localhost:6380/0"

    # Groq (GROQ_API_KEY). Models are retired now and then: see
    # https://console.groq.com/docs/deprecations and change these without a code change.
    groq_model: str = "openai/gpt-oss-120b"       # triage, research, draft
    groq_fast_model: str = "openai/gpt-oss-20b"   # quality check

    # Grok
    grok_api_key: str = ""
    grok_base_url: str = "https://api.x.ai/v1"
    grok_model_heavy: str = "grok-2-1212"
    grok_model_fast: str = "grok-3-mini"

    # Local LLM
    force_local_llm: bool = False
    local_model_name: str = "microsoft/Phi-3-mini-4k-instruct"
    local_model_device: str = "cuda"

    # CORS
    allowed_origins: str = "http://localhost:5173,http://localhost:8002"

    # App. Unset means production, so a forgotten variable cannot relax the checks.
    environment: str = "production"

    # Automatic sending. OFF by default: while off, nothing is sent automatically
    # on any path (including Gmail); items that would have been automatic are
    # routed to human review and marked "Would have been automatic".
    auto_send_enabled: bool = False

    # Learning from approved answers. OFF by default: it stores the customer's
    # message in the knowledge base, so its details could show up in a reply to
    # another customer of the same business.
    auto_learn_enabled: bool = False

    # Master switch for outgoing e-mail, approved or automatic. OFF by default:
    # while off, approved replies are stored as "held" and nothing is sent.
    outbound_sending_enabled: bool = False

    # Background processing (Celery, Redis broker)
    celery_queue: str = "nexus"
    lease_seconds: int = 120          # a worker that stops renewing loses the item
    max_attempts: int = 5             # per item, including crashed attempts
    retry_base_seconds: int = 10      # 10, 20, 40, 80 ...
    requeue_after_seconds: int = 300  # a queued job this old is treated as lost
    send_max_attempts: int = 5

    # One-process demo mode: the API also runs the jobs and the schedule (src/inline.py).
    run_jobs_in_api: bool = False

    # Web search by the research step. OFF by default: it sends words from customers'
    # messages to an outside search engine.
    web_search_enabled: bool = False

    # Public demo. OFF by default. While on, anyone can open a throwaway workspace without
    # registering (src/services/demo.py), and new messages are limited for every workspace,
    # because strangers then use the model quota.
    demo_mode: bool = False
    demo_messages_per_workspace: int = 10   # in 24 hours
    demo_messages_total: int = 150          # in 24 hours, all workspaces together

    # Seconds between sweeps for stuck work. Every sweep costs Redis commands and
    # wakes a database that sleeps when idle, see docs/deployment.md.
    sweep_seconds: int = 30

    # Monitoring
    log_level: str = "INFO"
    log_format: str = "json"          # json | text
    sentry_dsn: str = ""              # empty = no error reporting
    health_token: str = ""            # shows the parts of /health/ready to its holder
    render_git_commit: str = ""       # set by Render

    @property
    def origins_list(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    @property
    def is_local(self) -> bool:
        return self.environment.lower() in ("development", "test")

    def check_startup(self) -> None:
        """Raise RuntimeError when the configuration is not safe to run."""
        problems = []
        if "*" in self.allowed_origins:
            problems.append("ALLOWED_ORIGINS must list exact origins, not '*'")
        if not self.is_local:
            for name, value in (("SECRET_KEY", self.secret_key),
                                ("WEBHOOK_SECRET", self.webhook_secret)):
                if _is_weak(value):
                    problems.append(f"{name} is missing or weak (use 32+ random characters)")
            if "nexus_password" in self.database_url:
                problems.append("DATABASE_URL still uses the example password")
        if problems:
            raise RuntimeError("Refusing to start: " + "; ".join(problems))

    @property
    def use_grok(self) -> bool:
        return bool(self.grok_api_key) and not self.force_local_llm


def async_database_url(url: str) -> str:
    """The same database for asyncpg. Accepts the address as Neon and others give it:
    postgresql://...?sslmode=require&channel_binding=require"""
    parts = urlsplit(url)
    query = [("ssl" if key == "sslmode" else key, value)
             for key, value in parse_qsl(parts.query) if key != "channel_binding"]
    return urlunsplit(parts._replace(scheme="postgresql+asyncpg", query=urlencode(query)))


_PLACEHOLDERS = ("change", "your_", "your-", "dev-secret", "replace", "example")


def _is_weak(value: str) -> bool:
    lowered = value.lower()
    return len(value) < 32 or len(set(value)) < 10 or any(p in lowered for p in _PLACEHOLDERS)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    if not settings.secret_key and settings.is_local:
        # Random per process: login tokens stop working after a restart.
        settings.secret_key = secrets.token_urlsafe(48)
    return settings
