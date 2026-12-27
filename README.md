# OMEGA v0.3.0 — Local-First Assistant Foundation

OMEGA aims to be a personal assistant that runs on a modest laptop, keeps its data under user control and can switch between models. This release provides a terminal interface. Voice, vision, proactive assistance and an external coding agent remain future work.

## Architecture and capabilities

See the [current audit](OMEGA_CODEBASE_AUDIT.md) before enabling tool execution or editing files.

OMEGA is a single-agent, multi-capability AI assistant for your machine. One
agent owns the engine, shared memory, and every skill — no multi-agent
orchestration. It includes Ollama and OpenAI-compatible request paths with capability routing. The default is local Ollama with hermes3:3b. Use /model lfm3:1.7b or /model nemotron-3-nano:4b for a session. OpenAI-compatible requests require explicit provider selection.

**Capabilities:** Research · Deep Research · Market Analysis · Code Writing ·
Code Debugging, plus chat, a tool-calling loop, Python subprocess
execution, file I/O, and a local RAG knowledge base (ChromaDB).

**JARVIS** drives real tools on your machine (open sites, find files,
allowlisted commands, Python subprocesses, launch apps) behind a tiered permission
model with a decision log, and bridges to external MCP servers
(Serena, Playwright, ...). OMEGA also answers questions from your Obsidian
vault (`/vault`), runs a controlled `/dev` engineering loop (plan → approve →
implement → test → verify), and builds persistent per-project intelligence
with `/project`.

## Start on a low-memory laptop

Start with Linux, Python 3 and a local Ollama installation. Start the Ollama service or run `ollama serve` in a separate terminal if the server is offline. Check `ollama list` and run `ollama pull hermes3:3b` only if you want to download the default model. Another installed local chat model can be selected at startup.

For a minimal chat installation, run the following from the repository root. The [installation guide](INSTALLATION.md) covers additional features and test dependencies.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install 'requests>=2.31' 'rich>=13' 'python-dotenv>=1'
cp -n .env.example .env
.venv/bin/python -B main.py --doctor
OMEGA_MODE=normal OMEGA_SEARCH_BACKEND=none OMEGA_AUTO_EXECUTE=0 OMEGA_MODEL_ROUTING='{}' .venv/bin/python -B main.py
```

Defaults request 4096 context tokens, four CPU threads, one inference at a time, 512 ordinary chat tokens and five minutes of model residency. Use OMEGA_NUM_CTX=2048 for a smaller window. Cloud-tagged Ollama routes and remote model entries are excluded. The example defaults to normal mode with web search available. The launch command above disables search and automatic tool calls for that process. Review [configuration](CONFIGURATION.md) before using private content.

The optional [benchmark](TESTING.md) uses synthetic prompts and mocks desktop actions.

## CLI commands

Press Enter to accept the configured model or select another installed model for this session.

| Command | Action |
|---|---|
| `/research <q>` | quick research (web-grounded when possible) |
| `/deep <q>` | deep research: sub-questions → passes → synthesized report |
| `/market <q>` | market/competitor/SWOT analysis |
| `/code <desc>` | draft code for review |
| `/debug <code>` | debug code (`/debug @file.py` reads a file) |
| `/jarvis` | switch to **jarvis mode**: laptop and build requests (persisted) |
| `/normal` | switch back to **normal mode** (default; plain text = chat) |
| `/jarvis <task>` | one-shot laptop task without switching modes |
| `/dev <task>` | approve a plan, generate files and run a check. Only [scoped pytest evidence](DEVELOPMENT.md) can verify changes |
| `/dev --new <task>` | Use a fresh project below the private generated directory |
| `/dev --here <task>` | Target the current project explicitly |
| `/dev --source-only <task>` | Request a fresh unverified draft with no test execution |
| `/recover [id]` | List recent recovery IDs or review restoration of changed files |
| `/vault status` | Show selection, availability, initialization, note count and access mode |
| `/vault init` | Add missing folders and starter notes under OMEGA Memory |
| `/project scan [path]` | profile a codebase (persisted under `~/.omega/projects/`, indexing attempted) |
| `/vault ask <q>` | answer from the configured Obsidian notes folder using the selected local model |
| `/project ask <q>` | ask about the current project profile (may send profile to web search) |
| `/audit [n]` | show the last n audit-log entries (tool, redacted arguments, decision) |
| `/mcp` | connect configured MCP servers and list their tools |
| `/mcp <task>` | run a JARVIS task with MCP tools |
| `/help` | show OMEGA commands |
| `/doctor` | system resources, model availability, tools and warnings. Use `main.py --doctor` offline |
| `/status` | health, active model, thinking preference, tools, MCP, memory, RAG state |
| `/think on`, `/think off`, `/think status` | Change thinking for this session or inspect the preference and last generation counts |
| `/model <name>` | switch model at runtime |
| `/rag ingest <path>` | intended document indexing, currently misrouted |
| `/rag query <q>` | intended knowledge query, currently misrouted |
| `/save [name]` | save the last report to `~/.omega/reports/` |
| `/clear` | clear conversation memory |
| `/exit` | quit |

Plain text goes to chat in normal mode. In JARVIS mode, greetings get a
quick reply, explicit app and code build requests enter the development loop,
and other tasks use the built-in laptop tools. Use `/mcp <task>` when the task
needs an external tool. The mode persists across
restarts via `OMEGA_MODE`. Slash commands work the same in both.

## Development workspaces

When launched from the OMEGA repository, development requests default to new directories under `~/.omega/generated/<id>`. The plan shows the working directory and verification scope. Outside OMEGA, use `--here` for an existing project and `--new` to force isolation. Use `--source-only` for an explicitly unverified draft when no test project exists.

Review each diff and the exact check. A missing approved pytest target stops the request before source writes. No test is invented or substituted. File generation, static observations and approved test results are reported separately. Application interaction still requires independent verification. See [editing and recovery](DEVELOPMENT.md).

## Optional thinking

Thinking defaults to off. Use `/think on` for a harder question and `/think off` to restore the default. The commands leave your configuration and the 4096-token context unchanged. Hermes 3 omits the thinking parameter. Select `/model lfm3:1.7b` before using the Boolean toggle. Direct JARVIS commands still bypass inference.

Thinking consumes part of the generation budget. If planning reaches the 800-token limit, try `/think off` before requesting another plan. An accepted plan still needs review. See [configuration](CONFIGURATION.md) and [local benchmarks](TESTING.md).

## Obsidian memory

Run `.venv/bin/python -B main.py /vault status` offline to see the selected workspace or candidate paths. OMEGA checks Obsidian registrations and looks for vault markers under Documents and Obsidian in your home directory. With multiple candidates, select one in `.env.local`. With no candidates, supply the path of an existing vault with a real `.obsidian` directory.

```dotenv
OMEGA_MEMORY_ROOT="~/Documents/My Vault/OMEGA Memory"
```

Check the path before running `.venv/bin/python -B main.py /vault init`. Initialization adds missing folders, a dashboard, three personal notes, two project notes and eight templates. Set `OMEGA_USER_NAME` before initialization to seed the preferred name. Existing notes, Obsidian settings and the old standalone folder are left alone. Repeating initialization restores missing starter files.

In the interactive CLI, try `/vault ask What is ARIA?`. The local Ollama model receives matching Markdown excerpts as reference material and displays numbered sources. Each question searches the current workspace on demand. No automatic writes, shared conversation history, web search, tools or vector index participate in this command. See CONFIGURATION.md for optional personal access.

## JARVIS: tools, permissions, audit

In JARVIS mode or after `/jarvis`, these commands use the registry directly without model calls.

- Open YouTube, Brave Search, Google, GitHub, ChatGPT, WhatsApp Web or Wikipedia.
- Open Calculator or File Manager. The normal launch permission prompt applies.
- Tell me a joke.
- Search YouTube or Brave. Try `hey omega open youtube and search for CodeWithHarry`, `search Brave for C++` or `search for Python tutorials on YouTube`.

Only the supplied search terms are encoded in the direct search URL. Empty site opens go to the homepage. Ambiguous site requests ask for clarification. Quoted commands and common explanations use conversation without tools. Other tasks can still enter the model loop. Normal mode keeps plain text conversational.

Ask `Who are you?` or `What model are you using?` in either mode. To set a preferred name for this session run `OMEGA_USER_NAME=Alex .venv/bin/python -B main.py`. See [configuration](CONFIGURATION.md) for verbosity and identity settings.

Browser confirmations mean the local handler accepted a request. Application confirmations indicate a launch request. Neither establishes that a page loaded or an application works.

JARVIS reports actual tool outcomes. A denial blocks the same action for that task. Later alternatives have their own status. A successful tool call alone leaves the overall task unverified.

Default tool permissions follow.

| Tool | Tier | What it does |
|---|---|---|
| `open_url` | auto | open brave/youtube/gpt/whatsapp/github or an HTTP(S) URL |
| `find_file` | auto | glob search with a checked starting directory |
| `tell_joke` | auto | pyjokes (deterministic fallback if missing) |
| `web_search` | auto | configured search backend, titles and snippets |
| `read_file` | auto | scoped read |
| `run_python` | confirm | Python with user privileges |
| `run_command` | confirm | single allowlisted command, selected metacharacters blocked |
| `launch_app` | confirm | terminal/browser/files/editor/calculator |
| `save_text` / `delete_file` | confirm | write / delete inside the allowlist |

- **Tier rules:** only `OMEGA_AUTO_TOOLS` run silently. Everything else asks
  `Allow? [y/N]`. An unclassified tool always asks — never silent.

Approved Python, commands, MCP servers and tests can act with your user privileges. Generated directories provide organizational isolation only. Web grounding can transmit prompt text including expanded files or project details. Keep search disabled for private work. Protect local history and recovery copies. Deletion is irreversible.

See [permission and data boundaries](SECURITY.md) for command filters, audit coverage and automatic execution risks.

## MCP servers (optional)

Set `OMEGA_MCP_SERVERS` in `.env` to expose external MCP tools to `/mcp <task>`
(prefix `server_tool`, same permission gate + audit log):

```bash
# JSON argv lists
OMEGA_MCP_SERVERS=[["uvx","serena-agent","start-mcp-server","--context","ide","--project","."],["npx","-y","@playwright/mcp@latest"]]
```

Requires `pip install "mcp[cli]"`. Run `/mcp` to
connect; `uvx`/`npx` must be on PATH.

## Development and testing

Install the full dependencies and run the automated suite from the repository root.

```bash
.venv/bin/python -m pip install -r requirements.txt 'mcp[cli]==2.3.0'
.venv/bin/python -B -m pytest -q -ra
.venv/bin/python -B -m pip check
```

The release suite passed 345 tests with 10 optional live prompt checks skipped. See [module inventory](OMEGA_MODULE_INVENTORY.md), [execution flow](OMEGA_ARCHITECTURE.md), [testing in an isolated copy](TESTING.md) and [security limitations](SECURITY.md).

## Configuration

See [configuration](CONFIGURATION.md). Shell variables take precedence over `.env.local`, then `.env`, then built-in defaults. Keep private settings out of version control.

## Roadmap

Upcoming work focuses on enforceable execution isolation, boundaries for external search, retry context and recovery across interrupted multi-file edits. RAG command dispatch and index freshness remain open. See the [roadmap](OMEGA_DEVELOPMENT_ROADMAP.md) and [changelog](CHANGELOG.md).
