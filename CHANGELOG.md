# Changelog

## v0.3.0 — Local-First Assistant Foundation

- Default to local Hermes 3 with configurable context, threads, concurrency and model residency. Add session thinking controls for supported models, diagnostics and optional benchmarks.
- Route common JARVIS requests without inference. Preserve permission decisions, bounded results, exit codes and denial status across tool calls.
- Preflight approved pytest targets, scope test evidence and distinguish generated drafts from verified checks.
- Isolate new projects, preview edits, require approval and keep recovery copies for replaced files.
- Discover existing Obsidian vaults, create missing starter notes on request and answer from the dedicated OMEGA Memory workspace through local Ollama.
- Validate with 345 passing tests and 10 optional live skips. See [security boundaries](SECURITY.md) before enabling automation.

### Earlier development history

> Historical session records. For current validation, limitations and priorities see the [audit](OMEGA_CODEBASE_AUDIT.md) and [roadmap](OMEGA_DEVELOPMENT_ROADMAP.md).

## 2026-11-13 — Session 2 (architecture transformation)

- **Hybrid model routing** (`OMEGA_MODEL_ROUTING`, JSON): per-capability model selection — light local models for chat/research, strong/cloud models for code and engineering. Default key supported; unlisted capabilities use the startup model. Verified live.
- **Persistent project intelligence**: `core/project.py` + `/project scan [path]`, `/project ask <q>`, bare `/project`. Builds a per-project profile (languages, entry points, key files, suggested test command) stored under `~/.omega/projects/<slug>/` as `profile.json` + `summary.md`, auto-indexed into RAG. Verified live on this repo.
- **`dev` capability — the controlled engineering loop**: PLAN → approve → IMPLEMENT → TEST → VERIFY → REPORT (`/dev <task>`). Every write/test goes through the permission gate + audit log. Completion requires a passing test command; failures feed back for ≤2 attempts and are reported honestly. Verified live end-to-end (implemented + tested a real change with `verified: True`).
- **Honesty fix caught live**: success no longer claimed when the test tool reports "not installed"/no-output/timeout — strict failure markers (`_tests_passed`). A false-positive "success" was caught and fixed during live testing.
- `run_command` now allows `python3 -m pytest` (venv PATH workaround); arbitrary `python3` remains refused.
- Dev-plan prompt hardened: never modify/weaken existing tests, no unrequested files.
- Tests: 130 → **144 passed** (10 skipped prompt-regression as before). New: `tests/test_dev.py` (routing, project, dev loop incl. honest-failure and rejection paths).

## 2026-11-13 — Session 1 (audit + P0/P1)

- Deleted dead v1 monolith `omega.py`.
- Security: removed `env`/`printenv` and `python3 -c` from the command allowlist (secret dump / sandbox bypass).
- Stability: `is_healthy()` no longer crashes when the model server is down.
- Model provider abstraction: `OMEGA_PROVIDER=ollama|openai` (any OpenAI-compatible API) + `OMEGA_FALLBACK_MODELS` chain. Verified live (404 → fallback delivered the answer).
- Memory trim no longer fires an LLM summarize call per dropped pair.
- Audit/architecture/inventory/tech-debt/roadmap docs; target architecture doc.
