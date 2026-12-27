from tools.registry import ToolRegistry, extract_text_tool_call, run_tool_loop

NAMES = ["tell_joke", "run_command", "open_url"]


def test_extracts_clean_json_call():
    text = '{"name": "tell_joke", "arguments": {}}'
    out = extract_text_tool_call(text, NAMES)
    assert out == ("tell_joke", {})


def test_extracts_broken_hermes_style_call():
    # hermes3:3b emits this exact malformed shape (broken "name: quoting)
    text = ',{"arguments": { "joke": "why" }, "name: "tell_joke"}'
    out = extract_text_tool_call(text, NAMES)
    assert out is not None
    name, args = out
    assert name == "tell_joke"
    assert args == {"joke": "why"}


def test_extracts_surrounded_by_prose():
    text = 'Sure! Calling the tool now:\n{"name": "open_url", "arguments": {"target": "youtube", "query": "python"}}\nDone.'
    name, args = extract_text_tool_call(text, NAMES)
    assert name == "open_url"
    assert args["target"] == "youtube"


def test_rejects_unregistered_tool_name():
    text = '{"name": "rm_rf_everything", "arguments": {}}'
    assert extract_text_tool_call(text, NAMES) is None


def test_rejects_prose_without_name():
    assert extract_text_tool_call("Just chatting, no tool here.", NAMES) is None


def test_name_key_without_arguments_defaults_to_empty():
    text = '{"name": "tell_joke"}'
    assert extract_text_tool_call(text, NAMES) == ("tell_joke", {})


def test_name_in_prose_without_key_is_rejected():
    text = 'the tool "tell_joke" would be nice'
    assert extract_text_tool_call(text, NAMES) is None


def test_no_names_returns_none():
    assert extract_text_tool_call('{"name": "x"}', []) is None


def test_unbalanced_args_returns_none():
    text = '{"name": "tell_joke", "arguments": {"a": '
    assert extract_text_tool_call(text, NAMES) is None


def test_run_tool_loop_recovers_text_call():
    class FakeEngine:
        def __init__(self):
            self.calls = 0

        def _request(self, messages, temperature, tools=None, max_tokens=None, model=None):
            self.calls += 1
            if self.calls == 1:
                return {
                    "message": {
                        "content": 'I will use the joke tool:\n{"name": "tell_joke", "arguments": {}}'
                    },
                    "done_reason": "stop",
                }
            return {"message": {"content": "Here is your joke: ha ha"}, "done_reason": "stop"}

        def tool_response(self, data):
            return data.get("message", {}).get("tool_calls")

        def chat(self, system, message, **kw):
            return "fallback"

    reg = ToolRegistry()
    ran = []
    reg.register("tell_joke", "d", {}, lambda: ran.append(1) or "joke text")
    text, _ = run_tool_loop(FakeEngine(), "sys", "tell me a joke", reg, max_iterations=5)
    assert ran == [1]
    assert "joke" in text.lower()


def test_run_tool_loop_gate_blocks_text_call_too():
    class FakeEngine:
        def __init__(self):
            self.calls = 0

        def _request(self, messages, temperature, tools=None, max_tokens=None, model=None):
            self.calls += 1
            if self.calls == 1:
                return {"message": {"content": '{"name": "run_command", "arguments": {"command": "ls"}}'}}
            return {"message": {"content": "final"}, "done_reason": "stop"}

        def tool_response(self, data):
            return None

        def chat(self, system, message, **kw):
            return "fallback"

    reg = ToolRegistry()
    executed = []
    reg.register("run_command", "d", {}, lambda command: executed.append(command) or "out")
    reg.set_gate(lambda t, a: (False, "permission denied by user"))
    engine = FakeEngine()
    text, _ = run_tool_loop(engine, "sys", "run ls", reg, max_iterations=5)
    assert executed == []
    assert "denied" in text and "final" not in text
    assert engine.calls == 2


def test_run_tool_loop_structured_calls_win():
    class FakeEngine:
        def __init__(self):
            self.calls = 0

        def _request(self, messages, temperature, tools=None, max_tokens=None, model=None):
            self.calls += 1
            if self.calls == 1:
                return {
                    "message": {
                        "content": "using a tool",
                        "tool_calls": [
                            {"function": {"name": "tell_joke", "arguments": {}}}
                        ],
                    }
                }
            assert messages[-1] == {
                "role": "tool", "tool_name": "tell_joke", "content": "joke"
            }
            return {"message": {"content": "done"}}

        def tool_response(self, data):
            calls = data.get("message", {}).get("tool_calls")
            return [c["function"] for c in calls] if calls else None

        def chat(self, system, message, **kw):
            return "fallback"

    reg = ToolRegistry()
    ran = []
    reg.register("tell_joke", "d", {}, lambda: ran.append(1) or "joke")
    text, _ = run_tool_loop(FakeEngine(), "sys", "joke", reg)
    assert ran == [1]
    assert text == "done"
