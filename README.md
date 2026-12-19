# OMEGA AGENT

OMEGA is a single-agent, multi-capability AI assistant for your machine. One
agent owns the engine, shared memory, and every skill — no multi-agent
orchestration. It runs on a pluggable model provider — local **Ollama** or any
**OpenAI-compatible API** (vLLM, llama.cpp server, OpenAI, Groq, ...) — with
hybrid per-capability model routing and automatic fallback when a model is
unavailable.

**Capabilities:** Research · Deep Research · Market Analysis · Code Writing ·
Code Debugging, plus web-grounded chat, a tool-calling loop, sandboxed code
execution, safe file I/O, and a local RAG knowledge base (ChromaDB).

**JARVIS** drives real tools on your machine (open sites, find files,
allowlisted commands, sandboxed Python, launch apps) behind a tiered permission
model with an append-only audit log, and bridges to external MCP servers
(Serena, Playwright, ...). OMEGA also answers questions from your Obsidian
vault (`/vault`), runs a controlled `/dev` engineering loop (plan → approve →
implement → test → verify), and builds persistent per-project intelligence
with `/project`.

## Requirements

- Python 3.10+ and **one model provider**:
  - local Ollama: `ollama serve && ollama pull qwen3.5:4b`, or
  - any OpenAI-compatible endpoint (set `OMEGA_PROVIDER=openai` + `OMEGA_OPENAI_BASE_URL`).

## Model providers

```bash
# Local (default)
OMEGA_PROVIDER=ollama
OMEGA_OLLAMA_URL=http://localhost:11434

# OpenAI-compatible (vLLM / llama.cpp server / OpenAI / Groq / ...)
OMEGA_PROVIDER=openai
OMEGA_OPENAI_BASE_URL=http://localhost:8080/v1
OMEGA_OPENAI_API_KEY=sk-...        # optional for local servers
```

The tool-calling loop, streaming, RAG embeddings, and the model selector work
with both providers. Add `OMEGA_FALLBACK_MODELS=a,b` to try other models in
order when the primary one is unavailable (not pulled, server overloaded, or
unreachable) — verified live: primary failure logs a warning and the answer
still arrives from the fallback.

## Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env            # optional; defaults are fine
```

## Usage

```bash
.venv/bin/python main.py
```

On startup you pick a model from the numbered list (your choice is saved to
`.env`). Commands:

| Command | Action |
|---|---|
| `/research <q>` | quick research (web-grounded when possible) |
| `/deep <q>` | deep research: sub-questions → passes → synthesized report |
| `/market <q>` | market/competitor/SWOT analysis |
| `/code <desc>` | write production code |
| `/debug <code>` | debug code (`/debug @file.py` reads a file) |
| `/jarvis` | switch to **jarvis mode**: laptop and build requests (persisted) |
| `/normal` | switch back to **normal mode** (default; plain text = chat) |
| `/jarvis <task>` | one-shot laptop task without switching modes |
| `/dev <task>` | engineering loop: plan → approve → implement → test → verify (evidence required) |
| `/project scan [path]` | profile a codebase (persisted under `~/.omega/projects/`, indexed into RAG) |
| `/vault ask <q>` | answer from the configured Obsidian notes folder using local LFM3 |
| `/project ask <q>` | ask about the current project's profile |
| `/audit [n]` | show the last n audit-log entries (tool, args, decision) |
| `/mcp` | connect configured MCP servers and list their tools |
| `/mcp <task>` | run a JARVIS task with MCP tools |
| `/help` | show OMEGA commands |
| `/status` | health, active model, tools, MCP, memory, RAG state |
| `/model <name>` | switch model at runtime |
| `/rag ingest <path>` | index docs (`.md`/`.txt`) into the knowledge base |
| `/rag query <q>` | ask the knowledge base |
| `/save [name]` | save the last report to `~/.omega/reports/` |
| `/clear` | clear conversation memory |
| `/exit` | quit |

Plain text goes to chat in normal mode. In JARVIS mode, greetings get a
quick reply, explicit app and code build requests enter the development loop,
and other tasks use the built-in laptop tools. Use `/mcp <task>` when the task
needs an external tool. The mode persists across
restarts via `OMEGA_MODE` in `.env`; slash commands work the same in both.

## Obsidian memory

Set `OMEGA_PROVIDER=ollama` and `OMEGA_VAULT_DIR` to the folder of Markdown
notes you want OMEGA to read. For example:

```dotenv
OMEGA_PROVIDER=ollama
OMEGA_VAULT_DIR="/home/you/Documents/My Vault/OMEGA"
```

Pull the model with `ollama pull lfm3:1.7b`, launch OMEGA, and try
`/vault ask Why did we prioritize onboarding?`. This command uses LFM3
through a loopback Ollama endpoint and displays numbered note references.
Search matches keywords in current Markdown files, including note titles.
Edits are visible on the next question. Hidden notes and symlinks are skipped.
Use `/jarvis <task>` for machine actions.

## JARVIS: tools, permissions, audit

The `jarvis` capability runs a real tool loop against your machine:

| Tool | Tier | What it does |
|---|---|---|
| `open_url` | auto | open brave/youtube/gpt/whatsapp/github or any URL (with query) |
| `find_file` | auto | glob search scoped to project + `~/.omega` |
| `tell_joke` | auto | pyjokes (deterministic fallback if missing) |
| `web_search` | auto | DuckDuckGo + page extraction |
| `read_file` / `run_python` | auto | allowlisted read / sandboxed execution |
| `run_command` | confirm | single allowlisted command, no shell metacharacters |
| `launch_app` | confirm | terminal/browser/files/editor/calculator |
| `save_text` / `delete_file` | confirm | write / delete inside the allowlist |

- **Tier rules:** only `OMEGA_AUTO_TOOLS` run silently; everything else asks
  `Allow? [y/N]`. An unclassified tool always asks — never silent.
- **Dangerous commands are refused before the gate:** `sudo`, `rm -rf`,
  `mkfs`, `dd if=`, `shutdown`, `curl | sh`, ... (see `tools/permissions.py`).
- **Audit log:** every decision appends to `~/.omega/audit.jsonl`
  (timestamp, tool, redacted args, decision). Review with `/audit 20`.
- **Lock it down:** `OMEGA_AUTO_EXECUTE=0` refuses all silent execution.

## MCP servers (optional)

Set `OMEGA_MCP_SERVERS` in `.env` to expose external MCP tools to `/mcp <task>`
(prefix `server_tool`, same permission gate + audit log):

```bash
# JSON argv lists
OMEGA_MCP_SERVERS=[["uvx","serena-agent","start-mcp-server","--context","ide","--project","/home/hari/omega"],["npx","-y","@playwright/mcp@latest"]]
```

Requires `pip install "mcp[cli]"` (already in the venv). Run `/mcp` to
connect; `uvx`/`npx` must be on PATH.

## Project layout

```
main.py            CLI entry point (model selector, REPL, streaming)
config.py          env-driven configuration (.env)
core/
  engine.py        model transport — Ollama + OpenAI-compatible providers, fallback chain,
                   per-capability model routing (streaming, retry, health)
  memory.py        MemoryManager — bounded, persisted, auto-summarized memory
  agent.py         OmegaAgent — one agent, all capabilities, routing
  project.py       project intelligence — persistent per-project profiles (/project)
  logger.py        structured logging
capabilities/
  base.py          BaseCapability ABC + Result
  prompts.py       versioned system prompts + router few-shot examples
  research.py · deep_research.py · market_analysis.py
  code_writer.py · code_debugger.py · chat.py
  jarvis.py        tool-loop executor for machine tasks
tools/
  web_search.py    DuckDuckGo + page extraction (trafilatura), source-cited grounding
  registry.py      ToolRegistry + tool loop (≤5 iterations) + permission gate hook
  permissions.py   permission tiers, danger patterns, audit.jsonl
  desktop.py       open_url · find_file · run_command · launch_app · save_text · delete_file · joke
  mcp_bridge.py    stdio MCP client → registers remote tools in the registry
  sandbox.py       isolated subprocess code execution (no eval/exec)
  file_io.py       safe read/save with path-traversal guard
rag/
  store.py         ChromaDB + Ollama embedding index
  ingest.py        document chunking + retrieval context
tests/             unit/integration tests + prompt-regression suite
```

## Testing

```bash
.venv/bin/pytest                        # offline unit/integration (no model needed)
OMEGA_RUN_PROMPT=1 .venv/bin/pytest tests/test_prompt_regression.py
                                        # against your real local model
```

## Security model

- Generated code runs in a sandboxed subprocess — never `eval`/`exec`.
- Sandbox: temp dir, wall-clock timeout, CPU/memory `rlimit`s; network is
  dropped when `unshare` is available (root), otherwise best-effort.
- File reads/saves restricted to the project dir and `~/.omega`.
- API keys are only read from `.env` and scrubbed from persisted history.
- Machine actions are tiered: silent (`OMEGA_AUTO_TOOLS`) vs confirmed
  (`Allow? [y/N]`), unknown tools always ask, dangerous shell patterns are
  refused outright, and every decision lands in `~/.omega/audit.jsonl`.
- Shell access is allowlist-only, single-command, no pipes/redirects/chaining;
  `run_python` never executes model output in-process.

## Configuration

See `.env.example` for every `OMEGA_*` option (model, backend, timeouts,
memory budget, search settings, data dir, log level).