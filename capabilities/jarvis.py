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
        from tools.registry import run_tool_loop

        try:
            registry = self.registry
            if use_mcp:
                if on_progress:
                    on_progress("Connecting MCP tools...")
                bridges = self.mcp_loader() if self.mcp_loader is not None else []
                if not bridges:
                    return self._fail(error="No MCP servers are connected. Run /mcp to check configuration.")
            elif registry is not None:
                registry = registry.restricted_to(self.builtin_tools)

            if on_progress:
                on_progress("Waiting for the model. Press Ctrl+C to cancel.")
            if registry is None or not registry.names():
                text = self._chat(
                    self.system_prompt(), task, history=history,
                    temperature=self.temperature, stream=on_chunk is not None, on_chunk=on_chunk,
                )
                if not text:
                    return self._fail(error="Empty response from model")
                return Result(True, text, metadata={"capability": self.name})

            text, loop_sources = run_tool_loop(
                self.engine,
                self.system_prompt(),
                task,
                registry,
                max_iterations=Config.TOOL_MAX_ITERATIONS,
                on_progress=on_progress,
                model=self.model,
            )
            if not text:
                return self._fail(error="The agent finished without a final answer.")
            if on_chunk is not None:
                on_chunk(text)
            return Result(True, text, sources=loop_sources,
                          metadata={"capability": self.name, "tools": registry.names()})
        except Exception as e:
            return self._fail(error=str(e))
