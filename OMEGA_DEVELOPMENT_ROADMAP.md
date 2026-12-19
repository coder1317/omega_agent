# OMEGA Development Roadmap

Priority order per mission: P0 stability/security → P1 core architecture → P2 tools/memory/voice/OS → P3 dev workflows → P4 UI/polish.

## Done (this pass)

- [x] **P0** Delete dead `omega.py` v1 monolith.
- [x] **P0** Close `run_command` holes: remove `env`/`printenv`; refuse `python3` outside the sandbox.
- [x] **P1** Model abstraction: OpenAI-compatible provider (cloud/local) alongside Ollama, env-selected.
- [x] **P1** Automatic fallback chain across models (`OMEGA_FALLBACK_MODELS`).
- [x] **P2** Memory trim() token-loop no longer fires LLM summarize calls per dropped pair.
- [x] Docs: audit, architecture, inventory, tech debt, roadmap, progress; README + `.env.example` updated.

## Next (P2 — assistant depth)

1. **Voice I/O**: STT (whisper.cpp / faster-whisper, local) + TTS (Piper) behind a `voice` capability; wake-word (openWakeWord) optional. Start with push-to-talk in the CLI before wake-word.
2. **Long-term memory**: facts store beyond RAG — user preferences and durable facts extracted post-turn, stored in `~/.omega/memory.jsonl`, injected into system prompts with a recall budget.
3. **Reminders/scheduling**: local cron-style task list in `~/.omega` checked on startup; no cloud dependency.
4. **Sandbox hardening**: bubblewrap/seccomp profile when not root; per-tool network policy.

## In progress (P3 — engineering workflows)

5. ~~**Developer capability**: repo-scan → plan → patch → run-tests → report loop~~ → **done this pass** as the `dev` capability (`/dev`): plan → approve → implement → test → verify with evidence. Next iteration: multi-step task tracking (`~/.omega/tasks.json`), git-aware diffs shown before approval, patch-format writes for partial edits.
6. **Wire `agent.route()`** behind `OMEGA_SMART_ROUTE=1` for plain-text inputs in normal mode (keeps chat default).
7. ~~Project intelligence~~ → **done this pass** (`/project scan|ask`). Next: diff-aware rescan (only changed files), cross-project search.

## Later (P4 — experience)

8. **Local web UI** (FastAPI + single-page): streaming chat, tool-activity feed, audit viewer, model switcher, permission toggles.
9. **Startup time**: pre-warm model in background thread while banner shows.
10. **Metrics**: token/latency counters surfaced in `/status`.

## Explicit non-goals

- No multi-agent orchestrator (single agent with capabilities stays).
- No cloud-only features; everything must degrade gracefully offline.
- No self-modification of security config without explicit user approval.
