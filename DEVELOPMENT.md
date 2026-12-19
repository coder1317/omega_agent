# Development Guide

## Layout
```
main.py            CLI entry (REPL, commands)
config.py          env-driven configuration
core/              engine (model transport), agent, memory, logger, project intelligence
capabilities/      chat, research, deep_research, market_analysis, code_write, code_debugger, jarvis, dev
tools/             registry (tool loop + gate), permissions, desktop, sandbox, file_io, web_search, mcp_bridge
rag/               chroma store + ingestion
tests/             pytest suite
```

## Conventions
- One engine (`core/engine.py`) owns all model traffic; typed errors (`OllamaError` family).
- Capabilities return `Result(success, output, sources, metadata, error)` — never raise through the REPL.
- All machine actions go through `ToolRegistry.execute` → permission gate → `audit.jsonl`.
- Prompts are versioned in `capabilities/prompts.py` (`PROMPTS[key][active]`).
- New features need offline tests; integration tests must not require a live model.

## Adding a capability
1. Class in `capabilities/`, extend `StreamCapability`, set `name`/`prompt_key`/temperature/max_tokens.
2. Add its prompt to `prompts.py`.
3. Register in `core/agent.py` (`self.capabilities[name] = ...`).
4. Add a slash command in `main.py` `_CAP_MAP` + banner.
5. Tests.

## The dev loop (how OMEGA changes its own codebase)
`/dev <task>` → LLM plan JSON (≤3 files + test command) → user approves → files written via gated `save_text` → `run_command` runs the test → pass required, else ≤2 diagnose-and-fix attempts → evidence or honest failure. It never bypasses the gate and never claims success without a passing test command.
