"""Imports under src must be covered by pyproject.toml, and the LLM client must build."""
import ast
import importlib.util
import re
import socket
import sys
from importlib import metadata
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]

# Imported inside functions and installed only with the optional "ml" extra
# (local model and spaCy). The code works without them.
ML_ONLY = {"torch", "transformers", "spacy"}


def _imported_modules() -> set[str]:
    """Top-level names of every third-party import, including inside functions."""
    names = set()
    for path in (BACKEND / "src").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                names.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and not node.level:
                names.add(node.module.split(".")[0])
    return names - set(sys.stdlib_module_names) - {"src", "__future__"}


def _normalise(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _declared_core() -> set[str]:
    text = (BACKEND / "pyproject.toml").read_text()
    block = re.search(r"^dependencies = \[\n(.*?)^\]", text, re.S | re.M).group(1)
    return {_normalise(m) for m in re.findall(r'^\s*"([A-Za-z0-9._-]+)', block, re.M)}


def test_every_import_is_a_declared_core_dependency():
    declared = _declared_core()
    # starlette is FastAPI's own base and is versioned by FastAPI
    declared_modules = {"starlette"}
    providers = metadata.packages_distributions()
    missing = []
    for module in sorted(_imported_modules() - ML_ONLY - declared_modules):
        distributions = {_normalise(d) for d in providers.get(module, [])}
        if not distributions & declared or importlib.util.find_spec(module) is None:
            missing.append(module)
    assert missing == []


def test_ml_exceptions_are_still_imported():
    assert ML_ONLY <= _imported_modules()


def test_llm_clients_build_without_network(monkeypatch):
    from langchain_core.tools import tool
    from openai import OpenAI

    from src.agents.agent_base import get_groq_llm

    def no_network(*_args, **_kwargs):
        raise AssertionError("network used")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "getaddrinfo", no_network)
    monkeypatch.setenv("GROQ_API_KEY", "dummy-key")

    @tool
    def echo(text: str) -> str:
        """Return the text."""
        return text

    assert get_groq_llm() is not None
    assert get_groq_llm([echo]) is not None
    OpenAI(api_key="dummy-key", base_url="https://api.groq.com/openai/v1")
