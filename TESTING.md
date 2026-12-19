# Testing

```bash
.venv/bin/pytest                                     # offline suite (no model needed) — 144 tests
OMEGA_RUN_PROMPT=1 .venv/bin/pytest tests/test_prompt_regression.py   # against the live model
```

Test layout:
- `tests/test_engine.py` — transport: retry, timeouts, streaming, typed errors, provider payload shapes
- `tests/test_providers.py` — fallback chain, OpenAI-compatible provider, is_healthy stability, command-allowlist regressions
- `tests/test_dev.py` — hybrid routing, project profiles, dev loop (success, retry, honest failure, rejection)
- `tests/test_jarvis.py` — permission tiers, gate, audit log, desktop tools
- `tests/test_capabilities.py`, `test_router.py`, `test_memory.py`, `test_modes.py`, `test_mcp_bridge.py`, `test_rag_ingest.py`, `test_tool_call_fallback.py` — the rest

Live E2E verification log (2026-11-13): startup health, real chat, model fallback (404→fallback), project scan/persist/reload, hybrid routing, and a full `/dev` loop producing `verified: True` with real pytest evidence. See OMEGA_PROGRESS.md.
