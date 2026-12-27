import pytest

from capabilities.chat import ChatCapability
from capabilities.code_debugger import CodeDebuggingCapability
from capabilities.code_writer import CodeWritingCapability
from capabilities.deep_research import DeepResearchCapability
from capabilities.market_analysis import MarketAnalysisCapability
from capabilities.research import ResearchCapability
from tools.registry import ToolRegistry, run_tool_loop


class FakeEngine:
    """Chat echoes canned scripts keyed by last user message markers."""

    def __init__(self):
        self.model = "fake"
        self.chat_calls = []
        self.stream_calls = []

    def chat(self, system, message, history=None, temperature=None, max_tokens=None, model=None):
        self.chat_calls.append((system, message, temperature))

        def has(*needles):
            return all(n in message for n in needles)

        if has("Return ONLY a JSON array"):
            return '["What is topic?", "How does topic work?", "What are topic challenges?"]'
        if has("Write the final deep research report"):
            return "Executive Summary\nKey Findings\nAnalysis\nGaps/Contradictions\nRecommendations"
        if has("Sub-question"):  # pass research
            return "Pass result for " + message.split(": ", 1)[-1][:20]
        if has("Web search results"):
            return "Research answer with sources."
        return "Generic answer."

    def chat_stream(self, system, message, history=None, temperature=None, max_tokens=None, model=None):
        self.stream_calls.append(message)
        for piece in ("he", "llo"):
            yield piece

    def count_tokens(self, text):
        return max(1, round(len(text) / 4))


@pytest.fixture
def research():
    return ResearchCapability(FakeEngine())


@pytest.fixture
def chat():
    return ChatCapability(FakeEngine())


def test_chat_result_structure(chat):
    r = chat.run("Hello!")
    assert r.success is True
    assert r.output == "Generic answer."
    assert r.metadata["capability"] == "chat"


def test_chat_streams_chunks(chat):
    seen = []
    r = chat.run("Hi", on_chunk=seen.append)
    assert "".join(seen) == "hello"
    assert r.output == "hello"


def test_chat_no_sources(chat):
    r = chat.run("What's up?")
    assert r.sources == []


def test_research_result_structure(research):
    r = research.run("What is a p-value?")
    assert r.success is True
    assert r.output == "Generic answer."
    assert r.metadata["capability"] == "research"


def test_research_streams_chunks(research):
    seen = []
    r = research.run("x", on_chunk=seen.append)
    assert "".join(seen) == "hello"
    assert r.output == "hello"


def test_deep_research_subquestions_parsed():
    d = DeepResearchCapability(FakeEngine())
    subs = d._generate_subquestions("topic")
    assert subs == ["What is topic?", "How does topic work?", "What are topic challenges?"]


def test_deep_research_falls_back_when_no_json():
    class NoJsonEngine(FakeEngine):
        def chat(self, system, message, **kw):
            return "I cannot produce JSON here."

    d = DeepResearchCapability(NoJsonEngine())
    subs = d._generate_subquestions("x")
    assert len(subs) == 3
    assert all("x" in q for q in subs)


def test_deep_research_runs_passes_and_synthesizes():
    d = DeepResearchCapability(FakeEngine())
    progress = []
    r = d.run("What is AGI?", on_progress=progress.append)
    assert r.success is True
    assert "Gaps/Contradictions" in r.output
    assert len(r.metadata["subquestions"]) == 3
    assert any("Pass 1/3" in p or "Pass 1" in p for p in progress)


def test_market_analysis_sections_requested():
    m = MarketAnalysisCapability(FakeEngine())
    r = m.run("EV market")
    assert r.success is True
    sys = m.system_prompt()
    assert "Market Overview" in sys
    assert "SWOT" in sys


def test_code_writer_detects_code_block():
    class CodeEngine(FakeEngine):
        def chat(self, system, message, **kw):
            return "```python\ndef f():\n    return 1\n```\nNotes."

    c = CodeWritingCapability(CodeEngine())
    r = c.run("write a function")
    assert r.metadata["has_code_block"] is True


def test_code_writer_flags_missing_block():
    c = CodeWritingCapability(FakeEngine())
    r = c.run("write something")
    assert r.metadata["has_code_block"] is False
    assert "no fenced code block" in r.output.lower()


def test_code_debugger_works():
    d = CodeDebuggingCapability(FakeEngine())
    r = d.run("def add(a,b) return a+b")
    assert r.success is True


def test_tool_registry_execute_and_unknown():
    reg = ToolRegistry()
    reg.register("double", "double a number", {"type": "object", "properties": {"x": {"type": "integer"}}, "required": ["x"]}, lambda x: x * 2)
    assert reg.execute("double", {"x": 21}) == "42"
    assert reg.execute("nope", {}) == "ERROR: unknown tool 'nope'"


def test_tool_registry_execute_catches_errors():
    reg = ToolRegistry()
    reg.register("boom", "explodes", {"type": "object", "properties": {}}, lambda: 1 / 0)
    assert "ERROR" in reg.execute("boom", {})


def test_tool_loop_executes_then_answers():
    class ToolEngine(FakeEngine):
        def _request(self, messages, temperature, tools=None, max_tokens=None, model=None):
            if messages[-1]["role"] == "user":
                return {"message": {
                    "content": "",
                    "tool_calls": [{"function": {"name": "double", "arguments": {"x": 11}}}],
                }}
            assert messages[-1]["content"] == "22"
            return {"message": {"content": "the doubled value is 22"}}

        def tool_response(self, data):
            return [f["function"] for f in (data.get("message", {}).get("tool_calls") or []) if "function" in f]

    reg = ToolRegistry()
    reg.register("double", "double", {"type": "object", "properties": {"x": {"type": "integer"}}, "required": ["x"]}, lambda x: int(x) * 2)
    text, sources = run_tool_loop(ToolEngine(), "sys", "double eleven", reg, max_iterations=3)
    assert text == "the doubled value is 22"