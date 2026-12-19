# Configuration

All settings are env-driven via `.env` or the shell (see `.env.example` for the full list). Highlights:

## Model provider
| Variable | Default | Meaning |
|---|---|---|
| `OMEGA_PROVIDER` | `ollama` | `ollama` or `openai` (any OpenAI-compatible API) |
| `OMEGA_OLLAMA_URL` | `http://localhost:11434` | Ollama server |
| `OMEGA_OPENAI_BASE_URL` | — | e.g. `http://localhost:8080/v1` (openai provider) |
| `OMEGA_OPENAI_API_KEY` | — | optional for local servers |
| `OMEGA_MODEL` | picked at startup | default model (persisted by the selector) |
| `OMEGA_FALLBACK_MODELS` | — | comma list tried in order on failure (404/5xx/connection) |
| `OMEGA_MODEL_ROUTING` | — | JSON: `{"code_write": "strong:model", "default": "fast:model"}` — hybrid routing per capability |

## Behavior
| Variable | Default | Meaning |
|---|---|---|
| `OMEGA_MODE` | `normal` | `jarvis` = plain text runs machine tasks |
| `OMEGA_AUTO_TOOLS` / `OMEGA_CONFIRM_TOOLS` | see .env.example | permission tiers |
| `OMEGA_AUTO_EXECUTE` | `1` | `0` refuses all silent execution |
| `OMEGA_TIMEOUT` / `OMEGA_MAX_RETRIES` | `600` / `3` | request behavior |
| `OMEGA_TOOL_MAX_ITERATIONS` | `5` | tool-loop budget |
| `OMEGA_EMBED_MODEL` | `nomic-embed-text` | RAG embeddings |
| `OMEGA_DATA_DIR` | `~/.omega` | history, audit log, reports, chroma, `projects/` profiles |
| `OMEGA_LOG_LEVEL` | `INFO` | debug/info/warning/error |

Routing tip for an RTX-4060 laptop: route `chat`/`research` to a fast local model (`qwen3.5:0.8b`) and `code_write`/`dev` to a stronger or cloud-routed model (`gpt-oss:20b-cloud`, `beam:cloud` — whatever your server offers). The fallback chain applies to routed models too.
