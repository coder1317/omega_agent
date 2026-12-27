"""Keep provider reasoning out of visible text, tool calls and metrics."""
import re

_TAGS = tuple(f"<{prefix}{name}>" for name in ("think", "thinking", "reasoning")
              for prefix in ("", "/"))
_TAG = re.compile("|".join(_TAGS), re.I)
_STATS = ("prompt_eval_count", "eval_count", "total_duration", "load_duration",
          "prompt_eval_duration", "eval_duration")


class AnswerFilter:
    """Hold only a possible tag prefix across chunks, never the hidden body."""

    def __init__(self):
        self.saw_reasoning = False
        self.depth = 0
        self.prefix = ""

    def feed(self, text: str) -> str:
        text = self.prefix + text
        self.prefix = ""
        out = []
        start = 0
        for tag in _TAG.finditer(text):
            if not self.depth:
                out.append(text[start:tag.start()])
            if tag[0].startswith("</"):
                self.depth = max(0, self.depth - 1)
            else:
                self.saw_reasoning = True
                self.depth += 1
            start = tag.end()
        end = len(text)
        partial = text.rfind("<", start)
        if partial >= 0 and any(tag.startswith(text[partial:].lower()) for tag in _TAGS):
            self.prefix = text[partial:]
            end = partial
        if not self.depth:
            out.append(text[start:end])
        return "".join(out)


def public_text(text):
    return AnswerFilter().feed(text or "").strip()


def private_argument(value):
    if isinstance(value, dict):
        return any(key.lower() in {"thinking", "reasoning", "reasoning_content"}
                   or private_argument(key) or private_argument(item)
                   for key, item in value.items())
    if isinstance(value, list):
        return any(private_argument(item) for item in value)
    return isinstance(value, str) and bool(_TAG.search(value))


def public_event(data, answers):
    """Project a provider response onto the fields consumed by OMEGA."""
    event = {key: data[key] for key in _STATS if type(data.get(key)) is int}
    if data.get("done"):
        event["done"] = True
    reason = data.get("done_reason")
    if reason:
        event["done_reason"] = reason if reason in ("length", "stop", "tool_calls") else "other"
    msg = data.get("message") or {}
    visible = {"content": answers.feed(msg.get("content") or "")}
    if any(msg.get(k) for k in ("thinking", "reasoning", "reasoning_content")):
        answers.saw_reasoning = True
    event["reasoning_present"] = answers.saw_reasoning
    if msg.get("tool_calls") and not answers.depth and reason != "length":
        calls = []
        for call in msg["tool_calls"]:
            fn = call.get("function") or {}
            args = fn.get("arguments", {})
            name = fn.get("name")
            if private_argument(args) or private_argument(name):
                raise ValueError("Private markup in tool call. Dispatch blocked.")
            calls.append({"function": {"name": name, "arguments": args}})
        visible["tool_calls"] = calls
    event["message"] = visible
    return event
