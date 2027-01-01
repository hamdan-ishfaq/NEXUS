import uuid
import enum
from datetime import datetime
from typing import AsyncGenerator

from sqlalchemy import (
    Column, String, Text, Enum, TIMESTAMP, ForeignKey,
    BigInteger, Boolean, Integer, Float, JSON, Index, func
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.ext.asyncio import (
    AsyncSession, async_sessionmaker, create_async_engine
)
from sqlalchemy.orm import DeclarativeBase, relationship

from src.config import async_database_url


class Base(DeclarativeBase):
    pass


# ── Enums ─────────────────────────────────────────────────────────────────

class UserRole(str, enum.Enum):
    USER  = "user"
    ADMIN = "admin"
    OWNER = "owner"


class ItemType(str, enum.Enum):
    EMAIL     = "email"
    DOCUMENT  = "document"
    TICKET    = "ticket"
    FORM      = "form"


class ItemCategory(str, enum.Enum):
    SUPPORT     = "support"
    BILLING     = "billing"
    SALES       = "sales"
    COMPLAINT   = "complaint"
    PARTNERSHIP = "partnership"
    DOCUMENT    = "document"
    UNKNOWN     = "unknown"


class ItemStatus(str, enum.Enum):
    PENDING        = "pending"
    TRIAGING       = "triaging"
    CONTEXT        = "context"
    RESEARCHING    = "researching"
    DRAFTING       = "drafting"
    QUALITY_CHECK  = "quality_check"
    AUTO_HANDLED   = "auto_handled"
    PENDING_HUMAN  = "pending_human"
    APPROVED       = "approved"
    REJECTED       = "rejected"
    CLOSED         = "closed"
    FAILED         = "failed"        # processing gave up; a person can retry


class ReviewAction(str, enum.Enum):
    APPROVE = "approve"
    EDIT    = "edit"
    REJECT  = "reject"


# ── Models ────────────────────────────────────────────────────────────────

class Business(Base):
    """A tenant — each business has its own KB, queue, and routing rules."""
    __tablename__ = "businesses"

    id                   = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name                 = Column(String(255), nullable=False)
    slug                 = Column(String(100), unique=True, nullable=False, index=True)
    confidence_threshold = Column(Float, default=0.75, nullable=False)
    kb_path              = Column(String(500), nullable=True)   # path to FAISS index
    created_at           = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)

    items   = relationship("Item",   back_populates="business", cascade="all, delete-orphan")
    kb_docs = relationship("KBDoc",  back_populates="business", cascade="all, delete-orphan")
    users   = relationship("BusinessUser", back_populates="business", cascade="all, delete-orphan")


class User(Base):
    __tablename__ = "users"

    id            = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email         = Column(String(255), unique=True, nullable=False, index=True)
    password_hash = Column(Text, nullable=False)
    role          = Column(Enum(UserRole), default=UserRole.USER, nullable=False)
    created_at    = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)

    business_memberships = relationship("BusinessUser", back_populates="user")


class BusinessUser(Base):
    """Many-to-many: users can belong to multiple businesses."""
    __tablename__ = "business_users"

    id          = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id = Column(UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False)
    user_id     = Column(UUID(as_uuid=True), ForeignKey("users.id",      ondelete="CASCADE"), nullable=False)
    role        = Column(Enum(UserRole), default=UserRole.USER, nullable=False)

    business = relationship("Business", back_populates="users")
    user     = relationship("User",     back_populates="business_memberships")


class Item(Base):
    """An inbound item — email, document, ticket, or form submission."""
    __tablename__ = "items"

    id              = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id     = Column(UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True)
    item_type       = Column(Enum(ItemType),     default=ItemType.EMAIL,    nullable=False)
    status          = Column(Enum(ItemStatus),   default=ItemStatus.PENDING, nullable=False, index=True)
    original_text   = Column(Text, nullable=False)
    original_file   = Column(String(500), nullable=True)   # path if document upload
    sender_email    = Column(String(320), nullable=True)   # bare address, lower case

    # Triage output
    category        = Column(Enum(ItemCategory), nullable=True)
    urgency         = Column(Integer, nullable=True)          # 1–5
    triage_confidence = Column(Float, nullable=True)

    # Context output
    kb_passages     = Column(JSON, nullable=True)             # list of {text, score, source}

    # Research output
    research_summary = Column(Text, nullable=True)
    extracted_fields = Column(JSON, nullable=True)            # for document mode

    # Draft output
    draft_response  = Column(Text, nullable=True)              # final text (edited if a reviewer changed it)
    original_draft_response = Column(Text, nullable=True)     # the AI draft, kept for comparison
    draft_sources   = Column(JSON, nullable=True)

    # Quality check output
    quality_score   = Column(Float, nullable=True)
    quality_critique = Column(Text, nullable=True)
    retry_count     = Column(Integer, default=0, nullable=False)
    tool_calls      = Column(JSON, nullable=True)             # [{tool, args, result}] the agents made

    # Final
    route_reason    = Column(Text, nullable=True)
    final_response  = Column(Text, nullable=True)
    reviewed_by     = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    review_action   = Column(Enum(ReviewAction), nullable=True)

    created_at      = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False, index=True)
    resolved_at     = Column(TIMESTAMP(timezone=True), nullable=True)

    # Intake
    external_id     = Column(String(512), nullable=True)   # provider message ID or webhook token
    source          = Column(String(30),  nullable=True)   # api / stream / generic / gmail ...
    subject         = Column(String(500), nullable=True)
    reply_to_message_id = Column(String(500), nullable=True)
    auto_reply_allowed  = Column(Boolean, default=True, server_default="true", nullable=False)

    # Background processing
    attempts        = Column(Integer, default=0, server_default="0", nullable=False)
    lease_token     = Column(UUID(as_uuid=True), nullable=True)
    lease_expires_at = Column(TIMESTAMP(timezone=True), nullable=True)
    next_attempt_at = Column(TIMESTAMP(timezone=True), nullable=True)
    queued_at       = Column(TIMESTAMP(timezone=True), nullable=True)
    processing_error = Column(Text, nullable=True)         # safe to show to staff
    resume_pending  = Column(Boolean, default=False, server_default="false", nullable=False)

    business = relationship("Business",   back_populates="items")
    traces   = relationship("AgentTrace", back_populates="item",     cascade="all, delete-orphan")


# Customer history lookup: one sender within one business, newest first.
Index("ix_items_business_sender",
      Item.business_id, func.lower(Item.sender_email), Item.created_at)


# One provider message makes one item, per business.
Index("uq_items_business_external", Item.business_id, Item.external_id, unique=True,
      postgresql_where=Item.external_id.isnot(None))


class ItemEvent(Base):
    """Progress of one item, written by the worker and read by the live stream."""
    __tablename__ = "item_events"

    id         = Column(BigInteger, primary_key=True, autoincrement=True)
    item_id    = Column(UUID(as_uuid=True), ForeignKey("items.id", ondelete="CASCADE"), nullable=False)
    event      = Column(String(30), nullable=False)
    data       = Column(JSON, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)


Index("ix_item_events_item", ItemEvent.item_id, ItemEvent.id)


class Outbox(Base):
    """One outgoing reply per item.

    status: held (sending was off) | pending | sending | sent | failed |
            unclear (it may have gone out, a person decides) | no_address
    """
    __tablename__ = "outbox"

    id          = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    item_id     = Column(UUID(as_uuid=True), ForeignKey("items.id", ondelete="CASCADE"),
                         nullable=False, unique=True)   # the idempotency key
    to_address  = Column(String(320), nullable=True)
    subject     = Column(String(500), nullable=False, default="")
    body        = Column(Text, nullable=False)
    in_reply_to = Column(String(500), nullable=True)
    status      = Column(String(20), nullable=False)
    attempts    = Column(Integer, default=0, server_default="0", nullable=False)
    lease_token = Column(UUID(as_uuid=True), nullable=True)
    lease_expires_at = Column(TIMESTAMP(timezone=True), nullable=True)
    next_attempt_at  = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    last_error  = Column(Text, nullable=True)
    resolved_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    created_at  = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    sent_at     = Column(TIMESTAMP(timezone=True), nullable=True)


Index("ix_outbox_status", Outbox.status, Outbox.next_attempt_at)


class ItemAction(Base):
    """
    Something an agent proposed to do through a tool server, such as a refund.
    proposed -> declined, or approved -> running -> done | failed | unclear.
    Only a person moves it on from proposed, failed or unclear.
    """
    __tablename__ = "item_actions"

    id          = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    item_id     = Column(UUID(as_uuid=True), ForeignKey("items.id", ondelete="CASCADE"), nullable=False, index=True)
    server      = Column(String(100), nullable=False)
    tool        = Column(String(100), nullable=False)
    arguments   = Column(JSON, nullable=False)
    status      = Column(String(20), nullable=False, default="proposed")
    result      = Column(Text, nullable=True)
    decided_by  = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    lease_expires_at = Column(TIMESTAMP(timezone=True), nullable=True)
    queued_at   = Column(TIMESTAMP(timezone=True), nullable=True)
    created_at  = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    finished_at = Column(TIMESTAMP(timezone=True), nullable=True)


class ApiKey(Base):
    """Lets an assistant use one business through /mcp. Only a hash is stored."""
    __tablename__ = "api_keys"

    id           = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id  = Column(UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by   = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    name         = Column(String(100), nullable=False)
    key_hash     = Column(String(64), unique=True, nullable=False)
    created_at   = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    last_used_at = Column(TIMESTAMP(timezone=True), nullable=True)


class AgentTrace(Base):
    """Full reasoning chain — one row per agent per item."""
    __tablename__ = "agent_traces"

    id           = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    item_id      = Column(UUID(as_uuid=True), ForeignKey("items.id", ondelete="CASCADE"), nullable=False, index=True)
    business_id  = Column(UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False)
    agent_name   = Column(String(50), nullable=False)         # triage / context / research / draft / quality
    status       = Column(String(20), nullable=False)         # running / done / error
    input_data   = Column(JSON, nullable=True)
    output_data  = Column(JSON, nullable=True)
    confidence   = Column(Float, nullable=True)
    duration_ms  = Column(Integer, nullable=True)
    error        = Column(Text, nullable=True)
    created_at   = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)

    item = relationship("Item", back_populates="traces")


class KBDoc(Base):
    """A document uploaded to a business knowledge base."""
    __tablename__ = "kb_docs"

    id          = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    business_id = Column(UUID(as_uuid=True), ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True)
    filename    = Column(String(255), nullable=False)
    source_type = Column(String(50), nullable=False, default="upload")  # upload / approved
    chunk_count = Column(Integer, default=0, nullable=False)
    content     = Column(Text, nullable=True)  # title, blank line, text; restores a wiped disk
    created_at  = Column(TIMESTAMP(timezone=True), default=datetime.utcnow, nullable=False)

    business = relationship("Business", back_populates="kb_docs")


# ── Engine + Session ───────────────────────────────────────────────────────

engine              = None
async_session_maker = None


async def init_db(database_url: str) -> None:
    global engine, async_session_maker
    # pre_ping: a database that sleeps when idle (Neon) drops pooled connections.
    engine = create_async_engine(async_database_url(database_url), echo=False, future=True,
                                 pool_pre_ping=True)
    async_session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def close_db() -> None:
    global engine
    if engine:
        await engine.dispose()


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    if async_session_maker is None:
        raise RuntimeError("Database not initialised.")
    async with async_session_maker() as session:
        try:
            yield session
        finally:
            await session.close()


def AsyncSessionLocal():
    """Alias so routers can do: async with AsyncSessionLocal() as session."""
    if async_session_maker is None:
        raise RuntimeError("DB not initialised — call init_db() first")
    return async_session_maker()
