"""
JarvisCapability — the tool-using executor for machine tasks.

This is the capability that finally exercises ToolRegistry.run_tool_loop()
in production: the model is handed the desktop tools (open_url, find_file,
run_command, ...), may call them in a loop, and every call passes the
permission gate before it touches the machine.
"""

from capabilities.base import ProgressFn, Result
from capabilities.streamcap import StreamCapability
from config import Config
from core.commands import APPS, SITES, match_command, non_action


class JarvisCapability(StreamCapability):
    name = "jarvis"
    description = "Computer/jarvis tasks: open sites, find files, run allowlisted commands."
    prompt_key = "jarvis"
    temperature = 0.2
    max_tokens = 900

    def __init__(self, engine, search=None, rag=None, registry=None, mcp_loader=None):
        super().__init__(engine, search, rag)
        self.registry = registry
        self.builtin_tools = set(registry.names()) if registry is not None else set()
        self.mcp_loader = mcp_loader

    def run(
        self, task: str, history=None, on_progress: ProgressFn | None = None,
        on_chunk=None, *, use_mcp: bool = False,
    ) -> Result:
        from tools.registry import ToolGenerationLimit, run_tool_loop

        outcomes, reports = [], []
        verbose = Config.VERBOSITY in {"verbose", "debug"}

        def observe(result, args):
            reports.append(_describe(result, args))
            if Config.VERBOSITY == "debug" and on_progress:
                on_progress(f"{result.tool_name} {result.status} ({result.duration_ms} ms)")

        direct = False
        try:
            registry = self.registry
            if use_mcp:
                if on_progress:
                    on_progress("Connecting MCP tools...")
                bridges = self.mcp_loader() if self.mcp_loader is not None else []
                if not bridges:
                    return self._fail(error="No MCP servers are connected. Run /mcp to check configuration.")
            else:
                if reply := self.identity_reply(task):
                    return reply
                if registry is not None:
                    registry = registry.restricted_to(self.builtin_tools)
                command = match_command(task)
                guard = None if command else non_action(task)
                if command and registry is not None:
                    direct = True
                    if verbose and on_progress:
                        on_progress(f"Direct request for {command.name}...")
                    result = registry.execute_result(command.name, command.args)
                    outcomes.append(result.facts())
                    observe(result, command.args)
                elif guard == "decline":
                    text = "Okay, I didn't perform that action."
                    return Result(True, text, metadata={"capability": self.name, "local_turn": True,
                                                        "verified": False, "outcomes": [], "memory_summary": text})
                elif guard == "clarify":
                    return self._fail(error="Which site or app do you mean? For searches, specify YouTube or Brave and the exact terms.")
                elif guard == "conversation":
                    if on_progress:
                        on_progress("Thinking...")
                    text = self._chat(self.system_prompt() + "\nExplain only. No tools are available.",
                                      task, history=history, temperature=self.temperature)
                    return Result(bool(text), text, error=None if text else "Empty response from model",
                                  metadata={"capability": self.name, "verified": False, "outcomes": []})

            if direct:
                text, loop_sources = "", []
            else:
                if on_progress:
                    on_progress("Waiting for the model. Press Ctrl+C to cancel.")
                if registry is None or not registry.names():
                    text = self._chat(self.system_prompt(), task, history=history, temperature=self.temperature)
                    loop_sources = []
                else:
                    text, loop_sources = run_tool_loop(
                        self.engine, self.system_prompt(), task, registry,
                        max_iterations=Config.TOOL_MAX_ITERATIONS,
                        on_progress=on_progress if verbose else None,
                        model=self.model, outcomes=outcomes, on_result=observe,
                    )
        except ToolGenerationLimit:
            reason = " ".join([*reports, f"Model reached the token limit ({Config.MAX_TOKENS}). "
                               "No actions from the incomplete reply were executed."])
            return Result(False, reason, error=reason, metadata={
                "capability": self.name, "verified": False, "outcomes": outcomes,
                "tools": [r["tool_name"] for r in outcomes], "generation_error": "truncated",
            })
        except Exception as exc:
            if not outcomes:
                return self._fail(error=f"Tool loop failed ({type(exc).__name__}).")
            text, loop_sources = "", []

        summary = ", ".join(
            f"{r['tool_name']} {r['status']}" +
            (f" (exit {r['exit_code']})" if r["exit_code"] is not None else "")
            for r in outcomes
        ) or "No tools executed"
        names = [r["tool_name"] for r in outcomes]
        metadata = {"capability": self.name, "verified": False, "outcomes": outcomes,
                    "tools": names, "memory_summary": summary, "local_turn": direct}
        report = " ".join(message for i, message in enumerate(reports)
                          if not (i and outcomes[i]["status"] == "denied" and message == reports[i-1]))
        if any(r["status"] != "success" for r in outcomes):
            return Result(False, report, error=report, metadata=metadata)
        if not direct and not text:
            reason = (report or summary).rstrip(".") + ". No final reply."
            return Result(False, reason, error=reason, metadata=metadata)
        if names and set(names) <= {"open_url", "launch_app", "tell_joke"}:
            output, loop_sources = report, []
        else:
            output = (report or "No tools executed.") + "\n" + text
        if on_chunk is not None:
            on_chunk(output)
        return Result(True, output, sources=loop_sources, metadata=metadata)


def _describe(result, args):
    """Describe only observed effects. Never echo model-generated command output."""
    name = result.tool_name
    if result.status == "denied":
        return "Permission denied. I didn't perform that action."
    if name == "launch_app" and result.status in {"failed", "unavailable", "success"}:
        label = APPS.get(args["app"].strip().lower(), "the application")
        if result.success:
            return f"Sent a launch request for {label}."
        return f"I couldn't launch {label}. It may not be installed."
    if name == "open_url" and result.status == "failed":
        return "I couldn't send the request to your browser. Check your default browser."
    label = {"run_command": "Command", "run_python": "Python process", "find_file": "File search",
             "read_file": "File read", "save_text": "File write", "delete_file": "File deletion",
             "web_search": "Web search", "open_url": "Browser request", "launch_app": "App launch",
             "tell_joke": "Joke request"}.get(name, "Tool request")
    if result.success:
        if name == "open_url":
            site = SITES.get(args["target"].strip().lower(), "the link")
            query = args.get("query", "").strip()
            if query:
                return f"Sent your {site} search for {query[:500]}."
            return f"Sent {site} to your browser."
        if name == "tell_joke":
            return result.output
        if result.exit_code is None:
            return f"{label} completed."
    if result.exit_code is not None:
        return f"{label} exited with code {result.exit_code}."
    reason = {"invalid": "received invalid arguments", "unavailable": "is unavailable",
              "timed_out": "timed out", "unknown": "couldn't be confirmed"}.get(result.status, "failed")
    return f"{label} {reason}."
