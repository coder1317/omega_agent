# OMEGA Architecture

## Shape

Single-agent, multi-capability CLI agent for a local Linux laptop. One agent object (`OmegaAgent`) owns one transport (`OllamaEngine`), one bounded memory, one tool registry with a permission gate, and seven capability classes. No multi-agent orchestration — capabilities are plain classes, not agents (a deliberate simplicity choice that matches the mission's "avoid unnecessary multi-agent complexity").

## Startup path

```
main.py:main()
  ├─ OmegaAgent(model=Config.MODEL)          # engine, memory, search, registry, tools, gate
  ├─ engine.is_healthy()                     # GET /api/tags — hard exit if Ollama down
  ├─ _pick_model(agent)                      # interactive selector; persists OMEGA_MODEL to .env
  ├─ agent.memory.load()                     # history.json (secret-sanitized)
  └─ REPL loop → mode / slash-command dispatch → agent.run(capability, task)
```

## Request flow (e.g. plain text in jarvis mode)

```
REPL → agent.run("jarvis", task, on_chunk=stream)
  ├─ memory.get_context()                        # bounded rolling history
  ├─ JarvisCapability.run()
  │   ├─ mcp() lazy-connect (only if OMEGA_MCP_SERVERS set)
  │   ├─ WebSearch.ground()                      # DDG search + trafilatura extract, budget-capped
  │   └─ run_tool_loop(engine, system, msg, registry, ≤5 iters)
  │        ├─ engine._request(messages, tools=schemas)   # model call w/ retry+backoff
  │        ├─ tool_response() → tool_calls (or text-call recovery regex)
  │        ├─ registry.execute(name, args)
  │        │    ├─ schema filter (small-model arg echo tolerated)
  │        │    ├─ gate(name, args)  → classify tier → audit.jsonl → confirm prompt
  │        │    └─ fn(**args)        → truncated result string
  │        └─ append assistant/tool messages, iterate
  └─ Result{success, output, sources, metadata} → memory.add_user/add_assistant → REPL streams
```

## Capabilities

| Capability | Purpose | Streams | Web-grounded |
|---|---|---|---|
| chat | default conversation | yes | no |
| research | single-pass Q&A | yes | yes |
| deep_research | sub-questions → passes → synthesized report | yes | yes |
| market_analysis | SWOT/competitor structure | yes | yes |
| code_write | production code generation | yes | no |
| code_debugger | bug diagnosis/fix | yes | no |
| jarvis | tool loop against the machine | text-after-loop | yes |

## Tools & permission model

- `ToolRegistry`: name → {description, JSON schema, fn}; executes via the gate; truncates results to `TOOL_RESULT_MAX_CHARS`.
- Gate (`tools/permissions.py`): `auto` tier runs silently if `OMEGA_AUTO_EXECUTE=1`; `confirm` tier prompts `Allow? [y/N]`; **unknown tools always land in confirm**; explicit confirm entry beats auto. Every decision → `~/.omega/audit.jsonl` (timestamp, tool, redacted args, decision).
- Dangerous shell patterns (sudo, rm -rf, mkfs, dd, fork bomb, curl|sh…) refused before the gate.
- Built-in tools: `web_search, open_url, find_file, read_file, tell_joke, run_python` (auto) · `run_command, launch_app, save_text, delete_file` (confirm).
- MCP bridge: stdio MCP servers registered as `<server>_<tool>` in the same registry → same gate + audit.

## Memory

- `MemoryManager`: rolling buffer (`MAX_HISTORY`), persisted to `~/.omega/history.json` each turn with regex secret-scrubbing, LLM auto-summarization of overflow, token budget.
- RAG: `RAGStore` (ChromaDB + Ollama `nomic-embed-text`) over `~/.omega/chroma`; ingest `.md/.txt/.rst` with 800/150 chunking; `/rag query` retrieval-context injection.

## Configuration

Everything is env-driven via `config.py` (`OMEGA_*` vars, see `.env.example`). Data dir default `~/.omega` (history.json, audit.jsonl, reports/, chroma/).
