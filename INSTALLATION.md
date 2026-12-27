# Low-resource installation

Use a Python virtual environment on Linux. Phase 1 was tested on Ubuntu 26.04.1 with Python 3.14.4 and an existing Ollama 0.40.13 service. Python 3.10+ is intended. Other versions and a clean install remain unverified.

For an existing checkout with a working .venv, go directly to diagnostics. For a new lightweight chat environment, install only the core packages.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install 'requests>=2.31' 'rich>=13' 'python-dotenv>=1'
cp -n .env.example .env
```

For search, retrieval, jokes and tests, install requirements.txt. The full suite also exercises a local MCP server and requires the optional SDK. The tested MCP version was 2.3.0.

```bash
.venv/bin/python -m pip install -r requirements.txt "mcp[cli]==2.3.0"
```

## Check the existing installation

```bash
.venv/bin/python -B main.py --doctor
ollama list
ollama show hermes3:3b
```

If Ollama is offline, diagnostics still report local system information. Start an existing Ollama service before interactive use. Select an already-installed local model. No model download is required by OMEGA itself.

## Start a local chat session

```bash
OMEGA_MODE=normal OMEGA_SEARCH_BACKEND=none OMEGA_AUTO_EXECUTE=0 \
OMEGA_MODEL=hermes3:3b OMEGA_MODEL_ROUTING='{}' OMEGA_FALLBACK_MODELS='' \
.venv/bin/python -B main.py
```

Press Enter to accept the available configured model. Use /doctor to inspect the session and /exit to leave. Interactive chat persists history. For a disposable session set OMEGA_DATA_DIR to a temporary directory. Model selections are session-specific. See [configuration](CONFIGURATION.md) for local overrides.

Start with 4096 context tokens, four threads and one request. If memory is tight, use OMEGA_NUM_CTX=2048 and OMEGA_KEEP_ALIVE=30s. Avoid concurrent model loads. See [configuration](CONFIGURATION.md), [benchmark instructions](TESTING.md) and [security limitations](SECURITY.md).
