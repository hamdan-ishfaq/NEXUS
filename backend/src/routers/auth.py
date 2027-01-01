"""
Auth Router
POST /auth/register  — create account + business in one shot
POST /auth/login     — returns JWT
GET  /auth/me        — current user info
"""
from __future__ import annotations
import secrets
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from passlib.context import CryptContext
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db import get_db, User, Business, BusinessUser, UserRole
from src.auth import create_access_token, get_current_user
from src.config import get_settings
from src.services.demo import DEMO_DOMAIN, is_demo_email
from src.ratelimit import limit_login, limit_register, reset_login

router = APIRouter(prefix="/auth", tags=["auth"])
pwd_ctx = CryptContext(schemes=["bcrypt"], deprecated="auto")


# ---------------------------------------------------------------------------
# Request / Response schemas
# ---------------------------------------------------------------------------

class RegisterRequest(BaseModel):
    email:         str
    password:      str
    business_name: str          # Creates a business automatically on register
    business_slug: str

class LoginRequest(BaseModel):
    email:    str
    password: str

class TokenResponse(BaseModel):
    access_token: str
    token_type:   str = "bearer"
    user_id:      str
    email:        str
    business_id:  str
    business_name: str

class MeResponse(BaseModel):
    id:           str
    email:        str
    role:         str
    businesses:   list[dict]
    created_at:   datetime


# ---------------------------------------------------------------------------
# Register — creates user + business + membership in one transaction
# ---------------------------------------------------------------------------

@router.post("/register", response_model=TokenResponse, status_code=201,
             dependencies=[Depends(limit_register)])
async def register(body: RegisterRequest, db: AsyncSession = Depends(get_db)):
    if is_demo_email(body.email):
        raise HTTPException(status_code=422, detail="Use a real email address")

    # Check email not taken
    existing = await db.execute(select(User).where(User.email == body.email))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Email already registered")

    # Check slug not taken
    slug_check = await db.execute(
        select(Business).where(Business.slug == body.business_slug)
    )
    if slug_check.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Business slug already taken")

    # Create user
    user = User(
        id            = uuid.uuid4(),
        email         = body.email,
        password_hash = pwd_ctx.hash(body.password),
        role          = UserRole.OWNER,
    )
    db.add(user)

    # Create business
    business = Business(
        id   = uuid.uuid4(),
        name = body.business_name,
        slug = body.business_slug,
    )
    db.add(business)

    # Link user to business
    membership = BusinessUser(
        id          = uuid.uuid4(),
        user_id     = user.id,
        business_id = business.id,
        role        = UserRole.OWNER,
    )
    db.add(membership)

    await db.commit()

    token = create_access_token(str(user.id), user.email)
    return TokenResponse(
        access_token  = token,
        user_id       = str(user.id),
        email         = user.email,
        business_id   = str(business.id),
        business_name = business.name,
    )


# ---------------------------------------------------------------------------
# Demo — a throwaway workspace per visitor, only while DEMO_MODE is on
# ---------------------------------------------------------------------------

@router.get("/demo")
async def demo_available():
    return {"enabled": get_settings().demo_mode}


@router.post("/demo", response_model=TokenResponse, status_code=201,
             dependencies=[Depends(limit_register)])
async def open_demo(db: AsyncSession = Depends(get_db)):
    """Deleted after a day by the sweep. Nobody knows the password, so the token is the only way in."""
    if not get_settings().demo_mode:
        raise HTTPException(status_code=404, detail="The demo is switched off")
    name = secrets.token_hex(8)
    user = User(id=uuid.uuid4(), email=f"visitor-{name}{DEMO_DOMAIN}", role=UserRole.OWNER,
                password_hash=pwd_ctx.hash(secrets.token_urlsafe(32)))
    business = Business(id=uuid.uuid4(), name="Demo shop", slug=f"demo-{name}")
    db.add_all([user, business])
    await db.flush()
    db.add(BusinessUser(id=uuid.uuid4(), user_id=user.id, business_id=business.id, role=UserRole.OWNER))
    await db.commit()
    return TokenResponse(
        access_token  = create_access_token(str(user.id), user.email),
        user_id       = str(user.id),
        email         = user.email,
        business_id   = str(business.id),
        business_name = business.name,
    )


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------

@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest, request: Request, db: AsyncSession = Depends(get_db)):
    await limit_login(request, body.email)
    result = await db.execute(select(User).where(User.email == body.email))
    user = result.scalar_one_or_none()

    if not user or not pwd_ctx.verify(body.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    await reset_login(request, body.email)

    # Get first business for this user
    biz_result = await db.execute(
        select(Business)
        .join(BusinessUser, BusinessUser.business_id == Business.id)
        .where(BusinessUser.user_id == user.id)
        .limit(1)
    )
    business = biz_result.scalar_one_or_none()

    token = create_access_token(str(user.id), user.email)
    return TokenResponse(
        access_token  = token,
        user_id       = str(user.id),
        email         = user.email,
        business_id   = str(business.id) if business else "",
        business_name = business.name if business else "",
    )


# ---------------------------------------------------------------------------
# Me — current user + their businesses
# ---------------------------------------------------------------------------

@router.get("/me", response_model=MeResponse)
async def me(
    current_user: User    = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    biz_result = await db.execute(
        select(Business)
        .join(BusinessUser, BusinessUser.business_id == Business.id)
        .where(BusinessUser.user_id == current_user.id)
    )
    businesses = biz_result.scalars().all()

    return MeResponse(
        id         = str(current_user.id),
        email      = current_user.email,
        role       = str(current_user.role),
        businesses = [
            {"id": str(b.id), "name": b.name, "slug": b.slug}
            for b in businesses
        ],
        created_at = current_user.created_at,
    )
