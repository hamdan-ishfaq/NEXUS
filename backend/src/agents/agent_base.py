"""
Agent Base — Shared Tool-Calling Loop
All agents use this: the model calls tools until it submits its answer.
"""
from __future__ import annotations
import json
import logging
import os
import time

from src.agents import trace
from src.config import get_settings

logger = logging.getLogger(__name__)

_groq_client = None


def get_groq_llm(fast: bool = False, backup: bool = False):
    """Returns a ChatGroq instance. Uses GROQ_API_KEY from environment."""
    from langchain_groq import ChatGroq

    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError("GROQ_API_KEY not set")

    settings = get_settings()
    model = settings.groq_fast_model if fast else settings.groq_model
    if backup:
        model = settings.groq_backup_model
    return ChatGroq(
        model=model,
        # gpt-oss models reason first. "low" is enough here and saves the per-minute quota.
        reasoning_effort="low" if "gpt-oss" in model else None,
        api_key=api_key,
        temperature=0.1,
        max_tokens=4096,  # includes the model's reasoning
        max_retries=0,    # waiting is the worker's job: it saves the step and frees the thread
    )


SUBMIT = "submit_answer"
ANSWER_ATTEMPTS = 3


def _invoke(messages: list, tools: list, submit_only: bool, fast: bool):
    """Ask the chosen model; when it is over its limit, ask the backup model (each has its own)."""
    from groq import RateLimitError

    try:
        return _ask(get_groq_llm(fast), messages, tools, submit_only)
    except RateLimitError as e:
        if not get_settings().groq_backup_model:
            raise
        logger.warning(f"Over the limit, using the backup model: {str(e)[:200]}")
        return _ask(get_groq_llm(backup=True), messages, tools, submit_only)


def _ask(llm, messages: list, tools: list, submit_only: bool):
    """
    One model call that must end in a tool call: a real tool, or submit_answer.
    Asking for JSON as plain text does not work with tools bound: some models then
    "call" a tool named json, which the provider refuses.
    """
    from groq import BadRequestError

    if not submit_only:
        try:
            return llm.bind_tools(tools, tool_choice="required").invoke(messages)
        except BadRequestError as e:
            # The model wrote a tool call the provider could not accept. Ask for the answer only.
            logger.warning(f"Tool call refused, asking for the answer directly: {str(e)[:200]}")
    answer_only = llm.bind_tools(tools[-1:], tool_choice=SUBMIT)
    for attempt in range(1, ANSWER_ATTEMPTS + 1):
        try:
            return answer_only.invoke(messages)
        except BadRequestError as e:
            # Now and then the model's output cannot be parsed. The same question works again.
            if attempt == ANSWER_ATTEMPTS:
                raise
            logger.warning(f"Answer refused, attempt {attempt}: {str(e)[:200]}")


def run_agent_loop(
    system_prompt: str,
    user_message: str,
    tools: list,
    answer: type,
    max_iterations: int = 4,
    agent_name: str = "agent",
    fast: bool = False,
) -> tuple[str, list[dict]]:
    """
    The model decides which tools to call, and ends by calling submit_answer with the
    fields of `answer` (see answers.py). Returns (answer as JSON, tool call log).
    The last round offers submit_answer only, so the loop always ends.
    """
    from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
    from langchain_core.tools import StructuredTool

    submit = StructuredTool.from_function(
        func=lambda **fields: "", name=SUBMIT, args_schema=answer,
        description="Give your final answer. Call this once you have what you need.",
    )
    messages = [
        SystemMessage(content=f"{system_prompt}\n\nWhen you are done, call {SUBMIT}."),
        HumanMessage(content=user_message),
    ]
    tool_map = {t.name: t for t in tools}
    log: list[dict] = []

    for iteration in range(1, max_iterations + 1):
        last = iteration == max_iterations or not tools
        response = _invoke(messages, [*tools, submit], submit_only=last, fast=fast)
        trace.model_call(response)
        messages.append(response)
        calls = response.tool_calls
        others = [call for call in calls if call["name"] != SUBMIT]

        if calls and (last or not others):
            final = next(call for call in calls if call["name"] == SUBMIT)
            logger.info(f"[{agent_name}] Finished after {iteration} rounds, {len(log)} tool calls")
            return answer.model_validate(final["args"]).model_dump_json(), log
        if not calls:
            return response.content, log  # plain text; the caller parses or refuses it

        for call in calls:
            if call["name"] == SUBMIT:
                result = f"Read the other results first, then call {SUBMIT} again."
            elif call["name"] not in tool_map:
                result = f"Tool '{call['name']}' not available."
            else:
                logger.info(f"[{agent_name}] Calling tool: {call['name']}")
                started, ok = time.monotonic(), True
                try:
                    result = str(tool_map[call["name"]].invoke(call["args"]))
                except Exception as e:
                    ok = False
                    result = f"Tool error: {e}"
                    logger.error(f"[{agent_name}] Tool {call['name']} failed: {e}")
                trace.tool_call(call["name"], round((time.monotonic() - started) * 1000), ok)
                log.append({"tool": call["name"], "args": call["args"], "result": result[:500]})
            messages.append(ToolMessage(content=result, tool_call_id=call["id"]))

    raise RuntimeError("unreachable: the last round returns")


def parse_json_response(text: str, agent_name: str = "agent") -> dict:
    """
    Robustly parse JSON from LLM response.
    Handles markdown fences, trailing commas, surrounding text.
    """
    import re

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        clean = text.strip()

    # Strip markdown fences
    if "```" in clean:
        parts = clean.split("```")
        clean = parts[1] if len(parts) > 1 else clean
        if clean.startswith("json"):
            clean = clean[4:]

    clean = clean.strip().strip("`").strip()

    # Extract first JSON object or array
    m = re.search(r'(\{[\s\S]*\}|\[[\s\S]*\])', clean)
    if m:
        clean = m.group(1)

    # Remove trailing commas (common LLM mistake)
    clean = re.sub(r',\s*([}\]])', r'\1', clean)

    try:
        return json.loads(clean)
    except json.JSONDecodeError as e:
        logger.error(f"[{agent_name}] JSON parse failed: {e}")
        raise
