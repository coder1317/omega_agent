import sys
import textwrap

from tools.mcp_bridge import MCPBridge, _render_tool_result, parse_servers
from tools.registry import ToolRegistry

SERVER_SRC = textwrap.dedent(
    """
    from mcp.server.mcpserver import MCPServer

    mcp = MCPServer(name="tiny")

    @mcp.tool()
    def add(a: int, b: int) -> int:
        \"\"\"Add two numbers.\"\"\"
        return a + b

    @mcp.tool()
    def boom() -> str:
        \"\"\"Always fails.\"\"\"
        raise ValueError("kaboom")

    if __name__ == "__main__":
        mcp.run(transport="stdio")
    """
)


def test_parse_servers_json():
    out = parse_servers('[["uvx","serena","start-mcp-server","--context","ide"]]')
    assert out == [["uvx", "serena", "start-mcp-server", "--context", "ide"]]


def test_parse_servers_rejects_non_json():
    assert parse_servers("npx -y @playwright/mcp@latest ;; uvx mcp-server-git") == []


def test_parse_servers_empty():
    assert parse_servers("") == []
    assert parse_servers("   ") == []


def test_parse_servers_invalid_json_is_safe():
    assert parse_servers('[["unclosed")') == []


def test_render_tool_result_text():
    class Block:
        text = "hello from tool"

    class Result:
        content = [Block()]
        isError = False
        structuredContent = None

    assert _render_tool_result(Result()) == "hello from tool"


def test_render_tool_result_error_flag():
    class Block:
        text = "nope"

    class Result:
        content = [Block()]
        isError = True
        structuredContent = None

    assert _render_tool_result(Result()).startswith("ERROR:")


def test_render_tool_result_empty():
    class Result:
        content = []
        isError = False
        structuredContent = None

    assert "no content" in _render_tool_result(Result())


def test_mcp_roundtrip_registers_and_calls(tmp_path):
    script = tmp_path / "tiny_server.py"
    script.write_text(SERVER_SRC)

    reg = ToolRegistry()
    reg.set_gate(lambda t, a: (True, "auto"))
    bridge = MCPBridge([sys.executable, str(script)], reg)
    try:
        count = bridge.connect(timeout=40)
        assert count >= 2, f"expected tools, got {count}"
        assert "tiny_server_add" in reg.names()

        out = reg.execute("tiny_server_add", {"a": 2, "b": 3})
        assert out.strip() == "5"
    finally:
        bridge.disconnect()


def test_mcp_call_on_dead_server_is_safe():
    reg = ToolRegistry()
    bridge = MCPBridge(["definitely-not-a-real-binary-xyz"], reg)
    bridge.connect(timeout=3)
    out = bridge.call(f"{bridge.prefix}_anything", {})
    assert out.startswith("ERROR:")
