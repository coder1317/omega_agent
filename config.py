"""
OMEGA configuration — environment-driven with sensible local defaults.

All settings can be overridden via a .env file or shell environment.
See .env.example for the full list of OMEGA_* variables.
"""

import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _get(name: str, default: str) -> str:
    return os.environ.get(name, default)


def _get_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError:
        return default


def _get_bool(name: str, default: bool) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


class Config:
    OLLAMA_URL: str = _get("OMEGA_OLLAMA_URL", "http://localhost:11434")
    MODEL: str = _get("OMEGA_MODEL", "qwen3.5:4b")
    TEMPERATURE: float = float(_get("OMEGA_TEMPERATURE", "0.7"))
    MAX_HISTORY: int = _get_int("OMEGA_MAX_HISTORY", 20)
    TIMEOUT: int = _get_int("OMEGA_TIMEOUT", 600)
    MAX_RETRIES: int = _get_int("OMEGA_MAX_RETRIES", 3)
    MAX_TOKENS: int = _get_int("OMEGA_MAX_TOKENS", 2000)
    SEARCH_BACKEND: str = _get("OMEGA_SEARCH_BACKEND", "duckduckgo")
    SEARCH_MAX_RESULTS: int = _get_int("OMEGA_SEARCH_MAX_RESULTS", 5)
    TOOL_MAX_ITERATIONS: int = _get_int("OMEGA_TOOL_MAX_ITERATIONS", 5)
    TOOL_RESULT_MAX_CHARS: int = _get_int("OMEGA_TOOL_RESULT_MAX_CHARS", 4000)
    AUTO_TOOLS: set[str] = {
        t.strip().lower()
        for t in _get(
            "OMEGA_AUTO_TOOLS",
            "web_search,open_url,find_file,tell_joke,read_file,run_python",
        ).split(",")
        if t.strip()
    }
    CONFIRM_TOOLS: set[str] = {
        t.strip().lower()
        for t in _get(
            "OMEGA_CONFIRM_TOOLS",
            "run_command,launch_app,save_text,delete_file",
        ).split(",")
        if t.strip()
    }
    AUTO_EXECUTE: bool = _get_bool("OMEGA_AUTO_EXECUTE", True)
    MODE: str = _get("OMEGA_MODE", "normal")
    MCP_SERVERS: str = _get("OMEGA_MCP_SERVERS", "")
    MCP_CONNECT_TIMEOUT: int = _get_int("OMEGA_MCP_CONNECT_TIMEOUT", 45)
    DISABLE_THINKING: bool = _get_bool("OMEGA_DISABLE_THINKING", True)
    THINKING_NATIVE_MODELS: set[str] = {
        m.strip().lower()
        for m in _get("OMEGA_THINKING_NATIVE_MODELS", "lfm2.5:latest,nemotron-3-nano:4b").split(",")
        if m.strip()
    }
    GROUND_PAGE_CHARS: int = _get_int("OMEGA_GROUND_PAGE_CHARS", 900)
    GROUND_MAX_CHARS: int = _get_int("OMEGA_GROUND_MAX_CHARS", 3000)
    FINDING_MAX_CHARS: int = _get_int("OMEGA_FINDING_MAX_CHARS", 1200)
    EMBED_MODEL: str = _get("OMEGA_EMBED_MODEL", "nomic-embed-text")
    VAULT_DIR: str = _get("OMEGA_VAULT_DIR", "").strip()
    DATA_DIR: Path = Path(_get("OMEGA_DATA_DIR", str(Path.home() / ".omega"))).expanduser()
    LOG_LEVEL: str = _get("OMEGA_LOG_LEVEL", "INFO")

    # ── Model providers ────────────────────────────────────────────
    # ollama  : local Ollama server (default)
    # openai  : any OpenAI-compatible API (vLLM, llama.cpp server, OpenAI, Groq, ...)
    #           requires OMEGA_OPENAI_BASE_URL (e.g. http://localhost:8080/v1)
    #           and optionally OMEGA_OPENAI_API_KEY
    PROVIDER: str = _get("OMEGA_PROVIDER", "ollama").lower()
    OPENAI_BASE_URL: str = _get("OMEGA_OPENAI_BASE_URL", "").rstrip("/")
    OPENAI_API_KEY: str = _get("OMEGA_OPENAI_API_KEY", "")
    # Models tried in order when the primary model fails (404/5xx/connection).
    FALLBACK_MODELS: list[str] = [
        m.strip() for m in _get("OMEGA_FALLBACK_MODELS", "").split(",") if m.strip()
    ]
    # Per-capability model routing (hybrid inference): {"code_write": "gpt-oss:20b-cloud",
    # "default": "qwen3.5:0.8b"}. Unlisted capabilities use the startup model.
    MODEL_ROUTING: dict[str, str] = {}
    try:
        _raw_routing = json.loads(_get("OMEGA_MODEL_ROUTING", "{}"))
        if isinstance(_raw_routing, dict):
            MODEL_ROUTING = {str(k): str(v) for k, v in _raw_routing.items() if v}
    except json.JSONDecodeError:
        pass

    @classmethod
    def data_dir(cls) -> Path:
        cls.DATA_DIR.mkdir(parents=True, exist_ok=True)
        return cls.DATA_DIR

    @classmethod
    def history_path(cls) -> Path:
        return cls.data_dir() / "history.json"

    @classmethod
    def reports_dir(cls) -> Path:
        p = cls.data_dir() / "reports"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @classmethod
    def rag_dir(cls) -> Path:
        p = cls.data_dir() / "chroma"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @classmethod
    def audit_path(cls) -> Path:
        return cls.data_dir() / "audit.jsonl"

    @classmethod
    def allowed_dirs(cls) -> list[Path]:
        return [Path.cwd(), cls.data_dir()]