# OMEGA Target Architecture (v3 → v4)

Maps the product vision onto the existing Python codebase. Principle: evolve, don't rewrite. Nothing here requires a second language, framework, or process model.

## Vision → implementation map

| Vision layer | Current implementation | Delta this phase |
|---|---|---|
| Voice interface | — | Roadmap (STT/TTS capability, P2) |
| Visual interface | `main.py` rich CLI | Roadmap (web UI, P4) |
| Central intelligence engine | `core/agent.py` (routing, context) + `capabilities/*` | **Model routing by capability** (hybrid inference) |
| Multi-agent orchestration | Single agent + 7 capability classes | **`dev` capability** = the engineering loop (dev/arch/QA/DevOps roles as stages, not processes) |
| Model layer | `core/engine.py`: Ollama + OpenAI-compatible + fallback chain | **Capability→model routing table** (local for light tasks, cloud for heavy) |
| Memory layer | `core/memory.py` (conversation) + `rag/` (knowledge) | **Project intelligence**: persistent per-project profiles + `/project` commands |
| Tool layer | `tools/registry.py` + permission gate + MCP bridge | unchanged (solid) |
| Execution layer | `tools/desktop.py`, `sandbox.py`, `file_io.py` | + `pytest` in command allowlist |

## Design decisions

1. **"Multi-agent" = multi-capability, not multi-process.** The existing single-agent architecture already satisfies "clearly defined responsibilities, controlled delegation, task tracking, failure handling" — each capability is a role with its own prompt, temperature, and tool set. Spawning 10 separate agents would add complexity the mission explicitly says to avoid. The `dev` capability stages plan→implement→test→verify inside one controlled loop with user-approved writes.
2. **Hybrid routing is a table, not a framework.** `OMEGA_MODEL_ROUTING` maps capability names to models (`code_write → strong model`, `chat → fast local`). Defaults to the startup model. Fallback chain still applies.
3. **Project intelligence is files, not a database.** A per-project profile (JSON + markdown summary) under `~/.omega/projects/`, optionally indexed into the existing RAG store. Understandable, editable, disposable.
4. **The dev loop reports evidence or fails.** A change is only "complete" if the configured test command exits 0. Test failures feed back for ≤2 fix attempts, then are reported honestly.
