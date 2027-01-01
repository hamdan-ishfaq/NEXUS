"""
End-to-end check of a running stack: wait until it is ready, add a knowledge
base document, send a message, approve the draft.

  python scripts/smoke_test.py http://localhost:8002

It creates an account, so run it against a test stack, not production. Sending
must be off: the approved reply is expected to be held.
"""
import json
import sys
import time
import urllib.error
import urllib.request
import uuid

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8002").rstrip("/")


def call(method, path, body=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        BASE + path, method=method, headers=headers,
        data=None if body is None else json.dumps(body).encode(),
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.load(response)


def wait(what, probe, seconds=180):
    end = time.monotonic() + seconds
    while True:
        try:
            result = probe()
            if result:
                return result
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            pass
        if time.monotonic() > end:
            sys.exit(f"FAILED: timed out waiting for {what}")
        time.sleep(1)


def main():
    wait("readiness", lambda: call("GET", "/health/ready")["status"] == "ready")
    print("ready")

    unique = uuid.uuid4().hex[:12]
    account = call("POST", "/auth/register", {
        "email": f"smoke-{unique}@example.test", "password": uuid.uuid4().hex,
        "business_name": f"Smoke {unique}", "business_slug": f"smoke-{unique}",
    })
    token, business = account["access_token"], account["business_id"]
    call("POST", f"/api/businesses/{business}/kb", {
        "title": "Shipping", "content": "Orders ship every Monday from the warehouse.",
    }, token)
    print("knowledge base document indexed")

    item = call("POST", "/api/items", {
        "business_id": business, "original_text": "When does my order ship?",
        "sender_email": "customer@example.test",
    }, token)
    path = f"/api/items/{item['id']}"

    def reviewable():
        current = call("GET", path, token=token)
        if current["status"] == "failed":
            sys.exit(f"FAILED: processing failed: {current['processing_error']}")
        return current if current["status"] == "pending_human" else None

    draft = wait("the draft", reviewable)
    if not draft["draft_response"]:
        sys.exit("FAILED: no draft")
    print("draft waiting for review")

    approved = call("PATCH", path, {"action": "approve"}, token)
    if approved["status"] != "approved" or (approved["delivery"] or {}).get("status") != "held":
        sys.exit(f"FAILED: unexpected result {approved['status']} {approved['delivery']}")
    print("approved, reply held because sending is off")


if __name__ == "__main__":
    main()
