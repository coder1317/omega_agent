"""Desktop handlers with structured results and legacy text adapters."""

import glob
import shutil
import subprocess
import sys
import urllib.parse
from pathlib import Path

from tools import browser as webbrowser
from core.logger import get_logger
from tools.file_io import safe_resolve
from tools.result import ToolResult, run_captured

log = get_logger("desktop")

OPEN_TARGETS: dict[str, str] = {
    "brave": "https://search.brave.com/",
    "youtube": "https://www.youtube.com/",
    "gpt": "https://chatgpt.com/",
    "chatgpt": "https://chatgpt.com/",
    "whatsapp": "https://web.whatsapp.com/",
    "google": "https://www.google.com/",
    "github": "https://github.com/",
    "ollama": "http://localhost:11434",
    "wikipedia": "https://en.wikipedia.org/",
}

SEARCH_TEMPLATES = {
    "brave": "https://search.brave.com/search?q={q}",
    "youtube": "https://www.youtube.com/results?search_query={q}",
    "google": "https://www.google.com/search?q={q}",
    "github": "https://github.com/search?q={q}",
    "wikipedia": "https://en.wikipedia.org/wiki/Special:Search?search={q}",
}

# env/printenv removed: they dump environment secrets into model context.
# python3 removed: `-c` would run arbitrary model output outside the sandbox.
SAFE_COMMANDS: tuple[str, ...] = (
    "ls", "pwd", "cat", "head", "tail", "wc", "du", "df", "free", "uname",
    "hostname", "date", "which", "whoami", "ps", "grep", "rg", "find",
    "git", "pip", "pip3", "node", "npm", "curl", "wget",
    "echo", "stat", "file", "tree", "lscpu", "lsblk",
    "nvidia-smi", "ollama", "pytest",
)

_BLOCKED_SUBSTRINGS = ("&&", "||", ";", "|", "`", "$(", ">", "<", "\n", "\t")

APPS: dict[str, tuple[str, ...]] = {
    "terminal": ("x-terminal-emulator", "gnome-terminal", "konsole", "xfce4-terminal", "kitty", "alacritty"),
    "browser": ("xdg-open", "brave", "brave-browser", "firefox", "google-chrome", "chromium"),
    "files": ("nautilus", "dolphin", "thunar", "pcmanfm"),
    "editor": ("code", "codium", "gedit", "kate", "subl", "nvim", "vim"),
    "calculator": ("gnome-calculator", "kcalc", "galculator"),
    "settings": ("gnome-control-center", "systemsettings"),
}


def open_url(target: str, query: str = "") -> str:
    return open_url_result(target, query).render()


def open_url_result(target: str, query: str = "") -> ToolResult:
    """Open a site or run a search in the default browser."""
    key = (target or "").strip().lower()
    query = (query or "").strip()
    if query:
        if key not in SEARCH_TEMPLATES:
            return ToolResult("open_url", "invalid", error="Search is unsupported for this target.")
        url = SEARCH_TEMPLATES[key].format(q=urllib.parse.quote_plus(query))
    elif key in OPEN_TARGETS:
        url = OPEN_TARGETS[key]
    elif key.startswith(("http://", "https://")):
        url = target.strip()
    else:
        return ToolResult("open_url", "invalid", error=f"Unknown target '{target}'. Use one of: {', '.join(OPEN_TARGETS)} or a URL.")
    try:
        accepted = webbrowser.open(url)
        if accepted is False:
            return ToolResult("open_url", "failed", error="Browser rejected the request.")
    except Exception as e:
        log.warning("Browser dispatch failed (%s).", type(e).__name__)
        return ToolResult("open_url", "failed", error=f"Could not open browser ({type(e).__name__}).")
    return ToolResult("open_url", "success" if accepted is True else "unknown", f"Opened {url}")


def find_file(name: str, root: str = "", limit: int = 25) -> str:
    return find_file_result(name, root, limit).render()


def find_file_result(name: str, root: str = "", limit: int = 25) -> ToolResult:
    """Find files by glob/name, restricted to allowed directories."""
    pattern = (name or "").strip()
    if not pattern:
        return ToolResult("find_file", "invalid", error="No file name given.")
    base_raw = root.strip() if root else ""
    if base_raw:
        base = safe_resolve(base_raw)
        if base is None:
            return ToolResult("find_file", "denied", error="Path denied: search must stay inside the project or ~/.omega")
    else:
        base = Path.cwd()
    if not base.is_dir():
        return ToolResult("find_file", "invalid", error=f"Not a directory: {base}")
    results: list[str] = []
    for found in glob.iglob(str(base / "**" / pattern), recursive=True):
        p = Path(found)
        if p.is_file():
            results.append(str(p.relative_to(base)))
            if len(results) >= limit:
                break
    if not results:
        return ToolResult("find_file", "success", f"No files matching '{pattern}' under {base}")
    return ToolResult("find_file", "success", f"{len(results)} match(es) under {base}:\n" + "\n".join(results))


def tell_joke() -> str:
    """Return a joke (pyjokes when available, deterministic fallback otherwise)."""
    try:
        import pyjokes

        return pyjokes.get_joke()
    except Exception:
        return (
            "Why did the developer go broke?\n"
            "Because he used up all his cache. "
            "(Install 'pyjokes' for a wider selection.)"
        )


def launch_app(app: str) -> str:
    return launch_app_result(app).render()


def launch_app_result(app: str) -> ToolResult:
    """Launch a whitelisted desktop application (no shell, allowlisted only)."""
    key = (app or "").strip().lower()
    candidates = APPS.get(key)
    if candidates is None:
        return ToolResult("launch_app", "invalid", error=f"Unknown app '{app}'. Allowed: {', '.join(APPS)}")
    for binary in candidates:
        path = shutil.which(binary)
        if path:
            try:
                subprocess.Popen(
                    [path],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return ToolResult("launch_app", "success", f"Launched {key} via {binary}")
            except Exception as e:
                return ToolResult("launch_app", "failed", error=f"Failed to launch {key}: {e}")
    return ToolResult("launch_app", "unavailable", error=f"No binary found for '{key}' (tried: {', '.join(candidates)})")


def run_command(command: str) -> str:
    return run_command_result(command).render()


def command_error(command: str) -> str | None:
    """Validate the allowlist without running or authorizing a proposed command."""
    cmd = (command or "").strip()
    if not cmd:
        return "No command given."
    if any(bad in cmd for bad in _BLOCKED_SUBSTRINGS):
        return "Refused: shell metacharacter not allowed."
    parts = cmd.split()
    binary = parts[0]
    if binary in ("python3", "python"):
        if parts[:3] != ["python3", "-m", "pytest"]:
            return "Refused: use the run_python sandbox tool."
    elif binary not in SAFE_COMMANDS:
        return "Refused: command not in the command allowlist."
    return None


def run_command_result(command: str, *, cwd=None) -> ToolResult:
    name = "run_command"
    error = command_error(command)
    if error:
        return ToolResult(name, "invalid", error=error)
    parts = command.split()
    binary = parts[0]
    try:
        if cwd is not None and binary in ("pytest", "python3"):
            # Only the preflighted development view can set cwd.
            args = parts[1:] if binary == "pytest" else parts[3:]
            parts = [sys.executable, "-m", "pytest", *args]
        elif shutil.which(binary) is None:
            return ToolResult(name, "unavailable", error=f"'{binary}' is not installed.")
        return run_captured(name, parts, timeout=30, cwd=str(cwd or Path.cwd()))
    except subprocess.TimeoutExpired:
        return ToolResult(name, "timed_out", error="Command timed out after 30s.")
    except FileNotFoundError:
        return ToolResult(name, "unavailable", error="Command unavailable.")
    except PermissionError:
        return ToolResult(name, "denied", error="PERMISSION DENIED: command could not start.")
    except Exception as exc:
        return ToolResult(name, "failed", error=f"Command failed to start ({type(exc).__name__}).")


def save_text(path: str, content: str) -> str:
    return save_text_result(path, content).render()


def save_text_result(path: str, content: str) -> ToolResult:
    """Direct saves can only create files. Existing files require a reviewed edit."""
    from tools.edits import APP_ROOT, EditError, atomic
    try:
        resolved = _mutation_path(path)
        if resolved.is_relative_to(APP_ROOT) or resolved.exists():
            return ToolResult("save_text", "denied", error="Use /dev with an explicit project for edits.")
        atomic(resolved, content.encode(), 0o600, None)
    except (EditError, ValueError):
        return ToolResult("save_text", "denied", error="Path denied or protected.")
    except OSError:
        return ToolResult("save_text", "failed", error="Write failed.")
    return ToolResult("save_text", "success", f"Saved {len(content)} chars to {resolved}")


def _mutation_path(path):
    from config import Config
    from tools.edits import EditError, checked_path
    candidate = Path(path).expanduser().absolute()
    for root in Config.allowed_dirs():
        if candidate.is_relative_to(root):
            return checked_path(root, str(candidate.relative_to(root)))
    raise EditError("Path denied.")


def delete_file(path: str) -> str:
    return delete_file_result(path).render()


def delete_file_result(path: str) -> ToolResult:
    """Delete a single file inside the allowlist (gate always asks first)."""
    from tools.edits import EditError
    try:
        resolved = _mutation_path(path)
    except (EditError, ValueError, OSError):
        return ToolResult("delete_file", "denied", error="Path denied or protected.")
    if not resolved.exists():
        return ToolResult("delete_file", "failed", error=f"Not found: {resolved}")
    if resolved.is_dir():
        return ToolResult("delete_file", "invalid", error=f"Refused: '{resolved}' is a directory (only single files can be deleted)")
    try:
        resolved.unlink()
    except OSError as e:
        return ToolResult("delete_file", "failed", error=f"Delete failed: {e}")
    return ToolResult("delete_file", "success", f"Deleted {resolved}")
