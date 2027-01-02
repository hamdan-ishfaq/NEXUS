"""
For browser tests and screenshots: the real API and worker, with the language model
and the embedding model replaced by small deterministic stand-ins.

    uvicorn demo_api:app            (run from backend/tests, PYTHONPATH=backend)
    celery -A demo_worker worker

The draft quotes the best passage found. A draft with no matching passage scores low,
so that message goes to a person for that reason.
"""
import json
import os
import re
import time
import zlib

from langchain_core.embeddings import Embeddings

from src.agents import claims, draft, quality, research, triage
from src.services import embeddings

STEP_SECONDS = float(os.getenv("STUB_STEP_SECONDS", "0.4"))
TOPICS = (
    ("complaint", r"angry|not good enough|unacceptable|still no|second time"),
    ("billing", r"charged|refund|invoice|payment|subscription"),
    ("sales", r"pricing|engrave|enterprise|partnership|buy"),
)
IGNORE = set("this that with have from they your will send back last week name before "
             "within days order about please sort can you the and for".split())


class HashedEmbeddings(Embeddings):
    """Hashed word counts, so no model has to be downloaded."""

    def __init__(self, *args, **kwargs):
        pass

    def embed_query(self, text):
        vector = [0.0] * 64
        for word in re.findall(r"\w+", text.lower()):
            vector[zlib.crc32(word.encode()) % 64] += 1.0
        return vector

    def embed_documents(self, texts):
        return [self.embed_query(text) for text in texts]


def _words(text):
    return {w[:6] for w in re.findall(r"[a-z]{4,}", text.lower()) if w not in IGNORE}


def _sentences(passage):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", passage) if len(s.split()) > 4]


def _best_passage(message, prompt):
    """(number, sentences) of the passage sharing the most words with the message."""
    passages = re.findall(r"\[KB-(\d)\][^\n]*\n(.*?)(?=\n\n\[KB-|\n\nDraft a response|\Z)", prompt, re.S)
    wanted = _words(message)
    scored = []
    for number, text in passages:
        sentences = sorted(_sentences(text), key=lambda s: -len(wanted & _words(s)))
        if sentences and wanted & _words(sentences[0]):
            scored.append((len(wanted & _words(sentences[0])), -int(number), sentences[:2]))
    if not scored:
        return None, []
    _, number, sentences = max(scored)
    return -number, sentences


def _message(prompt):
    found = re.search(r"Customer message:\n(.*?)\n\nResearch summary", prompt, re.S)
    return found.group(1) if found else prompt


def run_agent_loop(system_prompt, user_message, tools, answer, max_iterations=4, agent_name="agent", fast=False):
    time.sleep(STEP_SECONDS)
    if agent_name == "TRIAGE":
        text = user_message.split("Classify this inbound item:")[-1].lower()
        category = next((name for name, pattern in TOPICS if re.search(pattern, text)), "support")
        urgency = 4 if category == "complaint" else 3
        return json.dumps({"category": category, "urgency": urgency, "confidence": 0.9}), []
    if agent_name == "CLAIMS":
        return json.dumps({"words": "", "unproven": False}), []
    if agent_name == "RESEARCH":
        by_name, calls = {tool.name: tool for tool in tools}, []
        order = re.search(r"#(\d{4})", user_message)
        if order and "lookup_order" in by_name:
            args = {"order_number": order.group(1)}
            calls.append({"tool": "lookup_order", "args": args, "result": by_name["lookup_order"].invoke(args)})
            if "charged twice" in user_message:
                by_name["refund_order"].invoke({**args, "amount": 49.99, "reason": "Charged twice"})
        return json.dumps({"summary": "A customer question.", "key_facts": []}), calls
    if agent_name == "QUALITY":
        draft_text = user_message.split("DRAFT RESPONSE:")[-1].split("KNOWLEDGE BASE")[0]
        if "(KB-" in draft_text:
            return json.dumps({"score": 0.9, "verdict": "ready"}), []
        return json.dumps({"score": 0.3, "verdict": "needs_person",
                           "critique": "No document supports what the draft promises."}), []
    message = _message(user_message)
    number, sentences = _best_passage(message, user_message)
    if number:
        reply = ("Thank you for your message. "
                 + " ".join(f"{s.rstrip('.')} (KB-{number})." for s in sentences))
    else:
        reply = "Thank you for your message. Yes, I believe we can arrange that for you."
    return json.dumps({"response": reply, "confidence": 0.9, "answers_everything": bool(number)}), []


def install():
    embeddings.get_embeddings = HashedEmbeddings
    os.environ.pop("COHERE_API_KEY", None)
    for module in (triage, claims, research, draft, quality):
        module.run_agent_loop = run_agent_loop
