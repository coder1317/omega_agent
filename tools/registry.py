"""
ToolRegistry + tool loop — lets tool-capable models call real functions
and continue from the result (spec Section 4.2, max 5 iterations).

Model contract: assistant message may contain tool_calls; the agent
executes them and appends tool results back into the conversation.
"""

import json
import logging
import re
from dataclasses import replace
from time import perf_counter
from typing import Any, Callable

from config import Config
from core.engine import OllamaEngine
from core.response import private_argument
from tools.result import ToolResult

log = logging.getLogger("omega.tools")

_URL_RE = re.compile(r'https?://[^\s"\)\]\}]+')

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

    def for_project(self, batch, target=None):
        """A short-lived view. Project paths and staging are never model arguments."""
        from tools import desktop
        from tools.verification import unchanged
        from tools.edits import EditError
        import sys

        view = self.restricted_to({"save_text", "run_command"})
        if self._gate is None or "save_text" not in view._tools:
            raise EditError("Development requires a gated save tool.")
        if view._tools["save_text"]["fn"] is not desktop.save_text_result:
            raise EditError("Staging requires the built-in save handler.")
        view._tools["save_text"] = {**view._tools["save_text"], "fn": batch.stage}

        def gate(name, args):
            details = dict(args, cwd=str(batch.root))
            if name == "save_text":
                details["diff"] = batch.preview(args["path"], args["content"])
            elif target:
                details["interpreter"] = sys.executable
            return self._gate(name, details)

        view.set_gate(gate)
        if "run_command" in view._tools:
            handler = view._tools["run_command"]["fn"]

            def run(command):
                if (not batch.root.is_dir() or batch.root.resolve() != batch.root
                        or not unchanged(target) or not batch.installed()):
                    return ToolResult("run_command", "denied", error="Project or tests changed.")
                if handler is desktop.run_command_result:
                    return handler(command, cwd=batch.root)
                return handler(command=command)

            view._tools["run_command"] = {**view._tools["run_command"], "fn": run}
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
        """Compatibility adapter. All callers share validation and authorization."""
        return self.execute_result(name, args).render(self.max_chars)

    def execute_result(self, name: str, args: dict[str, Any], *, denied=None) -> ToolResult:
        start = perf_counter()
        if not isinstance(name, str) or not name:
            return ToolResult("unknown", "invalid", error="ERROR: invalid tool name")
        try:
            result = self._dispatch(name, args, denied)
        except Exception as exc:
            result = ToolResult(name, "failed", error=f"ERROR: tool raised {type(exc).__name__}")
        return replace(result.bounded(self.max_chars), duration_ms=int((perf_counter() - start) * 1000))

    def _dispatch(self, name, args, denied):
        spec = self._tools.get(name)
        if spec is None:
            return ToolResult("unknown", "unavailable", error=f"ERROR: unknown tool '{name[:80]}'")
        if not isinstance(args, dict) or not all(isinstance(k, str) for k in args):
            return ToolResult(name, "invalid", error="ERROR: arguments must be an object")
        params = spec.get("parameters") or {}
        props = params.get("properties")
        if isinstance(props, dict):
            # Preserve compatibility with small models echoing schema fields.
            args = {k: v for k, v in args.items() if k in props}
            for key, value in args.items():
                rule = props[key]
                if not _valid_type(rule.get("type"), value) or ("enum" in rule and value not in rule["enum"]):
                    return ToolResult(name, "invalid", error=f"ERROR: invalid argument {key}")
        missing = [k for k in params.get("required") or [] if k not in args]
        if missing:
            return ToolResult(name, "invalid", error=f"ERROR: missing required argument(s) {', '.join(missing)}")
        fingerprint = None
        if denied is not None:
            key_args = args
            if name == "run_command" and isinstance(args.get("command"), str):
                key_args = {"command": args["command"].split()}
            fingerprint = (name, json.dumps(key_args, sort_keys=True))
        if denied is not None and fingerprint in denied:
            return ToolResult(name, "denied", error="PERMISSION DENIED: already declined for this task")
        if self._gate is not None:
            allowed, _ = self._gate(name, args)
            if not allowed:
                if denied is not None:
                    denied.add(fingerprint)
                return ToolResult(name, "denied", error=f"PERMISSION DENIED: '{name}' was not executed")
        value = spec["fn"](**args)
        if isinstance(value, ToolResult):
            if value.tool_name != name:
                return ToolResult(name, "unknown", error="ERROR: mismatched tool result")
            if denied is not None and value.status == "denied":
                denied.add(fingerprint)
            return value
        # Legacy text is still usable by consumers but cannot prove an action.
        text = json.dumps(value, default=str) if isinstance(value, (dict, list)) else str(value)
        return ToolResult(name, "unknown", text)


def _valid_type(expected, value):
    if isinstance(expected, list):
        return any(_valid_type(item, value) for item in expected)
    types = {"string": (str,), "integer": (int,), "number": (int, float),
             "boolean": (bool,), "array": (list,), "object": (dict,), "null": (type(None),)}
    return expected is None or type(value) in types.get(expected, ())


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


class ToolGenerationLimit(Exception):
    """A partial model turn cannot authorize a tool call."""


def run_tool_loop(
    engine: OllamaEngine,
    system: str,
    user_task: str,
    registry: ToolRegistry,
    max_iterations: int = 5,
    on_progress: Callable[[str], None] | None = None,
    model: str | None = None,
    outcomes: list[dict] | None = None,
    on_result: Callable[[ToolResult, dict], None] | None = None,
) -> tuple[str, list[str]]:
    """Execute a model + tools until the model finishes or budget is exhausted."""
    if not registry.names():
        return engine.chat(system, user_task, model=model), []
    messages: list[dict] = [{"role": "system", "content": system}, {"role": "user", "content": user_task}]
    denied = set()
    unsuccessful = []

    def request(tools):
        data = engine._request(messages, 0.1, tools=tools, model=model)
        if data.get("done_reason") == "length":
            raise ToolGenerationLimit
        return data

    def finish(text):
        if unsuccessful:
            text = "Task unverified. " + ", ".join(unsuccessful)
        return text, _tool_sources(messages)

    for _ in range(max_iterations):
        data = request(registry.schemas())
        calls = engine.tool_response(data)
        if not calls:
            text = _final_text(data)
            if text:
                recovered = extract_text_tool_call(text, registry.names())
                if recovered:
                    if private_argument(recovered[1]):
                        raise ValueError("Private markup in text tool call. Dispatch blocked.")
                    log.info("recovered textual tool call %r (model emitted text, not tool_calls)", recovered[0])
                    calls = [{"name": recovered[0], "arguments": recovered[1]}]
                else:
                    return finish(text)
            if not calls:
                data = request(None)
                return finish(_final_text(data))
        calls = [c if isinstance(c, dict) else {} for c in calls]
        messages.append(_make_assistant_tool_msg(calls))
        for call in calls:
            name = call.get("name")
            if on_progress:
                label = name if isinstance(name, str) and name in registry.names() else "unknown"
                on_progress(f"🔧 tool: {label}")
            result = registry.execute_result(name, call.get("arguments", {}), denied=denied)
            if not result.success and (outcomes is not None or result.status != "unknown"
                                       or result.tool_name in ("run_command", "run_python")):
                unsuccessful.append(f"{result.tool_name} {result.status}")
            content = result.render(registry.max_chars)
            if outcomes is not None:
                outcomes.append(result.facts())
                # Status sits outside the clipped observation. Treat text as data.
                content = json.dumps({"status": result.status, "exit_code": result.exit_code,
                                      "truncated": result.truncated, "text": content})
            if on_result:
                on_result(result, call.get("arguments", {}))
            messages.append({"role": "tool", "tool_name": result.tool_name, "content": content})
    data = request(None)
    return finish(_final_text(data))


def _tool_sources(messages: list[dict]) -> list[str]:
    urls: list[str] = []
    for m in messages:
        if m.get("role") == "tool":
            urls.extend(u for u in _URL_RE.findall(m.get("content", "")) if u not in urls)
    return urls[:10]
