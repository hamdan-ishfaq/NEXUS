"""
LLM client — Gemini 2.0 Flash (primary) → local Phi-3 4-bit (fallback)

Fixes applied vs previous version:
  1. Switched from deprecated google.generativeai → google.genai SDK
  2. Updated model: gemini-1.5-flash → gemini-2.0-flash (free tier, available)
  3. Fixed local Phi-3 inference: apply_chat_template + skip_special_tokens
     so the model does instruction following, not text completion
"""

import json
import re
import logging
import os
from typing import Literal

from dotenv import load_dotenv

load_dotenv()

from src.config import get_settings  # noqa: E402  (must follow load_dotenv)

logger = logging.getLogger(__name__)

# ── Gemini (primary) ──────────────────────────────────────────────────────────

def _call_groq(system: str, user: str, *, json_mode: bool = False) -> str:
    """Call Groq API — OpenAI-compatible, genuinely free, no credit card."""
    from openai import OpenAI
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError("GROQ_API_KEY not set")
    client = OpenAI(api_key=api_key, base_url="https://api.groq.com/openai/v1")
    kwargs = {}
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    resp = client.chat.completions.create(
        model=get_settings().groq_fast_model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user",   "content": user},
        ],
        max_tokens=2048,  # reasoning models spend part of this before answering
        **kwargs,
    )
    return resp.choices[0].message.content.strip()


# ── Local Phi-3 4-bit (fallback) ──────────────────────────────────────────────

_local_pipe = None

def _get_local_pipe():
    """Load Phi-3-mini-4k-instruct with 4-bit quantisation, once."""
    global _local_pipe
    if _local_pipe is not None:
        return _local_pipe

    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, pipeline, BitsAndBytesConfig

    model_id = "microsoft/Phi-3-mini-4k-instruct"
    logger.info("[LLM] Loading local Phi-3 (4-bit)…")

    bnb_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_use_double_quant=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.float16,
    )

    tokenizer = AutoTokenizer.from_pretrained(model_id, trust_remote_code=True)
    model = AutoModelForCausalLM.from_pretrained(
        model_id,
        quantization_config=bnb_config,
        device_map="auto",
        trust_remote_code=True,
        attn_implementation="eager",        # suppress flash-attn warning
    )

    _local_pipe = pipeline(
        "text-generation",
        model=model,
        tokenizer=tokenizer,
        max_new_tokens=512,
        do_sample=False,
        temperature=None,
        top_p=None,
    )
    logger.info("[LLM] Phi-3 loaded.")
    return _local_pipe


def _call_local(system: str, user: str) -> str:
    """
    Call local Phi-3 using the model's chat template.
    CRITICAL: use apply_chat_template so the model does instruction
    following — not raw text completion (which echoes the prompt back).
    """
    pipe = _get_local_pipe()
    tokenizer = pipe.tokenizer

    messages = [
        {"role": "system", "content": system},
        {"role": "user",   "content": user},
    ]

    # apply_chat_template formats messages correctly for Phi-3
    # add_generation_prompt=True appends the <|assistant|> token
    prompt = tokenizer.apply_chat_template(
        messages,
        tokenize=False,
        add_generation_prompt=True,
    )

    outputs = pipe(prompt, return_full_text=False)
    return outputs[0]["generated_text"].strip()


# ── Public API ────────────────────────────────────────────────────────────────

def call_llm(
    system: str,
    user: str,
    *,
    json_mode: bool = False,
    prefer: Literal["gemini", "local"] = "gemini",
    model_tier: str = "fast",
) -> str:
    """
    Call LLM with automatic fallback.

    Tries Gemini first (fast, free, no local VRAM) then falls back to
    local Phi-3 if Gemini is unavailable or errors.

    Returns the raw text response. Callers are responsible for JSON parsing.
    """
    primary_error = None
    if prefer == "gemini":
        try:
            result = _call_groq(system, user, json_mode=json_mode)
            return result
        except Exception as e:
            primary_error = e
            logger.warning(f"[LLM] Groq failed ({e}), falling back to local model")

    # Fallback: local Phi-3
    try:
        result = _call_local(system, user)
        return result
    except Exception as e:
        logger.error(f"[LLM] Local model also failed: {e}")
        # Chain the first failure: a rate limit there is worth a retry later.
        raise RuntimeError(f"Both LLM backends failed. Last error: {e}") from (primary_error or e)


def call_llm_json(system: str, user: str) -> dict:
    """
    Call LLM and parse JSON response. Retries once with error hint on
    parse failure (as specified in CRD workaround section).
    """
    raw = call_llm(system, user, json_mode=True)

    # strip markdown code fences if present
    clean = raw.strip()
    if "```" in clean:
        parts = clean.split("```")
        # grab the block after the first fence
        clean = parts[1] if len(parts) > 1 else clean
        if clean.startswith("json"):
            clean = clean[4:]
    clean = clean.strip().strip("`").strip()
    # extract first JSON object or array if surrounded by text
    m = re.search(r'(\{[\s\S]*\}|\[[\s\S]*\])', clean)
    if m:
        clean = m.group(1)
    # remove trailing commas before } or ] (invalid JSON from Phi-3)
    clean = re.sub(r',\s*([}\]])', r'\1', clean)

    try:
        return json.loads(clean)
    except json.JSONDecodeError as e:
        logger.warning(f"[LLM] JSON parse error: {e} — retrying with error hint")
        retry_user = (
            f"Your previous response failed JSON validation: {e}\n"
            f"Raw response was:\n{raw}\n\n"
            "Fix it and return ONLY valid JSON, no markdown, no explanation."
        )
        raw2 = call_llm(system, retry_user, json_mode=True)
        clean2 = raw2.strip().strip("`").strip()
        if clean2.startswith("json"):
            clean2 = clean2[4:].strip()
        return json.loads(clean2)    # let this raise if still broken

# Backwards-compatible aliases for existing agent files
llm_call = call_llm
llm_call_json = call_llm_json


def llm_call(messages: list, model_tier: str = "fast") -> str:
    """
    Adapter for agent files. Accepts OpenAI-style messages list,
    extracts system + user, calls call_llm.
    Strips markdown code fences so agents can json.loads() directly.
    """
    system = ""
    user = ""
    for m in messages:
        if m.get("role") == "system":
            system = m.get("content", "")
        elif m.get("role") == "user":
            user = m.get("content", "")
    raw = call_llm(system, user)
    # strip ```json ... ``` fences Phi-3 always adds
    clean = raw.strip()
    if "```" in clean:
        parts = clean.split("```")
        clean = parts[1] if len(parts) > 1 else clean
        if clean.startswith("json"):
            clean = clean[4:]
    clean = clean.strip()
    # extract first JSON object/array if surrounded by text
    m = re.search(r'(\{[\s\S]*\}|\[[\s\S]*\])', clean)
    if m:
        clean = m.group(1)
    # remove trailing commas (invalid JSON Phi-3 sometimes emits)
    clean = re.sub(r',\s*([}\]])', r'\1', clean)
    return clean


def llm_call_json(messages: list, model_tier: str = "fast") -> dict:
    system = ""
    user = ""
    for m in messages:
        if m.get("role") == "system":
            system = m.get("content", "")
        elif m.get("role") == "user":
            user = m.get("content", "")
    return call_llm_json(system, user)
