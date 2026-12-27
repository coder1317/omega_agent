# OMEGA design debt

The [audit](OMEGA_CODEBASE_AUDIT.md) owns defect evidence and severity. The [roadmap](OMEGA_DEVELOPMENT_ROADMAP.md) owns sequencing. These are consolidation opportunities.

| Area | Current duplication or disconnected code | Incremental direction |
|---|---|---|
| Routing | main.py:240-288 and core/agent.py:273-289 use separate dispatch strategies. capabilities/prompts.py:160-195 lists five classifier targets. tests/test_router.py checks aliases and wiring without exercising route(). | Preserve deterministic CLI routing. Derive optional classifier metadata from registered capabilities. |
| Transport | core/engine.py centralizes candidates but still duplicates provider header preparation across POST paths. tools/registry.py:170 calls a private transport method. | Centralize request options and add a public tool-turn method behind existing APIs. |
| Logging | core/logger.py:31-51 defines EngineLog. core/engine.py constructs one but selects the ordinary logger. | Use one logger and record stop reason, actual model and latency consistently. |
| Prompts | capabilities/base.py:46-62 reads active versions. dev.py:165,172,179 and deep_research.py:28 pin v1. The generic fallback can hide missing prompt keys. | Validate keys at startup and share version selection. |
| Formatting | Both capabilities/code_writer.py and capabilities/code_debugger.py repeat fence regex and response handling. dev.py:21,75-83 separately extracts fences. | Share detection where appropriate. Keep destructive file preparation separate from display formatting. |
| Retrieval | capabilities/base.py:33,58-62 has an inactive RAG flag. core/agent.py:41-61 wires no store into capabilities. main.py owns project, document and vault prompts. | Share bounded excerpt assembly with explicit source and privacy controls. |
| Tool contracts | Registry schemas, desktop constraints, prompt instructions and gate rules are separate. Jarvis declares a temperature and token limit but the tool path uses 0.1 and engine defaults. | Phase 2A added typed outcomes and text adapters. Continue aligning schemas and prompt instructions with executable checks. |
| Repository | Local state and experiments can enter a release through broad staging. | Review the staged tree against .gitignore and keep local settings private. |
