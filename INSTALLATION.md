# Installation

## Requirements
- Python 3.10+ (developed on 3.14)
- One model provider (see CONFIGURATION.md):
  - **Ollama** (default, local): `ollama serve && ollama pull qwen3.5:4b`
  - or any OpenAI-compatible endpoint (vLLM, llama.cpp server, OpenAI, Groq, ...)

## Setup
```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env          # optional; defaults are fine
```

Optional extras:
```bash
.venv/bin/pip install "mcp[cli]"     # MCP server bridge (/mcp)
```

## Run
```bash
.venv/bin/python main.py
```
Pick a model at startup (persisted to `.env`). Type anything to chat; `/jarvis` for machine tasks; `/dev <task>` for the engineering loop; `/project scan` to profile a codebase. See README.md for the full command table.
