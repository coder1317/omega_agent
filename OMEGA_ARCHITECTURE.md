# Current OMEGA execution flow

v0.3.0 · See the [audit](OMEGA_CODEBASE_AUDIT.md) for evidence and limitations.

## Startup and routing

1. Importing config.py loads dotenv and reads class settings. main.py constructs one OmegaAgent with one engine, MemoryManager, WebSearch, shared ToolRegistry, permission gate, ten built-ins and eight capability instances (core/agent.py). Chroma and MCP are lazy.
2. Health and discovery separately request Ollama tags or OpenAI models. Interactive startup requires healthy discovery. The standalone --doctor or /doctor argument bypasses the selector and history load. Model choices last for the session. The agent loads history once.
3. main.py handles local commands, mode changes and aliases. Normal text goes to chat. In JARVIS mode matching build requests go to dev, other tasks to jarvis. Greetings and help can return immediately. Explicit /jarvis with a task bypasses build detection. /mcp with a task enables bridge loading. OmegaAgent.route is separate from this dispatch.
4. _run_task expands a leading @file, installs progress and chunk callbacks and calls agent.run. The agent selects capability route, then default route, then engine model, and supplies explicit history or the rolling buffer.

## Inference and actions

| Path | Data flow |
|---|---|
| chat, code_write, code_debugger | Prompt plus history and task via StreamCapability._chat. Code block detection is a format check. |
| research, market_analysis | Search when enabled, fetch excerpts, append grounding, then request a response with history. |
| deep_research | Generate subquestions or use templates, process up to five serial passes, trim findings and synthesize. CLI streams intermediate and final text. |
| jarvis | Restrict registry to captured built-in names unless MCP requested. For built-ins, core/commands.py matches explicit full requests before inference. Direct calls use execute_result with the same gate and audit. Common questions about actions bypass tools. Other tasks send system, current task and schemas through engine._request. Parse structured calls or recover a text call. Filter schema echoes, check required keys and top-level types, gate, audit decision and invoke. Append the status and bounded observation for the next round. Repeat for configured rounds, default five. Suppress model claims after failures, unknown outcomes and denials. Web search is a tool. |
| dev | Nonstreaming JSON plan with an Ollama schema on the first request, validate the proposed command and up to three paths, preflight the workspace and exact test target, confirm relevance, stage new files or exact replacements, gate each diff, atomically install and gate the approved command, evaluate structured evidence, optionally replan once with fresh approval and unchanged files and command. No project scan is implicit. |

core/engine.py shares a process-wide semaphore across chat, streams and embeddings. Ollama inference requires eligible local model metadata. Nonstreaming Ollama requests can try configured local fallbacks. OpenAI-compatible inference requires explicit selection. benchmark.py observes Ollama stream events with optional mocked dispatch.

## Data and response paths

- core/agent.py sets last_result. On successful nonempty output it adds the user task and either a deterministic tool summary for dev and jarvis or up to 4,000 assistant characters. Expanded user prompts can still persist. Direct commands and identity replies store a bounded pair without inference, dropping oldest messages on overflow. Ordinary additions trim and persist to history.json. Count overflow can trigger a synchronous summary. Token overflow drops pairs. main.py prints errors, renders unstreamed Markdown or finishes the stream, then lists sources. /save uses last_result.
- /project scan builds a filesystem profile, persists JSON and Markdown and attempts summary indexing. /project ask loads the current directory profile and invokes research.
- /rag handlers target text ingestion and cosine retrieval from one persistent Chroma collection. Normal CLI dispatch loses the verb. No automatic RAG retrieval occurs in agent.run.
- /vault status discovers existing vaults from local metadata. /vault init creates only missing entries inside the selected OMEGA Memory directory. /vault ask scans Markdown for keyword matches and streams directly to the selected loopback Ollama model or vault override. It bypasses shared history, last_result, tool loop and Chroma.
- Permission decisions cover registered tool execution. CLI helpers, capability web grounding, model requests, persistence and MCP startup are outside that gate.
