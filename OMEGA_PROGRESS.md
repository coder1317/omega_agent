# OMEGA Progress Ledger

> Historical session records. For current validation, limitations and priorities see the [audit](OMEGA_CODEBASE_AUDIT.md) and [roadmap](OMEGA_DEVELOPMENT_ROADMAP.md).

Persistent progress doc per execution protocol (rule: maintain completed work, remaining work, decisions, blockers, next steps).

## Session 2026-11-13

### Completed
- Phase 0: environment inspected (OpenCode harness + ECC-equivalent skill catalog active; ponytail full mode; verified pytest, live Ollama, deps).
- Phase 1: full codebase read; audit + architecture + inventory + tech-debt + roadmap docs written.
- Baseline: `pytest` 120 passed / 10 skipped (skips = prompt-regression needing live model + OMEGA_RUN_PROMPT=1).
- P0: deleted dead `omega.py`; closed `run_command` secret-leak and sandbox-bypass holes (regression tests in `tests/test_providers.py`).
- P1: provider abstraction (`OMEGA_PROVIDER=ollama|openai`, OpenAI-compatible endpoint support) + model fallback chain (`OMEGA_FALLBACK_MODELS`), in `core/engine.py` with tests in `tests/test_engine.py`.
- P2: memory `trim()` no longer makes an LLM summarize call per dropped pair in the token loop; `list_models()` filters `None` names.
- Docs updated: README (multi-provider section), `.env.example`.

### Decisions
- Keep single-agent architecture (no multi-agent orchestrator) — matches README spec and mission's anti-complexity clause.
- Do not wire `agent.route()` into plain-text path by default (behavior change risk); listed as opt-in roadmap item.
- Voice/UI deferred to P2/P4 roadmap; this pass focuses P0/P1.

### Verified evidence
- Full offline test suite green after every change: **130 passed / 10 skipped** (baseline was 120/10; +10 new provider/security tests).
- Live smoke: `qwen3.5:0.8b` chat OK (latency ~4.4s), 21 models listed, 10 tools registered, `main` imports clean.
- Live fallback: primary model 404 → warning logged → answer still delivered by `OMEGA_FALLBACK_MODELS` model.
- `is_healthy()` no longer raises when the server is down (was: crash at startup with a traceback).

### Blockers / open items
- Prompt-regression suite not run against the live model (needs `OMEGA_RUN_PROMPT=1` and costs real tokens/time) — user opt-in.
- Sandbox network isolation remains root-only (documented limitation).

### Exact next steps
1. Voice capability (STT/TTS) — see roadmap item 1.
2. Long-term facts memory — roadmap item 2.
3. Opt-in smart routing — roadmap item 6.

## Session 2026-11-13 (2) — architecture transformation

### Completed
- Git initialized; checkpoint `b6b0a2e` (session-1 baseline).
- Target architecture doc mapping the product vision onto the existing codebase.
- **Hybrid model router**: `OMEGA_MODEL_ROUTING` (JSON, capability→model + default), plumbed engine→agent→capabilities→tool loop. Verified live.
- **Project intelligence**: `core/project.py`, `/project scan|ask`, profiles persisted under `~/.omega/projects/`, RAG-indexed. Verified live.
- **`dev` capability** (`/dev`): PLAN → approve → IMPLEMENT → TEST → VERIFY → REPORT, all writes/tests gated + audited. Verified live E2E (real pytest evidence, `verified: True`).
- Honesty fix: strict test-evidence markers — a live false-positive "success" was caught and eliminated.
- `python3 -m pytest` allowed in run_command (venv PATH workaround); dev-plan prompt hardened against test rewrites and unrequested files.
- Handover docs: CHANGELOG, INSTALLATION, SECURITY, CONFIGURATION, TESTING, DEVELOPMENT + README updates.

### Verified evidence
- Test suite: **144 passed / 10 skipped** (baseline this session: 130).
- Live: project scan (58 files, entry `main.py`, `pytest tests` detected), routing (code_write→qwen3.5:0.8b, chat→qwen3.5:4b), dev loop E2E success AND two honest-failure runs (model put file in `src/`; model overwrote tests → reported "Tests still failing after 2 attempt(s)" with real pytest output).

### Blockers / open items
- Live dev-loop success is model-dependent: qwen3.5:4b needed a precise task statement; smaller/weaker models may exhaust the 2 fix attempts. Honest reporting is the safety net.
- Prompt-regression suite still not run against a live model (opt-in, `OMEGA_RUN_PROMPT=1`).

### Exact next steps
1. Voice capability (roadmap 1) — the last major P2 pillar.
2. Multi-step task tracking for dev/jarvis work (roadmap 5 follow-up).
3. Opt-in smart routing (roadmap 6).
