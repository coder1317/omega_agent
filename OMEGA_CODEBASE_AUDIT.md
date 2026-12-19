# OMEGA Codebase Audit

Date: 2026-11-13 · Evidence: full source read (2,443 src LOC, 1,418 test LOC), test run, live Ollama check.

## Verification results

- `.venv/bin/pytest` → **120 passed, 10 skipped** (skips are prompt-regression tests that require `OMEGA_RUN_PROMPT=1` and a live model).
- Ollama server at `http://localhost:11434` → **UP**, 21 models pulled (incl. cloud-routed `beam:cloud`, `gemma4:cloud`, `gpt-oss:20b-cloud`).
- Current `.env` model `beam:cloud` exists in the model list → startup model selection is valid.
- Deps installed and consistent with `requirements.txt` (chromadb 1.5.9, ddgs 9.16.1, mcp 2.3.0, trafilatura 2.3.1).

## System state

The repository contains **two generations of the same product**:

| Generation | Entry point | Size | Status |
|---|---|---|---|
| v1 monolith | `omega.py` | 333 LOC | **Dead code.** Self-contained duplicate of Config/Engine/capabilities/CLI. Zero imports anywhere in the repo (verified by grep). No test coverage. |
| v3 (current) | `main.py` → `core/`, `capabilities/`, `tools/`, `rag/` | ~2,100 LOC | Working, tested, documented in README. |

## Findings (ranked)

### P0 — must fix

1. **`omega.py` is dead duplicate code.** Not imported by anything; drifts from the real engine (e.g. its own `OllamaEngine` with error strings as return values instead of typed errors). Confuses onboarding, inflates the repo. *Action: delete.*
2. **`run_command` allowlist leaks secrets / bypasses the sandbox** (`tools/desktop.py`):
   - `env` and `printenv` are allowlisted → dump all environment variables (API keys, tokens) straight into model context and possibly into model output.
   - `python3 -c '...'` is allowlisted → runs **arbitrary code outside the sandbox** (no rlimits, no network blocking, no temp dir). This contradicts the README's "run_python never executes model output in-process" security model, because the model can just call `run_command` with `python3 -c`.
   - *Action: remove `env`/`printenv` from `SAFE_COMMANDS`; refuse `python3` in `run_command` and route code execution to the sandbox (`run_python`).*

### P1 — architecture gaps (mission-critical)

3. **Single-provider engine.** `core/engine.py` speaks only the Ollama chat API. The mission requires a model abstraction (local Ollama + cloud + OpenAI-compatible APIs) with configurable routing and automatic provider fallback. Nothing exists for a second provider today.
4. **No fallback chain.** If the selected model is unavailable (unpulled, server overloaded), the task fails; there is no "try next model" behavior.
5. **`agent.route()` is dead in production.** The LLM intent-classification router exists and is tested, but `main.py` never calls it — plain text is hardcoded to `chat` (normal mode) / `jarvis` (jarvis mode). Intent classification is a mission pillar; it must either be wired in or removed.

### P2 — smaller bugs / debt

6. `core/memory.py` `trim()`: the token-budget `while` loop calls `_summarize()` — a **blocking LLM call** — per dropped pair, and inserts the summary at index 0 each time. With a small `MAX_TOKENS` this can fire several sequential LLM calls and effectively shrink history to nothing. Also `removed + self.messages[:0]` — `[:0]` is always empty (dead expression).
7. `engine.list_models()` can return `None` entries when a model record lacks `name` (unfiltered `m.get("name")`).
8. `main.py:_run_task` — `if result.output: if on_chunk is None:` — unreachable branch (CLI always passes `on_chunk`); Markdown render path dead. Harmless but misleading.
9. `capabilities/jarvis.py` wraps everything in `except Exception → _fail(str(e))` — converts crashes into terse one-liners; stack traces only via logger. Acceptable, but error detail is lost for the user.
10. `run_tool_loop` calls `engine._request()` (private API) across the module boundary.

### What is already solid (do not touch)

- Typed error hierarchy + retry/backoff + streaming thinking-tag filter in `core/engine.py` (well-engineered).
- Permission tiers with unknown-tools-always-confirm default, danger-pattern refusal, append-only `audit.jsonl` — good security posture.
- Sandboxed Python execution (subprocess + rlimits + best-effort `unshare`), path-traversal-guarded file I/O.
- Prompt versioning (`PROMPTS[key][active]`), prompt-regression test hook, 12 test files, offline test suite that runs in <7 s.
- Lazy loading everywhere: RAG, chromadb, MCP servers — CLI starts fast.
