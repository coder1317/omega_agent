"""
MCP bridge — connect external MCP servers (Serena, Playwright, ...) to Omega.

Each configured server is spawned once over stdio and kept alive on a
background event loop so stateful servers (Serena's project context)
survive between calls. Every remote tool is registered into the local
ToolRegistry under a "<server>_<tool>" name, which means it flows through
the same permission gate and audit log as the built-in tools.

Servers are optional: if one fails to start, it is skipped with a warning
and the agent keeps working with its local tools.
"""

import asyncio
import json
import re
import threading
from typing import Any

from config import Config
from core.logger import get_logger
from tools.registry import ToolRegistry
from tools.result import ToolResult

log = get_logger("mcp")


def parse_servers(raw: str | None = None) -> list[list[str]]:
    """Parse OMEGA_MCP_SERVERS (JSON, e.g. [["uvx","serena-agent"], ...])."""
    text = (raw if raw is not None else Config.MCP_SERVERS).strip()
    if not text:
        return []
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        log.warning("OMEGA_MCP_SERVERS is not valid JSON: %s", e)
        return []
    return [[str(a) for a in cmd] for cmd in data if cmd]


def _schema_from_input(schema: Any) -> dict:
    if isinstance(schema, dict) and schema:
        return schema
    return {"type": "object", "properties": {}}


class MCPBridge:
    """Sync facade over one MCP server process."""

    def __init__(
        self,
        command: list[str],
        registry: ToolRegistry,
        call_timeout: float = 60.0,
        env: dict | None = None,
    ):
        self.command = list(command)
        self.registry = registry
        # prefix from the server name (argv[1]) so two "uvx ..." servers don't collide
        stem = (command[1] if len(command) > 1 else command[0]) if command else "mcp"
        stem = stem.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        self.prefix = re.sub(r"[^A-Za-z0-9]+", "_", stem).strip("_") or "mcp"
        self.call_timeout = call_timeout
        self.env = env
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._session = None
        self._ctx = None
        self._stdio = None
        self._ready = threading.Event()
        self._connected = False
        self.registered: list[str] = []

    # -- lifecycle ---------------------------------------------------------

    def connect(self, timeout: float = 45.0) -> int:
        """Start the server and register its tools. Returns tool count."""
        if not self.command:
            return 0
        self._thread = threading.Thread(target=self._serve, name=f"mcp-{self.prefix}", daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout):
            log.warning("MCP server %r did not become ready in %ss", self.prefix, timeout)
            return 0
        return len(self.registered)

    def _serve(self) -> None:
        try:
            asyncio.run(self._run())
        except Exception as e:
            log.warning("MCP server %r exited: %s", self.prefix, type(e).__name__)
            self._ready.set()

    async def _run(self) -> None:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        self._loop = asyncio.get_running_loop()
        params = StdioServerParameters(command=self.command[0], args=self.command[1:], env=self.env)
        try:
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    self._session = session
                    self._connected = True
                    result = await session.list_tools()
                    for tool in result.tools:
                        self._register_tool(tool)
                    log.info("MCP %r connected with %d tools", self.prefix, len(self.registered))
                    self._ready.set()
                    await self._keep_alive()
        except Exception as e:
            log.warning("MCP %r failed to start: %s", self.prefix, type(e).__name__)
            self._connected = False
            self._ready.set()

    async def _keep_alive(self) -> None:
        """Hold the session open until disconnect() shuts the loop down."""
        while self._connected:
            await asyncio.sleep(0.25)

    # -- registration ------------------------------------------------------

    def _register_tool(self, tool: Any) -> None:
        name = f"{self.prefix}_{tool.name}"
        # SDK ≥2 uses input_schema (snake_case), older used inputSchema
        raw = getattr(tool, "input_schema", None) or getattr(tool, "inputSchema", None)
        schema = _schema_from_input(raw)
        description = (getattr(tool, "description", "") or "")[:500]

        def _call(**kwargs) -> ToolResult:
            return self.call_result(name, kwargs)

        self.registry.register(name, description or f"MCP tool {tool.name}", schema, _call)
        self.registered.append(name)

    # -- invocation --------------------------------------------------------

    def call(self, qualified_name: str, arguments: dict) -> str:
        return self.call_result(qualified_name, arguments).render()

    def call_result(self, qualified_name: str, arguments: dict) -> ToolResult:
        if self._loop is None or not self._connected:
            return ToolResult(qualified_name, "unavailable", error="ERROR: MCP server is not connected")
        local_name = qualified_name
        if local_name.startswith(self.prefix + "_"):
            local_name = local_name[len(self.prefix) + 1:]
        fut = asyncio.run_coroutine_threadsafe(
            self._session.call_tool(local_name, arguments or {}), self._loop
        )
        try:
            result = fut.result(timeout=self.call_timeout)
        except Exception as e:
            fut.cancel()
            status = "timed_out" if isinstance(e, TimeoutError) else "failed"
            return ToolResult(qualified_name, status, error=f"ERROR: MCP call {status}")
        failed = getattr(result, "isError", False) or getattr(result, "is_error", False)
        return ToolResult(qualified_name, "failed" if failed else "success", _render_tool_result(result))

    def disconnect(self) -> None:
        if not self._connected:
            return
        self._connected = False
        if self._thread is not None:
            self._thread.join(timeout=5)


def _render_tool_result(result: Any) -> str:
    """Flatten an MCP CallToolResult into text for the model."""
    chunks: list[str] = []
    for block in getattr(result, "content", None) or []:
        text = getattr(block, "text", None)
        if text:
            chunks.append(text)
    if not chunks and getattr(result, "structuredContent", None) is not None:
        chunks.append(json.dumps(result.structuredContent, default=str))
    text = "\n".join(chunks).strip()
    if getattr(result, "isError", False):
        return f"ERROR: {text or 'tool returned an error'}"
    return text or "(tool returned no content)"


def connect_all(registry: ToolRegistry) -> list[MCPBridge]:
    """Connect every server listed in config. Returns the bridges that worked."""
    bridges: list[MCPBridge] = []
    for argv in parse_servers():
        if not argv:
            continue
        bridge = MCPBridge(argv, registry)
        count = bridge.connect(timeout=float(Config.MCP_CONNECT_TIMEOUT))
        if count:
            bridges.append(bridge)
        else:
            log.warning("skipping MCP server (0 tools)")
    return bridges
