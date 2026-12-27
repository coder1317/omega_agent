# Configuration

Settings take precedence in this order. Shell variables, the ignored `.env.local` beside config.py, an optional `.env`, then built-in defaults. To use the default model without per-capability overrides, use the following settings.

```dotenv
OMEGA_MODEL=hermes3:3b
OMEGA_MODEL_ROUTING={}
OMEGA_FALLBACK_MODELS=
```

Existing route overrides can take precedence over interactive selections. Startup and `/model` selections last for the session. The mode preference is independent.

## Laptop profile

| Variable | Built-in default | Effect |
|---|---|---|
| OMEGA_MODEL | hermes3:3b | Initial model name |
| OMEGA_NUM_CTX | 4096 | Ollama context, 2048–131072. Use 2048 for a smaller footprint |
| OMEGA_NUM_THREAD | 4 | Ollama CPU threads, 1–128 |
| OMEGA_MAX_CONCURRENT | 1 | Process-wide inference slots, 1–16. Streams hold their slot until closed |
| OMEGA_KEEP_ALIVE | 5m | Per-request model residency. Use 0 for immediate release or integer seconds, minutes or hours with s, m or h |
| OMEGA_MAX_TOKENS | 512 | Ordinary chat and default Ollama output, 1 through context minus 256. Capabilities can specify their own limits, e.g. code writing 1200 and debugging 1600 |
| OMEGA_MAX_HISTORY | 8 | Recent turns, up to twice that many messages in the inference view, 1–1000 turns |
| OMEGA_HISTORY_TOKENS | 1024 | Estimated history budget, 1 through half the context |
| OMEGA_TOOL_RESULT_MAX_CHARS | 4000 | Registry result text limit, 1–65536. Command output has additional internal limits |
| OMEGA_THINKING | unset | Set 1 to start with thinking on or 0 for off. Overrides the legacy setting |
| OMEGA_THINKING_MODELS | lfm3:1.7b | Comma-separated exact model tags verified to accept Boolean think=true |
| OMEGA_DISABLE_THINKING | 1 | Legacy default when OMEGA_THINKING is unset. Send think=false except for excluded models. Set 0 to use the server default |
| OMEGA_THINKING_NATIVE_MODELS | lfm2.5:latest,nemotron-3-nano:4b | Comma-separated model names for which the think flag is omitted |

Out-of-range resource settings revert to their built-in defaults. The history estimate uses about four characters per token. Long tasks, schemas, observations and capability limits can still exceed context, especially at 2048. The server controls final allocation. These options do not change system settings.

## Session thinking

`/think on` and `/think off` override the startup setting in the current engine. `/think status`, `/status` and `/doctor` show the session preference. The standalone `--doctor` process sees startup settings. The toggle never edits dotenv. To start one session with thinking enabled run `OMEGA_THINKING=1 .venv/bin/python -B main.py`.

The engine checks each model separately, including routed and fallback models. Hermes 3 and entries in OMEGA_THINKING_NATIVE_MODELS always omit the flag. An on request for other unverified models also omits it. An omitted flag leaves behavior to the server. OpenAI-compatible requests and embeddings do not receive the Ollama parameter.

`/think status` also shows the most recent inference counts, elapsed time and stop reason when available. The most recent generation may be a tool follow-up or memory summary. The engine keeps numeric timing, counts, completion flags and the applied budget in memory. Debug logging can show these metrics. OMEGA excludes provider reasoning fields and recognized inline reasoning blocks from answers and callbacks. Unmarked prose in the provider's answer channel cannot reliably be classified as private reasoning.

Thinking and final text share the existing generation limit. Defaults are 512 for chat and JARVIS tool rounds, 700 for quick research, 800 for plans and 1200 for code writing. A length stop blocks tool calls from that turn and prevents saving that incomplete development file. Earlier writes are not rolled back.

## Providers and locality

- OMEGA_PROVIDER defaults to ollama. OMEGA_OLLAMA_URL defaults to http://localhost:11434. Keep a trusted local server. Each Ollama inference checks /api/tags and requires a matching installed entry without cloud tags or remote metadata. Missing inventory blocks inference.
- OMEGA_MODEL_ROUTING defaults to {}. A local capability key takes precedence over default, then the selected model. OMEGA_FALLBACK_MODELS defaults to empty. Only nonstreaming Ollama requests try configured local alternatives. No automatic provider switch.
- OMEGA_PROVIDER=openai explicitly selects an alternative service. Configure OMEGA_OPENAI_BASE_URL, OMEGA_MODEL and optionally OMEGA_OPENAI_API_KEY. This path uses the selected model without routing or fallback. Ollama resource flags do not apply. Remote services receive submitted data.
- `OMEGA_MEMORY_ROOT` selects the dedicated folder inside an existing Obsidian vault. Use a quoted absolute or home-relative path ending in `/OMEGA Memory` in `.env.local`. The legacy `OMEGA_VAULT_DIR` can identify the parent vault when no dedicated root is set. Otherwise discovery requires exactly one candidate. The former standalone `~/.omega/Obsidian` directory is excluded.
- `OMEGA_VAULT_ALLOW_PERSONAL` defaults to 0. Broader read access requires a configured vault, setting this flag to 1 and explicitly using `/vault ask --personal <question>` each time. Ordinary questions stay within OMEGA Memory. Hidden entries, linked notes and nested vaults are excluded.
- `OMEGA_VAULT_MODEL` overrides the selected model for vault questions on loopback Ollama. `OMEGA_EMBED_MODEL` defaults to nomic-embed-text and applies only to embedding requests.

## Other options

| Variables | Defaults and purpose |
|---|---|
| OMEGA_MODE | normal for chat, jarvis for tool-capable plain text |
| OMEGA_AUTO_TOOLS, OMEGA_CONFIRM_TOOLS, OMEGA_AUTO_EXECUTE | See [.env.example](.env.example) for lists. Default 1 enables auto-tier calls. 0 denies them |
| OMEGA_TIMEOUT, OMEGA_MAX_RETRIES, OMEGA_TEMPERATURE | 600 seconds, 3 connection attempts, 0.7 unless overridden |
| OMEGA_TOOL_MAX_ITERATIONS | 5 model rounds |
| OMEGA_MCP_SERVERS, OMEGA_MCP_CONNECT_TIMEOUT | Empty JSON argv configuration, 45 seconds per connection |
| OMEGA_SEARCH_BACKEND, OMEGA_SEARCH_MAX_RESULTS | duckduckgo, 5. Set backend to none to disable search |
| OMEGA_GROUND_PAGE_CHARS, OMEGA_GROUND_MAX_CHARS, OMEGA_FINDING_MAX_CHARS | 900 per page, 3000 total, 1200 per deep finding |
| OMEGA_ASSISTANT_NAME, OMEGA_USER_NAME | OMEGA and an unset preferred user name. Both inform chat and JARVIS prompts |
| OMEGA_VERBOSITY | normal shows concise results and slow-operation progress. verbose adds tool progress. debug adds timings and technical logs |
| OMEGA_DATA_DIR, OMEGA_LOG_LEVEL | ~/.omega for user data. Normal and verbose use WARNING or a stricter configured threshold. Debug uses DEBUG |

Use `python main.py --doctor` to inspect effective settings. Local model selection does not disable web search, browser tools or explicitly configured integrations.
