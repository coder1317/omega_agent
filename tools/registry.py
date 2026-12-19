"""
ToolRegistry + tool loop — lets tool-capable models call real functions
and continue from the result (spec Section 4.2, max 5 iterations).

Model contract: assistant message may contain tool_calls; the agent
executes them and appends tool results back into the conversation.
"""

import json
import logging
import re
from typing import Any, Callable

from config import Config
from core.engine import OllamaEngine

log = logging.getLogger("omega.tools")

_URL_RE = re.compile(r"https?://[^\s\)\]\}]+")

GateFn = Callable[[str, dict], tuple[bool, str]]


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, dict] = {}
        self._gate: GateFn | None = None
        self.max_chars: int = Config.TOOL_RESULT_MAX_CHARS

    def register(self, name: str, description: str, parameters: dict, fn: Callable) -> None:
        self._tools[name] = {
            "description": description,
            "parameters": parameters,
            "fn": fn,
        }

    def set_gate(self, gate: GateFn | None) -> None:
        self._gate = gate

    def names(self) -> list[str]:
        return list(self._tools)

    def restricted_to(self, names: set[str]) -> "ToolRegistry":
        view = ToolRegistry()
        view._tools = {name: spec for name, spec in self._tools.items() if name in names}
        view._gate = self._gate
        view.max_chars = self.max_chars
        return view

    def schemas(self) -> list[dict]:
        return [
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": spec["description"],
                    "parameters": spec["parameters"],
                },
            }
            for name, spec in self._tools.items()
        ]

    def execute(self, name: str, args: dict[str, Any]) -> str:
        spec = self._tools.get(name)
        if spec is None:
            return f"ERROR: unknown tool '{name}'"
        params = spec.get("parameters") or {}
        props = params.get("properties")
        if isinstance(props, dict):
            # small models often echo the parameter schema as the arguments
            call_args = {k: v for k, v in (args or {}).items() if k in props}
            missing = [k for k in params.get("required") or [] if k not in call_args]
            if missing:
                return f"ERROR: missing required argument(s) {', '.join(missing)} for '{name}'"
        else:
            call_args = args or {}
        if self._gate is not None:
            allowed, reason = self._gate(name, call_args)
            if not allowed:
                log.info("tool %s blocked (%s)", name, reason)
                return f"PERMISSION DENIED: '{name}' was not executed — {reason}"
        try:
            result = spec["fn"](**call_args)
            if isinstance(result, (dict, list)):
                result = json.dumps(result, default=str)[: self.max_chars]
            return str(result)[: self.max_chars]
        except Exception as e:
            log.warning("tool %s failed: %s", name, e)
            return f"ERROR: tool '{name}' raised {type(e).__name__}: {e}"


def _make_assistant_tool_msg(calls: list[dict]) -> dict:
    tool_calls = []
    for c in calls:
        args = c.get("arguments") or {}
        if not isinstance(args, dict):
            args = {}
        tool_calls.append({"function": {"name": c.get("name"), "arguments": args}})
    return {"role": "assistant", "content": None, "tool_calls": tool_calls}


def _final_text(data: dict) -> str:
    from core.engine import _strip_thinking

    raw = (data.get("message", {}).get("content") or "").strip()
    return _strip_thinking(raw)


_NAME_RE = re.compile(r'"name"?\s*:?\s*"([A-Za-z0-9_]+)"')
_ARGS_KEY_RE = re.compile(r'"arguments"\s*:\s*\{')


def _balanced_json(text: str, open_idx: int) -> dict | None:
    depth = 0
    for i in range(open_idx, len(text)):
        ch = text[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    parsed = json.loads(text[open_idx : i + 1])
                except json.JSONDecodeError:
                    return None
                return parsed if isinstance(parsed, dict) else None
    return None


def extract_text_tool_call(text: str, names: list[str]) -> tuple[str, dict] | None:
    """
    Recover a tool call that a model emitted as plain text instead of a
    structured `tool_calls` field (some local models, e.g. hermes3 builds, do
    this even when Ollama passes `tools`).

    Strict by construction: the name must be a registered tool, arguments must
    parse to an object, and the result still flows through the permission gate
    and audit log like any structured call.
    """
    if not text or not names:
        return None
    name_match = _NAME_RE.search(text)
    if not name_match or name_match.group(1) not in names:
        return None
    name = name_match.group(1)
    args: dict = {}
    key_match = _ARGS_KEY_RE.search(text)
    if key_match:
        parsed = _balanced_json(text, key_match.end() - 1)
        if parsed is None:
            return None
        args = parsed
    return name, args


def run_tool_loop(
    engine: OllamaEngine,
    system: str,
    user_task: str,
    registry: ToolRegistry,
    max_iterations: int = 5,
    on_progress: Callable[[str], None] | None = None,
    model: str | None = None,
) -> tuple[str, list[str]]:
    """Execute a model + tools until the model finishes or budget is exhausted."""
    if not registry.names():
        return engine.chat(system, user_task, model=model), []
    messages: list[dict] = [{"role": "system", "content": system}, {"role": "user", "content": user_task}]
    for i in range(max_iterations):
        data = engine._request(messages, 0.1, tools=registry.schemas(), model=model)
        calls = engine.tool_response(data)
        if not calls:
            text = _final_text(data)
            if text:
                recovered = extract_text_tool_call(text, registry.names())
                if recovered:
                    log.info("recovered textual tool call %r (model emitted text, not tool_calls)", recovered[0])
                    calls = [{"name": recovered[0], "arguments": recovered[1]}]
                else:
                    return text, _tool_sources(messages)
            if not calls:
                data = engine._request(messages, 0.1, tools=None, model=model)
                return _final_text(data), _tool_sources(messages)
        messages.append(_make_assistant_tool_msg(calls))
        for call in calls:
            name = call.get("name")
            if on_progress:
                on_progress(f"🔧 tool: {name}")
            result = registry.execute(name, call.get("arguments") or {})
            messages.append({"role": "tool", "tool_name": name, "content": result})
    data = engine._request(messages, 0.1, tools=None, model=model)
    return _final_text(data), _tool_sources(messages)


def _tool_sources(messages: list[dict]) -> list[str]:
    urls: list[str] = []
    for m in messages:
        if m.get("role") == "tool":
            urls.extend(u for u in _URL_RE.findall(m.get("content", "")) if u not in urls)
    return urls[:10]