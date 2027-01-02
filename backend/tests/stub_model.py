"""
A stand-in for the language model. Everything else (graph, checkpointer,
database, queue) is real.

Each model step is written to STUB_LOG as "<step> <item>" so a test can count
what was paid for. STUB_HANG=<step> blocks that step the first time it runs.
"""
import json
import os
import re
import time
from pathlib import Path

from src.agents import claims, draft, quality, research, triage

calls: list[str] = []          # step names, in order
prompts: list[str] = []         # what the draft model was given
failures: dict[str, list] = {}  # step -> exceptions to raise, one per call

ANSWERS = {
    "TRIAGE": {"category": "support", "urgency": 2, "confidence": 0.9, "reasoning": "x"},
    "RESEARCH": {"summary": "An order question.", "key_facts": []},
    "DRAFT": {"response": "Your order ships on Monday.", "confidence": 0.9, "answers_everything": True},
}


def _step(name: str, prompt: str) -> None:
    name = name.lower()
    calls.append(name)
    log = os.getenv("STUB_LOG")
    if log:
        with open(log, "a") as handle:
            handle.write(f"{name}\n")
    if os.getenv("STUB_HANG") == name:
        time.sleep(600)  # the test kills this process here
    if failures.get(name):
        raise failures[name].pop(0)


def run_agent_loop(system_prompt, user_message, tools, answer, max_iterations=4, agent_name="agent", fast=False):
    if agent_name == "CLAIMS":   # part of the research step, not counted as its own
        return json.dumps({"words": "", "unproven": False}), []
    _step(agent_name, user_message)
    if agent_name == "DRAFT":
        prompts.append(user_message)
    if agent_name == "QUALITY":
        score = re.search(r"score=([\d.]+)", os.getenv("STUB_QUALITY", "") or "score=0.9").group(1)
        return json.dumps({"score": float(score), "critique": ""}), []
    return json.dumps(ANSWERS[agent_name]), []


def reset() -> None:
    calls.clear()
    prompts.clear()
    failures.clear()
    if os.getenv("STUB_LOG"):
        Path(os.environ["STUB_LOG"]).write_text("")


def install(setattr_=setattr) -> None:
    for module in (triage, claims, research, draft, quality):
        setattr_(module, "run_agent_loop", run_agent_loop)
