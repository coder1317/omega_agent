# OMEGA Module Inventory

| Path | LOC | Role | Status | Notes |
|---|---|---|---|---|
| `main.py` | 334 | CLI entry, REPL, command dispatch, model selector | ✅ live | `/help` advertised in banner but unimplemented |
| `config.py` | 103 | Env-driven config | ✅ live | |
| `omega.py` | 333 | v1 monolith duplicate | ☠️ dead | zero imports; remove |
| `core/agent.py` | 306 | OmegaAgent: wiring, tools registration, router, run() | ✅ live | `route()` never called from CLI |
| `core/engine.py` | 299 | Ollama transport: chat/stream/retry/health/embed/tool_response | ✅ live | Ollama-only |
| `core/memory.py` | 124 | Bounded persisted memory + summarization | ✅ live | trim() summarize-loop debt |
| `core/logger.py` | 50 | Structured logging | ✅ live | `EngineLog.request/response` defined but unused |
| `capabilities/base.py` | 68 | Result + BaseCapability + grounding helpers | ✅ live | |
| `capabilities/streamcap.py` | 53 | Streaming chat helper + search note | ✅ live | |
| `capabilities/prompts.py` | 152 | Versioned prompts + router few-shot | ✅ live | |
| `capabilities/chat.py` | 24 | Chat capability | ✅ live | |
| `capabilities/research.py` | 25 | Research capability | ✅ live | |
| `capabilities/deep_research.py` | 109 | Multi-pass deep research | ✅ live | sub-question relevance check included |
| `capabilities/market_analysis.py` | 29 | Market analysis | ✅ live | |
| `capabilities/code_writer.py` | 35 | Code writing + code-block sanity check | ✅ live | |
| `capabilities/code_debugger.py` | 30 | Code debugging | ✅ live | |
| `capabilities/jarvis.py` | 68 | Tool-loop executor for machine tasks | ✅ live | broad exception catch |
| `tools/registry.py` | 191 | ToolRegistry + run_tool_loop (≤5 iters) + text-call recovery | ✅ live | uses engine._request (private) |
| `tools/permissions.py` | 154 | Tiers, danger patterns, audit.jsonl, gate | ✅ live | |
| `tools/desktop.py` | 207 | Desktop tools | ✅ live | `env`/`printenv`/`python3 -c` allowlist holes (P0) |
| `tools/sandbox.py` | 102 | Subprocess sandbox (rlimits, unshare) | ✅ live | unshare needs root |
| `tools/file_io.py` | 60 | Path-allowlist I/O, save_report | ✅ live | |
| `tools/web_search.py` | 114 | DDG + trafilatura grounding with budgets | ✅ live | |
| `tools/mcp_bridge.py` | 189 | stdio MCP client, background loop, registration | ✅ live | `MCPBridge.disconnect` never called from CLI |
| `rag/store.py` | 86 | ChromaDB + Ollama embeddings | ✅ live | |
| `rag/ingest.py` | 85 | Chunking + retrieval context | ✅ live | `.pdf` advertised in docstring but not in `_EXTS` |
| `tests/` (12 files) | 1418 | Unit/integration/prompt-regression | ✅ green | 120 pass / 10 skip (need live model flag) |

Test files: `test_capabilities, test_engine, test_jarvis, test_mcp_bridge, test_memory, test_modes, test_prompt_regression, test_rag_ingest, test_router, test_tool_call_fallback, test_tools`.
