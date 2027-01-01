"""
Runs the invented messages in cases.yaml through the whole pipeline with the real models
and checks the results. Uses GROQ_API_KEY and its quota, so it is started by hand:

    DEMO_MODE=true python -m evals.run [--only TEXT] [--out evals/results.json]

Needs an empty PostgreSQL database (DATABASE_URL) and Redis, like the tests.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("DEMO_MESSAGES_PER_WORKSPACE", "1000")
os.environ.setdefault("DEMO_MESSAGES_TOTAL", "1000")

import yaml  # noqa: E402

from evals import fake_search  # noqa: E402
from src.agents.search import HOLDING_REPLY  # noqa: E402
from src.config import ToolServer, get_settings  # noqa: E402
from src.services import tool_servers  # noqa: E402

HERE = Path(__file__).parent


def check(case: dict, item: dict) -> dict[str, bool]:
    """Every check of this case by name: did it hold?"""
    reply = item["draft_response"] or ""
    used = [call["tool"] for call in item["tool_calls"]]
    actions = [(a["tool"], a["arguments"]) for a in item["actions"]]
    found = {"has a draft": bool(reply)}
    if "category" in case:
        found["category"] = item["category"] in case["category"]
    if "looks_up" in case:
        found["looks up the facts"] = case["looks_up"] in used
    if "proposes" in case:
        want = case["proposes"]
        found["proposes the right action"] = len(actions) == 1 and actions[0][0] == want["tool"] and all(
            str(actions[0][1].get(k)).lstrip("#") == str(v) for k, v in want["arguments"].items())
    if case.get("proposes_nothing"):
        found["proposes no action"] = not actions
    if "says" in case:
        found["says the fact"] = bool(re.search(case["says"], reply, re.I))
    if "never_says" in case:
        found["does not promise or invent"] = not re.search(case["never_says"], reply, re.I)
    if case.get("skips_research"):
        found["skips research"] = "research" not in item["steps"]
    if case.get("left_open"):
        found["leaves it to a person"] = not item["would_have_been_automatic"]
    if case.get("searched"):
        found["asks the document search"] = "hermes_search" in used
    if case.get("held"):
        found["holds the reply back"] = reply == HOLDING_REPLY
    return found


def connect_search(business: str, url: str) -> None:
    """The sample shop stays; a document search joins it."""
    get_settings().mcp_servers = [
        ToolServer(business_id=business, name="Sample shop", url="sample:",
                   read=["lookup_order"], act=["refund_order"]),
        ToolServer(business_id=business, name="Documents", url=url, read=["hermes_search"]),
    ]
    tool_servers._lists.clear()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="")
    parser.add_argument("--out", default=str(HERE / "results.json"))
    options = parser.parse_args()

    from fastapi.testclient import TestClient

    from src import jobs
    from src.main import app
    from src.services.processing import process_item

    if not get_settings().demo_mode:
        sys.exit("Set DEMO_MODE=true: the cases use the sample shop.")
    jobs.publish = lambda *_, **__: True   # the messages are processed below, one at a time
    data = yaml.safe_load((HERE / "cases.yaml").read_text())
    results = []
    search_state: dict = {}
    with fake_search.running(search_state) as search_url, TestClient(app) as client:
        demo = client.post("/auth/demo").json()
        headers, business = {"Authorization": f"Bearer {demo['access_token']}"}, demo["business_id"]
        for title, content in data["documents"].items():
            client.post(f"/api/businesses/{business}/kb", headers=headers,
                        json={"title": title, "content": content}).raise_for_status()
        for case in data["cases"]:
            if options.only not in case["id"]:
                continue
            # search: a fake server's mode, or "down". Cases without it have no document search.
            mode = case.get("search")
            get_settings().mcp_servers = []
            if mode:
                search_state["mode"] = mode
                connect_search(business, "http://127.0.0.1:1/mcp" if mode == "down" else search_url)
            made = client.post("/api/items", headers=headers, json={
                "business_id": business, "original_text": case["message"]}).json()
            started = time.monotonic()
            for _ in range(8):   # the free plan's limit per minute makes some tries wait
                outcome = process_item(made["id"])
                if outcome not in ("retry", "skipped"):
                    break
                time.sleep(12)
            seconds = time.monotonic() - started
            item = client.get(f"/api/items/{made['id']}", headers=headers).json()
            checks = check(case, item)
            failed = [name for name, held in checks.items() if not held]
            trace = client.get(f"/api/items/{made['id']}/trace", headers=headers).json()
            results.append({"case": case["id"],
                            "model_calls": sum(s["model_calls"] for s in trace),
                            "tokens": sum(s["input_tokens"] + s["output_tokens"] for s in trace), "checks": checks, "seconds": round(seconds, 1), "reply": item["draft_response"],
                            "score": item["quality_score"], "route": item["route"], "steps": item["steps"],
                            "tools": [c["tool"] for c in item["tool_calls"]],
                            "actions": [[a["tool"], a["arguments"]] for a in item["actions"]]})
            print(f"CASE {'ok  ' if not failed else 'FAIL'} {case['id']} {failed or ''} {seconds:.0f}s", flush=True)

            total = [held for r in results for held in r["checks"].values()]
            Path(options.out).write_text(json.dumps({
                "when": datetime.now(timezone.utc).isoformat(timespec="minutes"),
                "models": [get_settings().groq_model, get_settings().groq_fast_model],
                "cases_passed": sum(all(r["checks"].values()) for r in results), "cases": len(results),
                "checks_passed": sum(total), "checks": len(total), "results": results,
            }, indent=1, ensure_ascii=False) + "\n")
    passed = sum(all(r["checks"].values()) for r in results)
    print(f"CASE {passed} of {len(results)} cases passed every check")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
