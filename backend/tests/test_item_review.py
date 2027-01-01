"""
Tests for reviewing a draft in the queue (PATCH /api/items/{id}).

These run against a real PostgreSQL database given in NEXUS_TEST_DATABASE_URL.
The schema is rebuilt from the Alembic migrations at the start of the session,
so the tests also prove that a fresh database ends up with the right columns.
Without that variable the tests are skipped.
"""
import asyncio
import os
import subprocess
import sys
import uuid
from pathlib import Path

import httpx
import pytest
import sqlalchemy as sa
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import create_async_engine

from src import db as db_mod
from src.auth import create_access_token
from src.routers.items import MAX_DRAFT_CHARS, router

BACKEND_DIR = Path(__file__).resolve().parents[1]
TEST_DB_URL = os.getenv("NEXUS_TEST_DATABASE_URL", "")

pytestmark = pytest.mark.skipif(not TEST_DB_URL, reason="NEXUS_TEST_DATABASE_URL not set")

ORIGINAL_DRAFT = "Thanks for writing. Your order ships on Monday."
ANONYMOUS = {"Authorization": ""}  # overrides the client's default login


@pytest.fixture(scope="session", autouse=True)
def migrated_schema():
    """Drop the test schema and build it from the Alembic migrations."""
    if not TEST_DB_URL:
        yield
        return
    async def _reset():
        engine = create_async_engine(TEST_DB_URL)
        async with engine.begin() as conn:
            await conn.execute(sa.text("DROP SCHEMA public CASCADE"))
            await conn.execute(sa.text("CREATE SCHEMA public"))
        await engine.dispose()

    asyncio.run(_reset())
    env = {**os.environ, "DATABASE_URL": TEST_DB_URL}
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_DIR, env=env, check=True, capture_output=True,
    )
    yield


@pytest.fixture
async def app_client(monkeypatch, tmp_path):
    monkeypatch.setenv("KB_BASE_PATH", str(tmp_path))

    await db_mod.init_db(TEST_DB_URL)
    app = FastAPI()
    app.include_router(router)
    transport = httpx.ASGITransport(app=app)
    client = httpx.AsyncClient(transport=transport, base_url="http://test")
    # Requests are made by a logged-in member of every business _new_item creates,
    # unless a test passes other headers.
    member = await _new_reviewer("default")
    client.headers.update(_auth(member))
    created = {"business_ids": [], "member": member}
    try:
        yield client, created
    finally:
        async with db_mod.AsyncSessionLocal() as session:
            for bid in created["business_ids"]:
                biz = await session.get(db_mod.Business, bid)
                if biz:
                    await session.delete(biz)
            await session.commit()
        await client.aclose()
        await db_mod.close_db()


async def _new_item(created, status=db_mod.ItemStatus.PENDING_HUMAN, draft=ORIGINAL_DRAFT):
    async with db_mod.AsyncSessionLocal() as session:
        biz = db_mod.Business(id=uuid.uuid4(), name="Test", slug=f"t-{uuid.uuid4().hex[:8]}")
        session.add(biz)
        item = db_mod.Item(
            id=uuid.uuid4(), business_id=biz.id, item_type=db_mod.ItemType.EMAIL,
            status=status, original_text="Where is my order?", draft_response=draft,
            category=db_mod.ItemCategory.SUPPORT, quality_score=0.9,
        )
        session.add(item)
        await session.commit()
        created["business_ids"].append(biz.id)
    await _join(created["member"], biz.id)
    return str(item.id)


async def _join(user, business_id):
    async with db_mod.AsyncSessionLocal() as session:
        session.add(db_mod.BusinessUser(id=uuid.uuid4(), business_id=business_id, user_id=user.id))
        await session.commit()


async def _new_reviewer(name="r"):
    async with db_mod.AsyncSessionLocal() as session:
        user = db_mod.User(id=uuid.uuid4(), email=f"{name}-{uuid.uuid4().hex[:8]}@example.com",
                           password_hash="x")
        session.add(user)
        await session.commit()
        return user


async def _load(item_id):
    async with db_mod.AsyncSessionLocal() as session:
        return await session.get(db_mod.Item, uuid.UUID(item_id))


def _auth(user):
    return {"Authorization": f"Bearer {create_access_token(str(user.id), user.email)}"}


async def test_edit_saves_final_text_and_keeps_the_ai_draft(app_client):
    client, created = app_client
    item_id = await _new_item(created)

    r = await client.patch(f"/api/items/{item_id}", json={"action": "edit", "edited_response": "  Shipped today.  "})

    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "approved"
    assert body["draft_response"] == "Shipped today."
    row = await _load(item_id)
    assert row.original_draft_response == ORIGINAL_DRAFT
    assert row.review_action == db_mod.ReviewAction.EDIT
    assert row.resolved_at is not None


async def test_approve_keeps_draft_and_copies_it_to_original(app_client):
    client, created = app_client
    item_id = await _new_item(created)

    r = await client.patch(f"/api/items/{item_id}", json={"action": "approve"})

    assert r.status_code == 200
    assert r.json()["draft_response"] == ORIGINAL_DRAFT
    row = await _load(item_id)
    assert row.original_draft_response == ORIGINAL_DRAFT
    assert row.review_action == db_mod.ReviewAction.APPROVE


async def test_reject_changes_only_the_status(app_client):
    client, created = app_client
    item_id = await _new_item(created)

    r = await client.patch(f"/api/items/{item_id}", json={"action": "reject"})

    assert r.status_code == 200
    assert r.json()["status"] == "rejected"
    assert r.json()["draft_response"] == ORIGINAL_DRAFT
    assert (await _load(item_id)).review_action == db_mod.ReviewAction.REJECT


@pytest.mark.parametrize("text", ["", "   \n\t  "])
async def test_empty_edit_text_is_refused_and_nothing_changes(app_client, text):
    client, created = app_client
    item_id = await _new_item(created)

    r = await client.patch(f"/api/items/{item_id}", json={"action": "edit", "edited_response": text})

    assert r.status_code == 400
    row = await _load(item_id)
    assert row.status == db_mod.ItemStatus.PENDING_HUMAN
    assert row.draft_response == ORIGINAL_DRAFT


async def test_edit_without_text_is_refused(app_client):
    client, created = app_client
    item_id = await _new_item(created)

    r = await client.patch(f"/api/items/{item_id}", json={"action": "edit"})

    assert r.status_code == 400


async def test_over_long_edit_is_refused_and_nothing_changes(app_client):
    client, created = app_client
    item_id = await _new_item(created)

    r = await client.patch(
        f"/api/items/{item_id}",
        json={"action": "edit", "edited_response": "x" * (MAX_DRAFT_CHARS + 1)},
    )

    assert r.status_code == 422
    assert (await _load(item_id)).status == db_mod.ItemStatus.PENDING_HUMAN


async def test_text_at_the_limit_is_accepted(app_client):
    client, created = app_client
    item_id = await _new_item(created)

    r = await client.patch(
        f"/api/items/{item_id}",
        json={"action": "edit", "edited_response": "x" * MAX_DRAFT_CHARS},
    )

    assert r.status_code == 200


async def test_unknown_action_is_refused(app_client):
    client, created = app_client
    item_id = await _new_item(created)

    r = await client.patch(f"/api/items/{item_id}", json={"action": "delete"})

    assert r.status_code == 400


async def test_unknown_item_is_404(app_client):
    client, _ = app_client

    r = await client.patch(f"/api/items/{uuid.uuid4()}", json={"action": "approve"})

    assert r.status_code == 404


async def test_second_review_gets_409_naming_the_first_reviewer(app_client):
    client, created = app_client
    item_id = await _new_item(created)
    biz = created["business_ids"][-1]
    alice = await _new_reviewer("alice")
    bob = await _new_reviewer("bob")
    await _join(alice, biz)
    await _join(bob, biz)

    first = await client.patch(f"/api/items/{item_id}", json={"action": "approve"}, headers=_auth(alice))
    second = await client.patch(
        f"/api/items/{item_id}", json={"action": "edit", "edited_response": "Other text"}, headers=_auth(bob),
    )

    assert first.status_code == 200
    assert second.status_code == 409
    assert f"Already approved by {alice.email} at " in second.json()["detail"]
    row = await _load(item_id)
    assert row.draft_response == ORIGINAL_DRAFT
    assert row.reviewed_by == alice.id


async def _assert_untouched(item_id):
    row = await _load(item_id)
    assert row.status == db_mod.ItemStatus.PENDING_HUMAN
    assert row.draft_response == ORIGINAL_DRAFT
    assert row.reviewed_by is None


async def test_review_without_login_is_401_and_changes_nothing(app_client):
    client, created = app_client
    item_id = await _new_item(created)

    r = await client.patch(f"/api/items/{item_id}", json={"action": "approve"}, headers=ANONYMOUS)

    assert r.status_code == 401
    await _assert_untouched(item_id)


async def test_user_of_another_business_gets_404_and_changes_nothing(app_client):
    client, created = app_client
    item_id = await _new_item(created)
    await _new_item(created)  # creates the second business
    outsider = await _new_reviewer("outsider")
    await _join(outsider, created["business_ids"][1])

    r = await client.patch(
        f"/api/items/{item_id}", json={"action": "edit", "edited_response": "Mine now"},
        headers=_auth(outsider),
    )

    assert r.status_code == 404
    await _assert_untouched(item_id)


async def test_decided_item_tells_strangers_nothing(app_client):
    client, created = app_client
    item_id = await _new_item(created)
    alice = await _new_reviewer("alice")
    await _join(alice, created["business_ids"][-1])
    await client.patch(f"/api/items/{item_id}", json={"action": "approve"}, headers=_auth(alice))
    outsider = await _new_reviewer("outsider")

    anonymous = await client.patch(
        f"/api/items/{item_id}", json={"action": "reject"}, headers=ANONYMOUS
    )
    other = await client.patch(
        f"/api/items/{item_id}", json={"action": "reject"}, headers=_auth(outsider)
    )

    assert (anonymous.status_code, other.status_code) == (401, 404)
    assert alice.email not in anonymous.text + other.text


async def test_invalid_item_id_is_not_a_server_error(app_client):
    client, _ = app_client

    r = await client.patch("/api/items/not-a-uuid", json={"action": "approve"})

    assert r.status_code == 422


async def test_conflict_names_reviewer_to_member_of_same_business(app_client):
    client, created = app_client
    item_id = await _new_item(created)
    biz = created["business_ids"][-1]
    alice = await _new_reviewer("alice")
    member = await _new_reviewer("member")
    await _join(alice, biz)
    await _join(member, biz)
    await client.patch(f"/api/items/{item_id}", json={"action": "approve"}, headers=_auth(alice))

    r = await client.patch(f"/api/items/{item_id}", json={"action": "reject"}, headers=_auth(member))

    assert r.status_code == 409
    assert f"Already approved by {alice.email} at " in r.json()["detail"]


async def test_409_for_item_that_was_never_reviewable(app_client):
    client, created = app_client
    item_id = await _new_item(created, status=db_mod.ItemStatus.AUTO_HANDLED)

    r = await client.patch(f"/api/items/{item_id}", json={"action": "approve"})

    assert r.status_code == 409
    assert "cannot be reviewed" in r.json()["detail"]


async def test_two_reviewers_at_once_only_one_wins(app_client):
    """Real concurrency: both requests hit the database together, for many items."""
    client, created = app_client
    alice = await _new_reviewer()
    bob = await _new_reviewer()

    for _ in range(10):
        item_id = await _new_item(created)
        await _join(alice, created["business_ids"][-1])
        await _join(bob, created["business_ids"][-1])
        approve = client.patch(f"/api/items/{item_id}", json={"action": "approve"}, headers=_auth(alice))
        edit = client.patch(
            f"/api/items/{item_id}", json={"action": "edit", "edited_response": "Bob's text"}, headers=_auth(bob),
        )
        a, b = await asyncio.gather(approve, edit)

        codes = sorted([a.status_code, b.status_code])
        assert codes == [200, 409], (a.text, b.text)
        winner, loser = (alice, bob) if a.status_code == 200 else (bob, alice)
        loser_resp = a if a.status_code == 409 else b
        assert winner.email in loser_resp.json()["detail"]

        row = await _load(item_id)
        assert row.reviewed_by == winner.id
        if winner is bob:
            assert row.draft_response == "Bob's text"
        else:
            assert row.draft_response == ORIGINAL_DRAFT
        assert row.original_draft_response == ORIGINAL_DRAFT


@pytest.fixture
def auto_learn(monkeypatch):
    from src.config import get_settings

    monkeypatch.setattr(get_settings(), "auto_learn_enabled", True)


async def test_approved_answers_are_not_learned_by_default(app_client):
    """They hold the customer's message, which must not reach a reply to someone else."""
    from src.agents.context import _hybrid_search

    client, created = app_client
    item_id = await _new_item(created)

    r = await client.patch(f"/api/items/{item_id}", json={"action": "approve"})

    assert (r.status_code, r.json()["notice"]) == (200, None)
    assert _hybrid_search("Where is my order?", str(created["business_ids"][-1])) == []


async def test_approved_draft_is_found_by_its_business_and_no_other(app_client, auto_learn):
    from src.agents.context import _hybrid_search

    client, created = app_client
    item_id = await _new_item(created)
    business_id = str(created["business_ids"][-1])
    await _new_item(created)  # a second business, which must not see the answer
    other_business_id = str(created["business_ids"][-1])

    r = await client.patch(f"/api/items/{item_id}", json={"action": "approve"})

    assert r.status_code == 200, r.text
    found = " ".join(p["text"] for p in _hybrid_search("Where is my order?", business_id))
    assert "ships on Monday" in found
    assert _hybrid_search("Where is my order?", other_business_id) == []


async def test_edited_draft_is_learned_in_its_edited_form(app_client, auto_learn):
    from src.agents.context import _hybrid_search

    client, created = app_client
    item_id = await _new_item(created)
    business_id = str(created["business_ids"][-1])

    r = await client.patch(
        f"/api/items/{item_id}",
        json={"action": "edit", "edited_response": "Parcel leaves tomorrow morning"},
    )

    assert r.status_code == 200, r.text
    found = " ".join(p["text"] for p in _hybrid_search("Where is my order?", business_id))
    assert "Parcel leaves tomorrow morning" in found
    assert "ships on Monday" not in found


async def test_approval_stands_when_the_answer_cannot_be_indexed(app_client, auto_learn, monkeypatch):
    from src.services import kb_service

    client, created = app_client
    item_id = await _new_item(created)

    def broken(*args, **kwargs):
        raise RuntimeError("index broke")

    monkeypatch.setattr(kb_service, "_build_faiss", broken)
    r = await client.patch(f"/api/items/{item_id}", json={"action": "approve"})

    assert r.status_code == 200, r.text
    assert "could not be added to the knowledge base" in r.json()["notice"]
    item = await _load(item_id)
    assert item.status == db_mod.ItemStatus.APPROVED
