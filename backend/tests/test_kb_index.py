"""
Knowledge base indexing: what the API saves must be found by the next search
of the same business, and never by another business.

The embedding model is replaced by FakeEmbeddings (conftest.py), so nothing is
downloaded. Search goes through the same _hybrid_search the draft agent uses.
"""
import pytest

from src.agents.context import _hybrid_search

PAGE_HTML = (
    "<html><head><title>Refunds</title></head><body>"
    "<p>Refunds are paid back within thirty days of the return.</p>"
    "</body></html>"
)


async def _fake_fetch(url):
    return url, PAGE_HTML


def _texts(passages):
    return " ".join(p["text"] for p in passages)


def test_crawled_page_is_found_by_its_own_business_only(client, tenants, monkeypatch):
    a, b = tenants
    monkeypatch.setattr("src.routers.businesses.fetch_public_page", _fake_fetch)

    saved = client.post(
        f"/api/businesses/{a.business_id}/kb/crawl", headers=a.headers,
        json={"url": "http://site.test/refunds"},
    )
    assert saved.status_code == 201, saved.text

    assert "thirty days" in _texts(_hybrid_search("refunds paid back thirty days", a.business_id))
    assert _hybrid_search("refunds paid back thirty days", b.business_id) == []


def test_uploaded_document_is_found_by_its_own_business_only(client, tenants):
    a, b = tenants
    saved = client.post(
        f"/api/businesses/{a.business_id}/kb", headers=a.headers,
        json={"title": "Shipping", "content": "Parcels leave the warehouse every Tuesday morning."},
    )
    assert saved.status_code == 201, saved.text

    assert "Tuesday" in _texts(_hybrid_search("parcels leave warehouse tuesday", a.business_id))
    assert _hybrid_search("parcels leave warehouse tuesday", b.business_id) == []


def test_crawling_the_same_url_again_replaces_it(client, tenants, monkeypatch):
    a, _ = tenants
    monkeypatch.setattr("src.routers.businesses.fetch_public_page", _fake_fetch)
    url = f"/api/businesses/{a.business_id}/kb/crawl"

    first = client.post(url, headers=a.headers, json={"url": "http://site.test/refunds"})
    second = client.post(url, headers=a.headers, json={"url": "http://site.test/refunds"})

    assert first.status_code == second.status_code == 201, second.text
    assert first.json()["id"] == second.json()["id"]
    passages = _hybrid_search("refunds paid back thirty days", a.business_id)
    assert sum("thirty days" in p["text"] for p in passages) == 1
    listed = client.get(f"/api/businesses/{a.business_id}/kb", headers=a.headers).json()
    assert len(listed) == 1


def test_deleted_document_is_no_longer_found(client, tenants):
    a, _ = tenants
    saved = client.post(
        f"/api/businesses/{a.business_id}/kb", headers=a.headers,
        json={"title": "Old", "content": "Gift cards expire after two years of inactivity."},
    )
    doc_id = saved.json()["id"]
    assert "expire" in _texts(_hybrid_search("gift cards expire inactivity", a.business_id))

    deleted = client.delete(f"/api/businesses/{a.business_id}/kb/{doc_id}", headers=a.headers)

    assert deleted.status_code == 204
    assert "expire" not in _texts(_hybrid_search("gift cards expire inactivity", a.business_id))


def test_imports_at_the_same_moment_keep_each_other(tenants):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from src.services.kb_service import add_document

    a, _ = tenants
    words = ["lantern", "orchid", "copper", "velvet", "harbour", "magnet"]
    for round_number in range(3):
        business_id = a.business_id
        barrier = threading.Barrier(len(words))

        def save(word, filename):
            barrier.wait()  # all imports start at the same moment
            add_document(business_id, filename, f"Doc {word}", f"The {word} policy is number {round_number}.")

        with ThreadPoolExecutor(max_workers=len(words)) as pool:
            futures = [
                pool.submit(save, word, f"{word}-{round_number}.txt") for word in words
            ]
            for future in futures:
                future.result()  # re-raises any failure from a thread

        for word in words:
            found = _texts(_hybrid_search(f"{word} policy", business_id))
            assert f"The {word} policy is number {round_number}." in found, word


@pytest.mark.parametrize("broken_step", ["_build_faiss", "_build_bm25"])
def test_failed_rebuild_leaves_the_old_index_usable(tenants, monkeypatch, broken_step):
    from src.services import kb_service
    from src.services.kb_service import add_document

    a, _ = tenants
    add_document(a.business_id, "first.txt", "First", "Gift cards expire after two years.")

    real_step = getattr(kb_service, broken_step)

    def broken(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(kb_service, broken_step, broken)
    with pytest.raises(RuntimeError):
        add_document(a.business_id, "second.txt", "Second", "Lost parcels are refunded in full.")
    monkeypatch.setattr(kb_service, broken_step, real_step)

    assert "expire after two years" in _texts(_hybrid_search("gift cards expire", a.business_id))
    assert "Lost parcels" not in _texts(_hybrid_search("lost parcels refunded", a.business_id))
    raw = kb_service.kb_base_path() / a.business_id / "raw"
    assert not (raw / "second.txt").exists()
    leftovers = [p.name for p in (kb_service.kb_base_path() / a.business_id).iterdir()
                 if p.name.startswith(".staging-")]
    assert leftovers == []


def test_failed_replace_keeps_the_previous_version(tenants, monkeypatch):
    from src.services import kb_service
    from src.services.kb_service import add_document

    a, _ = tenants
    add_document(a.business_id, "page.txt", "Page", "Shipping is free over fifty pounds.")

    real_bm25 = kb_service._build_bm25

    def broken(*args, **kwargs):
        raise RuntimeError("out of memory")

    monkeypatch.setattr(kb_service, "_build_bm25", broken)
    with pytest.raises(RuntimeError):
        add_document(a.business_id, "page.txt", "Page", "Shipping now costs five pounds.")
    monkeypatch.setattr(kb_service, "_build_bm25", real_bm25)

    found = _texts(_hybrid_search("shipping free fifty pounds", a.business_id))
    assert "free over fifty pounds" in found
    assert "costs five pounds" not in found


def test_indexing_failure_is_reported_and_nothing_is_saved(client, tenants, monkeypatch):
    from src.services import kb_service

    a, _ = tenants

    def broken(*args, **kwargs):
        raise RuntimeError("index broke")

    monkeypatch.setattr(kb_service, "_build_faiss", broken)
    url = f"/api/businesses/{a.business_id}/kb"
    upload = client.post(url, headers=a.headers, json={"title": "X", "content": "Refunds are paid back within thirty days of the return."})
    monkeypatch.setattr("src.routers.businesses.fetch_public_page", _fake_fetch)
    crawl = client.post(f"{url}/crawl", headers=a.headers, json={"url": "http://site.test/p"})

    assert upload.status_code == crawl.status_code == 503
    assert upload.json()["detail"] == kb_service.KB_INDEX_FAILED
    assert crawl.json()["detail"] == kb_service.KB_INDEX_FAILED
    assert client.get(url, headers=a.headers).json() == []
