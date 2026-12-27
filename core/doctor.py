"""Read-only diagnostics. Never load conversation data, optional packages or models."""
import os
import platform
import re
import shutil
import sys
from urllib.parse import urlsplit
from importlib.util import find_spec
from pathlib import Path

from config import Config, cloud_tag


def memory_mib():
    try:
        fields = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            key, value = line.split(":", 1)
            fields[key] = int(value.split()[0]) // 1024
        return dict(total=fields["MemTotal"], available=fields["MemAvailable"],
                    swap_total=fields["SwapTotal"], swap_used=fields["SwapTotal"] - fields["SwapFree"])
    except (OSError, KeyError, ValueError, IndexError):
        return {}


def cpu_name():
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.partition(":")[2].strip()
    except OSError:
        pass
    return platform.processor() or platform.machine()


def storage():
    try:
        root = Config.DATA_DIR
        if not root.exists():
            return "not initialized"
        if not root.is_dir() or not os.access(root, os.R_OK | os.W_OK | os.X_OK):
            return "inaccessible"
        return "accessible, history " + ("present" if (root / "history.json").is_file() else "absent")
    except OSError:
        return "unavailable"


def model_label(name):
    return name if isinstance(name, str) and re.fullmatch(r"[\w./:-]{1,128}", name) else "(hidden)"


def _workspace():
    from core.vault import selected_workspace
    try:
        root = selected_workspace()
        return "present" if root and root.is_dir() else "not initialized"
    except (ValueError, OSError, RuntimeError):
        return "check /vault status"


def report(agent=None):
    if agent is None:
        from core.agent import OmegaAgent
        agent = OmegaAgent()
    engine = agent.engine
    mem = memory_mib()
    try:
        system = platform.freedesktop_os_release()["PRETTY_NAME"]
    except (OSError, KeyError):
        system = platform.system()
    lines = [
        "OMEGA diagnostics (v0.3.0)",
        f"Python {platform.python_version()} | {system} | {platform.machine()}",
        f"CPU {cpu_name()} ({os.cpu_count()} logical)",
        ("RAM {total} MiB total, {available} MiB available | "
         "Swap {swap_used}/{swap_total} MiB used").format(**mem) if mem else "RAM and swap unavailable",
        f"Selected model {model_label(engine.model)}",
        engine.thinking_status(),
        f"Context {Config.NUM_CTX} tokens | CPU threads {Config.NUM_THREAD} | "
        f"Concurrent requests {Config.MAX_CONCURRENT} | Keep alive {Config.KEEP_ALIVE}",
        f"Chat limit {Config.MAX_TOKENS} tokens | History {Config.HISTORY_TOKENS} estimated tokens "
        f"| Tool output {Config.TOOL_RESULT_MAX_CHARS} characters",
        "Memory storage " + storage(),
        "Dedicated Obsidian workspace " + _workspace(),
        "Active Python pytest module " + ("available" if sys.executable and find_spec("pytest") else "missing"),
        "Registered tools " + ", ".join(sorted(agent.capabilities["jarvis"].builtin_tools)),
        "Executables " + ", ".join(f"{n}={'yes' if shutil.which(n) else 'no'}"
                                    for n in ("ollama", "python3", "git", "pytest", "xdg-open")),
        "Optional modules " + ", ".join(f"{n}={'present' if find_spec(n) else 'absent'}"
                                       for n in ("ddgs", "trafilatura", "chromadb", "pyjokes", "mcp")),
    ]
    warnings = []
    if engine.provider == "ollama":
        online = engine.is_healthy()
        lines.append("Ollama " + ("online" if online else "offline or unreachable"))
        models = engine.list_models() if online else []
        available = engine.model in models or engine.model + ":latest" in models
        lines.append("Selected model installed locally " +
                     (("yes" if available else "no") if online else "unknown"))
        if online:
            lines.append("Installed local models " + (", ".join(map(model_label, models)) or "none detected"))
            if not available:
                warnings.append("Selected model unavailable or excluded")
        try:
            loaded = engine.loaded_models() if online else None
        except Exception:
            loaded = None
        lines.append("Loaded Ollama models " + ("unknown" if loaded is None else
                                               ", ".join(map(model_label, loaded)) or "none"))
        if any(cloud_tag(m) for m in [engine.model, *Config.MODEL_ROUTING.values(), *Config.FALLBACK_MODELS]):
            warnings.append("Cloud-tagged Ollama selections are blocked")
        try:
            local = urlsplit(engine.base_url).hostname in {"127.0.0.1", "localhost", "::1"}
        except ValueError:
            local = False
        if not local:
            warnings.append("Ollama endpoint is not a recognized loopback address")
        if Config.MODEL_ROUTING.get("default"):
            warnings.append("Default route may override the interactive model")
    else:
        lines.append("Ollama not selected. Installed and loaded models not queried.")
        warnings.append("Alternate provider selected. Verify endpoint locality.")
    if Config.MODE == "jarvis":
        warnings.append("JARVIS mode configured. Plain text may trigger tools.")
    if agent.search.enabled:
        warnings.append("Web grounding enabled. Research may send prompt text externally.")
    if Config.AUTO_EXECUTE and "run_python" in Config.AUTO_TOOLS - Config.CONFIRM_TOOLS:
        warnings.append("Python execution is automatic")
    if Config.NUM_CTX > 4096 or Config.MAX_CONCURRENT > 1:
        warnings.append("Higher memory demand than laptop defaults")
    return "\n".join(lines + ["Warning: " + w for w in warnings])
