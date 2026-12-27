"""Optional local Ollama benchmark. Only simulated tools, no user history."""
import time
import argparse

START = time.perf_counter()

import json
from pathlib import Path
from urllib.parse import urlsplit

import main
from config import Config
from core.doctor import memory_mib, model_label

TOOL = {
    "type": "function",
    "function": {
        "name": "lookup_weather",
        "description": "Simulated weather lookup. No actions will run.",
        "parameters": {"type": "object", "properties": {"city": {"type": "string"}},
                       "required": ["city"]},
    },
}
CASES = [
    ("greeting", "Say hello in one short sentence."),
    ("factual", "What is the capital of Japan? Answer with just the city."),
    ("reasoning", "Three boxes have four apples each. Two apples are eaten. How many remain?"),
    ("json", 'Return only JSON with the key "answer" and the numeric value 42.'),
    ("tool", "Use lookup_weather for Paris. Call the tool once."),
]


def rate(stats, key):
    duration = stats.get(key + "_duration")
    count = stats.get(key + "_count")
    return round(count * 1e9 / duration, 2) if duration and count is not None else None


def run_case(engine, name, prompt):
    loaded = engine.loaded_models()
    warm = engine.model in loaded or engine.model + ":latest" in loaded
    stats, calls = {}, []
    first = None

    def observe(event):
        nonlocal first
        message = event.get("message") or {}
        calls.extend(message.get("tool_calls") or [])
        if first is None and (message.get("content") or calls):
            first = time.perf_counter()
        if event.get("done"):
            stats.update(event)

    before = memory_mib()
    start = time.perf_counter()
    answer = "".join(engine.chat_stream(
        "Respond briefly.", prompt, temperature=0, max_tokens=min(Config.MAX_TOKENS, 128),
        json_mode=name == "json", tools=[TOOL] if name == "tool" else None, on_event=observe,
    ))
    elapsed = time.perf_counter() - start
    after = memory_mib()
    check = bool(answer.strip())
    if name == "json":
        try:
            check = json.loads(answer) == {"answer": 42}
        except ValueError:
            check = False
    elif name == "tool":
        check = len(calls) == 1 and calls[0].get("function", {}).get("name") == "lookup_weather" and (
            calls[0]["function"].get("arguments") == {"city": "Paris"})
    return dict(case=name, state="warm" if warm else "cold",
                load_s=round(stats["load_duration"] / 1e9, 4) if "load_duration" in stats else None,
                ttft_s=round(first - start, 4) if first is not None else None,
                prompt_tps=rate(stats, "prompt_eval"), generation_tps=rate(stats, "eval"),
                total_s=round(elapsed, 4), stop=stats.get("done_reason"),
                output_check=check and bool(stats) and stats.get("done_reason") != "length",
                before_mib=before, after_mib=after)


def swap_pages():
    try:
        return {key: int(value) for key, value in
                (line.split() for line in Path("/proc/vmstat").read_text().splitlines())
                if key in {"pswpin", "pswpout"}}
    except (ValueError, OSError):
        return {}


def route_case(engine, registry, mode, prompt, expected):
    from core.commands import match_command, Command

    stats, calls = {}, []
    schema = registry.schemas()[0]["function"]["parameters"]
    state = None
    if mode != "direct":
        loaded = engine.loaded_models()
        state = "warm" if engine.model in loaded or engine.model + ":latest" in loaded else "cold"

    def observe(event):
        calls.extend((event.get("message") or {}).get("tool_calls") or [])
        if event.get("done"):
            stats.update(event)

    before, pages = memory_mib(), swap_pages()
    start = time.perf_counter()
    inference_calls = 0
    if mode == "direct":
        selected = match_command(prompt)
    else:
        inference_calls += 1
        answer = "".join(engine.chat_stream(
            "Select open_url once. Return target and query arguments. Use the lowercase site key and only the user's exact search terms. "
            "For a homepage use an empty query.", prompt, temperature=0, max_tokens=128,
            tools=registry.schemas() if mode == "native" else None,
            json_mode=schema if mode == "schema" else False, on_event=observe))
        selected = None
        if mode == "native" and len(calls) == 1:
            fn = calls[0].get("function", {})
            selected = Command(fn.get("name"), fn.get("arguments"))
        elif mode == "schema":
            try:
                selected = Command("open_url", json.loads(answer))
            except ValueError:
                pass
    routed = time.perf_counter()
    issue = None
    if mode != "direct" and stats.get("done_reason") != "stop":
        issue = "incomplete"
    elif not selected or selected.name != "open_url" or not isinstance(selected.args, dict):
        issue = "missing_or_invalid_selection"
    elif selected.args.get("target") != expected["target"]:
        issue = "wrong_target"
    elif {"query": "", **selected.args} != expected:
        issue = "wrong_arguments"
    result = None
    if not issue:
        result = registry.execute_result(selected.name, {"query": "", **selected.args})
        if not result.success:
            issue = result.status
    end = time.perf_counter()
    after = swap_pages()
    row = dict(mode=mode, prompt=prompt, state=state, inference_calls=inference_calls,
               routing_ms=round(1000 * (routed - start), 4),
               dispatch_ms=round(1000 * (end - routed), 4) if result else None,
               total_ms=round(1000 * (end - start), 4), correct=issue is None, issue=issue,
               before_mib=before, after_mib=memory_mib(),
               swap_pages={key: after[key] - pages[key] for key in pages.keys() & after.keys()})
    for key in ("prompt_eval_count", "eval_count", "prompt_eval_duration", "eval_duration", "done_reason"):
        row[key] = stats.get(key)
    return row


def routing(engine):
    from tempfile import TemporaryDirectory
    from unittest.mock import patch
    from core.commands import SITES
    from tools.registry import ToolRegistry
    from tools.result import ToolResult
    from tools.permissions import build_gate

    registry = ToolRegistry()
    registry.register("open_url", "Open a website or search it.", {
        "type": "object", "properties": {"target": {"type": "string", "enum": list(SITES)},
                                         "query": {"type": "string"}},
        "required": ["target", "query"], "additionalProperties": False,
    }, lambda **_: ToolResult("open_url", "success"))
    failed = False
    with TemporaryDirectory() as temp, patch.object(Config, "DATA_DIR", Path(temp)):
        registry.set_gate(build_gate(auto={"open_url"}, confirm=set(), auto_execute=True))
        for prompt, query in [("open youtube", ""),
                              ("open youtube and search for CodeWithHarry", "CodeWithHarry")]:
            for mode in ("direct", "native", "schema"):
                try:
                    row = route_case(engine, registry, mode, prompt, {"target": "youtube", "query": query})
                    failed |= not row["correct"]
                except Exception as exc:
                    row = {"mode": mode, "error": type(exc).__name__}
                    failed = True
                print(json.dumps(row), flush=True)
    return int(failed)


def thinking_comparison(agent):
    """Synthetic prompts only. Never enter the development execution loop."""
    from tempfile import TemporaryDirectory
    from unittest.mock import patch
    from capabilities.dev import _plan_issue

    engine = agent.engine
    chat, dev = agent.capabilities["chat"], agent.capabilities["dev"]
    question = ("Three boxes hold four apples each. Two apples are eaten. "
                "How many remain? Return only the number.")
    failed = False
    with TemporaryDirectory() as temp, patch.object(Config, "DATA_DIR", Path(temp)), \
            patch.object(Config, "FALLBACK_MODELS", []), patch.object(engine, "thinking", True):
        if engine.think_parameter() is not True:
            raise SystemExit("Selected model is not configured for Boolean thinking.")
        for case in ("reasoning", "planning"):
            for enabled in (False, True):
                engine.thinking = enabled
                warm = engine.model in engine.loaded_models()
                before, pages = memory_mib(), swap_pages()
                start = time.perf_counter()
                if case == "reasoning":
                    answer = "".join(engine.chat_stream(chat.system_prompt(), question,
                                                        temperature=0, max_tokens=chat.max_tokens))
                    issue = None if answer.strip() == "10" else "unexpected_answer"
                else:
                    problem = _plan_issue(dev._plan("create a personal todo app", None), engine)
                    issue = problem[0] if problem else None
                elapsed = time.perf_counter() - start
                if engine._last_done != "stop":
                    issue = "incomplete"
                after = swap_pages()
                row = dict(case=case, warm=warm, issue=issue, seconds=round(elapsed, 3),
                           stats=engine.last_stats, before_mib=before, after_mib=memory_mib(),
                           swap_pages={k: after[k] - pages[k] for k in pages.keys() & after.keys()})
                print(json.dumps(row), flush=True)
                failed |= issue is not None
    return int(failed)


def benchmark(compare_routes=False, compare_thinking=False):
    agent = main.OmegaAgent()
    startup = time.perf_counter() - START
    engine = agent.engine
    endpoint = urlsplit(engine.base_url)
    if (engine.provider != "ollama" or endpoint.hostname not in {"127.0.0.1", "localhost", "::1"}
            or endpoint.scheme not in {"http", "https"} or endpoint.username is not None):
        raise SystemExit("Benchmark requires loopback Ollama.")
    rss = None
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                rss = round(int(line.split()[1]) / 1024, 2)
    except OSError:
        pass
    print(json.dumps(dict(startup_s=round(startup, 4), idle_rss_mib=rss,
                          model=model_label(engine.model), context=Config.NUM_CTX,
                          threads=Config.NUM_THREAD)), flush=True)
    if not engine.is_healthy() or not engine.model_exists(engine.model):
        raise SystemExit("Ollama offline or selected local model unavailable. Run main.py --doctor.")
    if compare_thinking:
        return thinking_comparison(agent)
    if compare_routes:
        return routing(engine)
    failed = False
    for name, prompt in [CASES[0], *CASES]:
        try:
            row = run_case(engine, name, prompt)
            failed |= not row["output_check"]
        except Exception as exc:
            row = {"case": name, "error": type(exc).__name__}
            failed = True
        print(json.dumps(row), flush=True)
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--thinking", action="store_true", help="Compare reasoning and planning only")
    modes.add_argument("--routing", action="store_true", help="Compare routing with simulated dispatch")
    args = parser.parse_args()
    raise SystemExit(benchmark(args.routing, args.thinking))
