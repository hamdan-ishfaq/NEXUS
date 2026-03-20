"""
Agent Base — Shared Tool-Calling Loop
All agents use this to run the bind_tools → execute → respond cycle.
This is what makes them real agents, not prompt chains.
"""
from __future__ import annotations
import json
import logging
import os
from typing import Any

logger = logging.getLogger(__name__)

_groq_client = None


def get_groq_llm(tools: list = None):
    """
    Returns a ChatGroq instance, optionally with tools bound.
    Uses GROQ_API_KEY from environment.
    """
    from langchain_groq import ChatGroq

    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError("GROQ_API_KEY not set")

    llm = ChatGroq(
        model="llama-3.3-70b-versatile",
        api_key=api_key,
        temperature=0.1,
        max_tokens=2048,
    )

    if tools:
        return llm.bind_tools(tools)
    return llm


def run_agent_loop(
    system_prompt: str,
    user_message: str,
    tools: list,
    max_iterations: int = 4,
    agent_name: str = "agent",
) -> tuple[str, list[dict]]:
    """
    Core agentic loop:
    1. Call LLM with tools bound
    2. If LLM calls a tool → execute it, append result, call again
    3. Repeat until LLM gives a final text response (no more tool calls)
    4. Return (final_text, tool_call_log)

    This is what makes each node genuinely agentic — the LLM
    autonomously decides which tools to call and when to stop.
    """
    from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage, AIMessage

    llm_with_tools = get_groq_llm(tools) if tools else get_groq_llm()

    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_message),
    ]

    tool_map = {t.name: t for t in tools} if tools else {}
    tool_call_log = []
    iterations = 0

    while iterations < max_iterations:
        iterations += 1
        response = llm_with_tools.invoke(messages)
        messages.append(response)

        # No tool calls → this is the final answer
        if not response.tool_calls:
            final_text = response.content
            logger.info(f"[{agent_name}] Finished after {iterations} iterations, "
                        f"{len(tool_call_log)} tool calls")
            return final_text, tool_call_log

        # Execute each tool call
        for tool_call in response.tool_calls:
            tool_name = tool_call["name"]
            tool_args = tool_call["args"]
            tool_id   = tool_call["id"]

            logger.info(f"[{agent_name}] Calling tool: {tool_name}({tool_args})")

            if tool_name not in tool_map:
                result = f"Tool '{tool_name}' not available."
            else:
                try:
                    result = tool_map[tool_name].invoke(tool_args)
                    result = str(result)
                except Exception as e:
                    result = f"Tool error: {e}"
                    logger.error(f"[{agent_name}] Tool {tool_name} failed: {e}")

            tool_call_log.append({
                "tool": tool_name,
                "args": tool_args,
                "result": result[:500],  # truncate for log
            })

            # Append tool result to conversation
            messages.append(ToolMessage(content=result, tool_call_id=tool_id))

    # Max iterations reached — get final response without tools
    logger.warning(f"[{agent_name}] Max iterations reached, forcing final response")
    llm_plain = get_groq_llm()
    final = llm_plain.invoke(messages)
    return final.content, tool_call_log


def parse_json_response(text: str, agent_name: str = "agent") -> dict:
    """
    Robustly parse JSON from LLM response.
    Handles markdown fences, trailing commas, surrounding text.
    """
    import re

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
        logger.error(f"[{agent_name}] JSON parse failed: {e} | raw: {text[:200]}")
        raise
