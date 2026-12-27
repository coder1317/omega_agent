"""
OmegaAgent — the ONE agent. Owns the engine, shared memory, all capability
classes, and the router. No second agent anywhere (spec C-1..C-5, A-1..A-6).

Routing is an LLM classification call (temperature 0) with a fallback to
research for anything ambiguous (A-3, A-4).
"""

from collections.abc import Callable

from capabilities.chat import ChatCapability
from capabilities.code_debugger import CodeDebuggingCapability
from capabilities.code_writer import CodeWritingCapability
from capabilities.deep_research import DeepResearchCapability
from capabilities.dev import DevCapability
from capabilities.jarvis import JarvisCapability
from capabilities.market_analysis import MarketAnalysisCapability
from capabilities.prompts import PROMPTS, ROUTER, ROUTER_ALIASES, VALID_CAPABILITIES
from capabilities.research import ResearchCapability
from config import Config
from core.engine import OllamaConnectionError, OllamaEngine
from core.logger import get_logger
from core.memory import MemoryManager
from tools import desktop
from tools.permissions import build_gate
from tools.registry import ToolRegistry
from tools.result import ToolResult
from tools.web_search import WebSearch

log = get_logger("agent")


class OmegaAgent:
    def __init__(self, model: str | None = None, confirm_fn=None):
        self.engine = OllamaEngine(model=model)
        self.memory = MemoryManager(engine=self.engine)
        self.search = WebSearch()
        self.registry = ToolRegistry()
        self.last_result = None
        self._rag = None

        cap_kwargs = {"engine": self.engine, "search": self.search}
        self.capabilities = {
            "chat": ChatCapability(**cap_kwargs),
            "research": ResearchCapability(**cap_kwargs),
            "deep_research": DeepResearchCapability(**cap_kwargs),
            "market_analysis": MarketAnalysisCapability(**cap_kwargs),
            "code_write": CodeWritingCapability(**cap_kwargs),
            "code_debugger": CodeDebuggingCapability(**cap_kwargs),
        }
        self.name = "OmegaAgent"
        self._bridges: list | None = None
        self._register_tools()
        self.registry.set_gate(
            build_gate(confirm_fn=confirm_fn or self._default_confirm)
        )
        self.capabilities["jarvis"] = JarvisCapability(
            engine=self.engine, search=self.search,
            registry=self.registry, mcp_loader=self.mcp,
        )
        self.capabilities["dev"] = DevCapability(
            engine=self.engine, search=self.search, registry=self.registry,
            confirm_plan=(
                (lambda plan: confirm_fn(
                    "dev_plan",
                    {"summary": plan["summary"],
                     "files": [f["path"] for f in plan["files"]],
                     "test_command": plan["test_command"], "preflight": plan["preflight"]},
                )) if confirm_fn else None
            ),
        )

    # -- MCP (lazy: nothing is spawned unless configured) -------------------

    def mcp(self) -> list:
        if self._bridges is None:
            from tools.mcp_bridge import connect_all

            self._bridges = connect_all(self.registry) if Config.MCP_SERVERS.strip() else []
        return self._bridges

    def mcp_status(self) -> str:
        if not Config.MCP_SERVERS.strip():
            return "MCP: not configured (set OMEGA_MCP_SERVERS)"
        if self._bridges is None:
            return "MCP: configured — not connected yet, run /mcp"
        if not self._bridges:
            return "MCP: configured but no server connected"
        lines = [f"MCP: {len(self._bridges)} server(s) connected"]
        for b in self._bridges:
            lines.append(f"   {b.prefix}: {', '.join(b.registered) or 'no tools'}")
        return "\n".join(lines)

    # -- tool registry -----------------------------------------------------

    def _register_tools(self) -> None:
        self.registry.register(
            "web_search",
            "Search the web for recent information on a query and return result titles and URLs.",
            {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "search query"}},
                "required": ["query"],
            },
            self._tool_web_search,
        )
        self.registry.register(
            "open_url",
            "Open a website in the default browser, or run a web search. "
            "targets: brave, youtube, google, gpt, whatsapp, github, wikipedia, or any https:// URL. "
            "Pass query only when the user supplied a search term.",
            {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "site key or full URL"},
                    "query": {"type": "string", "description": "search query, or empty"},
                },
                "required": ["target"],
            },
            desktop.open_url_result,
        )
        self.registry.register(
            "find_file",
            "Find files on disk by name or glob (e.g. '*.py'). Searches inside the project directory "
            "only.",
            {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "file name or glob pattern"},
                    "root": {"type": "string", "description": "optional directory to search in"},
                },
                "required": ["name"],
            },
            desktop.find_file_result,
        )
        self.registry.register(
            "read_file",
            "Read a text file inside the project directory or ~/.omega.",
            {
                "type": "object",
                "properties": {"path": {"type": "string", "description": "file path to read"}},
                "required": ["path"],
            },
            self._tool_read_file,
        )
        self.registry.register(
            "tell_joke",
            "Return a random programming joke.",
            {"type": "object", "properties": {}},
            lambda: ToolResult("tell_joke", "success", desktop.tell_joke()),
        )
        self.registry.register(
            "run_command",
            "Run one allowlisted shell command (ls, git status, ps, df, ...) and return its output. "
            "Single commands only — no pipes, redirects or chaining.",
            {
                "type": "object",
                "properties": {"command": {"type": "string", "description": "the command to run"}},
                "required": ["command"],
            },
            desktop.run_command_result,
        )
        self.registry.register(
            "run_python",
            "Execute a short Python snippet in an isolated sandbox (memory/CPU/time limited, "
            "network isolation is best effort) and return stdout/stderr.",
            {
                "type": "object",
                "properties": {"code": {"type": "string", "description": "python source to run"}},
                "required": ["code"],
            },
            self._tool_run_python,
        )
        self.registry.register(
            "save_text",
            "Write a text file to an allowed path (project dir or ~/.omega).",
            {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "target file path"},
                    "content": {"type": "string", "description": "file content"},
                },
                "required": ["path", "content"],
            },
            desktop.save_text_result,
        )
        self.registry.register(
            "delete_file",
            "Delete a single file inside the project directory or ~/.omega (asks for permission first).",
            {
                "type": "object",
                "properties": {"path": {"type": "string", "description": "file path to delete"}},
                "required": ["path"],
            },
            desktop.delete_file_result,
        )
        self.registry.register(
            "launch_app",
            "Launch a desktop application on this Linux laptop.",
            {
                "type": "object",
                "properties": {"app": {"type": "string", "description": "terminal/browser/files/editor/calculator/settings"}},
                "required": ["app"],
            },
            desktop.launch_app_result,
        )

    def _tool_web_search(self, query: str) -> ToolResult:
        results = self.search.search(query)
        if not results:
            return ToolResult("web_search", "unknown", "No results or search unavailable.")
        text = "\n".join(f"{r['title']} — {r['url']}\n{r.get('snippet', '')[:400]}" for r in results)
        return ToolResult("web_search", "success", text)

    def _tool_read_file(self, path: str) -> ToolResult:
        from tools.file_io import read_file

        text, err = read_file(path)
        if err:
            return ToolResult("read_file", "failed", error=err)
        return ToolResult("read_file", "success", text or "")

    def _tool_run_python(self, code: str) -> ToolResult:
        from tools.sandbox import run_python

        r = run_python(code)
        if r.get("timed_out"):
            return ToolResult("run_python", "timed_out", error="Python execution timed out.")
        if r.get("status") in {"unavailable", "failed"}:
            return ToolResult("run_python", r["status"], error="Python execution unavailable or failed.")
        return ToolResult.process("run_python", r.get("returncode"), r.get("stdout", ""),
                                  r.get("stderr", ""), truncated=r.get("truncated", False))

    @staticmethod
    def _default_confirm(tool: str, args: dict) -> bool:
        from tools.permissions import cli_confirm

        return cli_confirm(tool, args)

    # -- RAG (lazy) --------------------------------------------------------

    def rag(self):
        if self._rag is None:
            from rag.store import RAGStore
            self._rag = RAGStore(self.engine)
        return self._rag

    # -- health / models ---------------------------------------------------

    def status(self) -> str:
        healthy = self.engine.is_healthy()
        models = self.engine.list_models()
        memory_size = len(self.memory.get_context())
        if not healthy:
            return "❌ Model service unavailable. Run /doctor.\n" + self.engine.thinking_status()
        return (
            f"✅ {self.engine.provider} online\n"
            f"   Model: {self.engine.model}\n"
            f"   {self.engine.thinking_status()}\n"
            f"   Search: {'enabled (' + self.search.backend + ')' if self.search.enabled else 'disabled'}\n"
            f"   Memory: {memory_size} messages | RAG: {'ready' if self._rag else 'not loaded'}\n"
            f"   Tools: {', '.join(self.registry.names())}\n"
            f"   {self.mcp_status()}\n"
            f"   Available models: {', '.join(models) if models else 'none pulled'}"
        )

    def switch_model(self, name: str) -> bool:
        if not name.strip():
            return False
        if name in self.engine.list_models():
            self.engine.model = name
            return True
        return False

    # -- router (A-3, A-4) ---------------------------------------------------

    def route(self, user_input: str) -> str:
        system = ROUTER["v1"]
        candidates = {name: name for name in VALID_CAPABILITIES}
        names = " ".join(sorted(VALID_CAPABILITIES))
        reply = self.engine.chat(
            system,
            f"Classify this input to one of: {names}\nInput: {user_input}",
            temperature=0.0,
        )
        token = reply.strip().lower().replace("`", "").strip()
        for alias in ROUTER_ALIASES:
            if token == alias or token.endswith(alias):
                return ROUTER_ALIASES[alias]
        if token in candidates:
            return candidates[token]
        log.warning("router returned unknown label %r; falling back to research", reply)
        return "research"

    # -- execution ----------------------------------------------------------

    def run(
        self,
        capability: str,
        task: str,
        history: list[dict] | None = None,
        on_progress: Callable[[str], None] | None = None,
        on_chunk: Callable[[str], None] | None = None,
        *,
        use_mcp: bool = False,
    ) -> object:
        from capabilities.base import Result

        cap = self.capabilities.get(capability)
        if cap is None:
            return Result(False, "", error=f"Unknown capability '{capability}'")
        # hybrid routing: per-capability model override (None = engine's model)
        cap.model = Config.route_model(capability)
        ctx = history if history is not None else self.memory.get_context()
        try:
            options = {"use_mcp": True} if capability == "jarvis" and use_mcp else {}
            result = cap.run(task, history=ctx or None, on_progress=on_progress, on_chunk=on_chunk, **options)
        except OllamaConnectionError as e:
            result = Result(False, str(e), error=str(e))
        except Exception as e:
            log.exception("capability %s crashed", capability)
            result = Result(False, f"Internal error: {e}", error=str(e))

        self.last_result = result
        if result.success and result.output:
            if getattr(result, "metadata", {}).get("local_turn"):
                self.memory.add_local_turn(task, result.metadata["memory_summary"])
                return result
            self.memory.add_user(task)
            if capability in ("dev", "jarvis"):
                # Do not persist command output or file contents from tool replies.
                self.memory.add_assistant(result.metadata.get("memory_summary", "Unverified response."))
            else:
                self.memory.add_assistant(result.output[:4000])
        return result
