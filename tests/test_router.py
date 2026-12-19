import pytest

from capabilities.prompts import ROUTER_ALIASES, VALID_CAPABILITIES
from core.agent import OmegaAgent
from core.engine import OllamaEngine


class FakeEngine:
    def __init__(self):
        self.model = "fake"
        self.calls = []

    def chat(self, system, message, temperature=None):
        self.calls.append((system, message, temperature))
        return "market_analysis"

    def chat_stream(self, *a, **k):
        yield "delta"

    def count_tokens(self, text):
        return max(1, round(len(text) / 4))

    def is_healthy(self):
        return True

    def list_models(self):
        return ["a", "b"]


def test_prompt_registry_all_capabilities_have_prompts():
    from capabilities.prompts import PROMPTS
    for name in VALID_CAPABILITIES:
        key = name if name != "code_write" else "code_writer"
        assert key in PROMPTS
        active = PROMPTS[key]["active"]
        assert PROMPTS[key][active]  # non-empty active prompt


def test_router_normalizes_alias():
    assert ROUTER_ALIASES["code_writer"] == "code_write"
    assert ROUTER_ALIASES["market"] == "market_analysis"
    assert ROUTER_ALIASES["debug"] == "code_debugger"


def test_agent_has_all_capabilities():
    agent = OmegaAgent(model="fake")
    names = {"chat", "research", "deep_research", "market_analysis",
             "code_write", "code_debugger", "jarvis", "dev"}
    assert set(agent.capabilities) == names


def test_jarvis_capability_uses_registry():
    agent = OmegaAgent(model="fake")
    jarvis = agent.capabilities["jarvis"]
    assert jarvis.registry is agent.registry
    assert "open_url" in agent.registry.names()
    assert "run_command" in agent.registry.names()


def test_agent_run_unknown_capability_returns_failure():
    agent = OmegaAgent.__new__(OmegaAgent)
    agent.capabilities = {}
    agent.engine = OllamaEngine()
    result = agent.run("nope", "x")
    assert result.success is False
    assert "Unknown capability" in result.error


def test_agent_run_wires_memory(monkeypatch):
    from core.agent import OmegaAgent
    from core.memory import MemoryManager

    class Cap:
        def __init__(self): pass
        def run(self, task, history=None, on_progress=None, on_chunk=None):
            return type("R", (), {"success": True, "output": "OUT", "sources": []})()

    agent = OmegaAgent.__new__(OmegaAgent)
    agent.engine = FakeEngine()
    agent.memory = MemoryManager(engine=None, max_history=10, max_tokens=100000)
    agent.capabilities = {"research": Cap()}
    agent.search = None
    agent.last_result = None
    result = agent.run("research", "hello")
    assert result.output == "OUT"
    assert agent.memory.get_context()[-1]["content"] == "OUT"