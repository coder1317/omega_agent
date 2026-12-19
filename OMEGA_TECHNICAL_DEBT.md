# OMEGA Technical Debt Register

| ID | Severity | Area | Debt | Disposition |
|---|---|---|---|---|
| TD-1 | P0 | security | `run_command` allowlist: `env`/`printenv` dump secrets; `python3 -c` runs arbitrary code outside the sandbox | **Fixed this pass** — removed from allowlist; python3 routed to sandbox |
| TD-2 | P0 | hygiene | `omega.py` v1 monolith duplicate, zero imports | **Fixed this pass** — deleted |
| TD-3 | P1 | architecture | Ollama-only engine; no provider abstraction | **Fixed this pass** — provider layer + fallback chain |
| TD-4 | P1 | routing | `agent.route()` implemented+tested but never called | Deferred (design decision: plain-text default stays chat/jarvis; wire router in normal mode as opt-in) |
| TD-5 | P2 | memory | `trim()` while-loop calls LLM summarize per dropped pair; can shrink history pathologically; `messages[:0]` dead expression | **Fixed this pass** — drop without summarize in token loop |
| TD-6 | P2 | engine | `list_models()` can yield `None` names | **Fixed this pass** |
| TD-7 | P3 | UX | `/help` in banner text but not implemented as a command | Deferred |
| TD-8 | P3 | main | `_run_task` dead `on_chunk is None` Markdown branch | Left (harmless; would render only for non-stream callers) |
| TD-9 | P3 | rag | docstring claims PDF ingest; `_EXTS` lacks `.pdf` | Deferred (needs pdf text extractor dep) |
| TD-10 | P3 | registry | `run_tool_loop` uses private `engine._request` | Deferred (acceptable intra-package) |
| TD-11 | P2 | mcp | MCP bridges never disconnected on `/exit`; daemon threads die with process | Deferred (daemon threads make it benign locally) |
| TD-12 | P4 | voice | No STT/TTS/wake-word despite "Jarvis" branding | Roadmap |
| TD-13 | P4 | ui | CLI-only interface | Roadmap (web UI / TUI) |
| TD-14 | P4 | memory | No long-term semantic memory beyond RAG; no user preferences store | Roadmap |

Known limitations to disclose (not bugs):
- Sandbox network isolation only enforced when running as root (`unshare -rn`); otherwise proxy-blocking is best-effort.
- Sandbox write footprint is the temp dir; reads of the machine are not blocked by rlimits.
- Prompt-regression tests need a live model (`OMEGA_RUN_PROMPT=1`).
