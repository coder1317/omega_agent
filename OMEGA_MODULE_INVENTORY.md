# OMEGA module inventory

v0.3.0 source map. See [architecture](OMEGA_ARCHITECTURE.md) for call paths and [testing](TESTING.md) for test groups.

| Location | Responsibility |
|---|---|
| main.py, config.py | REPL, local command handlers, model selection, dotenv settings and data paths |
| core/doctor.py, benchmark.py | Read-only diagnostic report and optional loopback inference benchmark |
| core/agent.py | Capability dispatch, tool registration, history, optional classifier and lazy services |
| core/engine.py, core/logger.py | Provider requests, streaming, embeddings, tool decoding, errors and logging |
| core/memory.py | Rolling history, summary, disk sanitization and persistence |
| core/project.py, core/vault.py, core/vault_notes.py | Project profiles, scoped Markdown retrieval and explicit workspace setup |
| core/commands.py, core/response.py | Deterministic routing, reasoning filters and response metrics |
| capabilities/base.py, streamcap.py, prompts.py | Result contract, stream collection, grounding and prompt templates |
| capabilities/chat.py, research.py, deep_research.py, market_analysis.py | Conversation, web-assisted answers, multi-pass reports and market analysis |
| capabilities/code_writer.py, code_debugger.py | Generate and inspect code as text |
| capabilities/jarvis.py, dev.py | Tool loop entry and approved development workflow |
| tools/registry.py, permissions.py, result.py, verification.py | Registration, schema filtering, text-call recovery, structured execution, approvals, audit decisions and scoped pytest evidence |
| tools/desktop.py, browser.py, edits.py, file_io.py, sandbox.py | Desktop actions, browser dispatch, reviewed edits, recovery, file access and subprocesses |
| tools/web_search.py, mcp_bridge.py | Search, page extraction and explicit stdio MCP integration |
| rag/ingest.py, store.py | Chunking, retrieval formatting and persistent vector store |
| conftest.py, pytest.ini, tests/ | Import path, collection, markers and 20 test modules |

Five empty __init__.py package markers complete the 63 Python files. No application entry point named omega.py remains.
