"""
Desktop tools — the JARVIS primitives ported from the small prototype assistant.

Every function returns a plain string so ToolRegistry can feed it back to the
model. Nothing here evaluates model output; the permission gate in
tools/permissions.py decides what may actually run, and file access is
restricted to the same allowlist used by tools/file_io.py.
"""

import glob
import shutil
import subprocess
import urllib.parse
import webbrowser
from pathlib import Path

from core.logger import get_logger
from tools.file_io import safe_resolve

log = get_logger("desktop")

OPEN_TARGETS: dict[str, str] = {
    "brave": "https://search.brave.com/search?q={q}",
    "youtube": "https://www.youtube.com/results?search_query={q}",
    "gpt": "https://chatgpt.com",
    "chatgpt": "https://chatgpt.com",
    "whatsapp": "https://web.whatsapp.com/",
    "google": "https://www.google.com/search?q={q}",
    "github": "https://github.com/search?q={q}",
    "ollama": "http://localhost:11434",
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
    """Open a site or run a search in the default browser."""
    key = (target or "").strip().lower()
    query = (query or "").strip()
    if key in OPEN_TARGETS:
        url = OPEN_TARGETS[key].format(q=urllib.parse.quote_plus(query))
    elif key.startswith(("http://", "https://")):
        url = key
    elif query:
        url = OPEN_TARGETS["brave"].format(q=urllib.parse.quote_plus(query))
    else:
        return f"Unknown target '{target}'. Use one of: {', '.join(OPEN_TARGETS)} or a URL."
    try:
        webbrowser.open(url)
    except Exception as e:
        return f"Could not open browser: {e}"
    return f"Opened {url}"


def find_file(name: str, root: str = "", limit: int = 25) -> str:
    """Find files by glob/name, restricted to allowed directories."""
    pattern = (name or "").strip()
    if not pattern:
        return "No file name given."
    base_raw = root.strip() if root else ""
    if base_raw:
        base = safe_resolve(base_raw)
        if base is None:
            return "Path denied: search must stay inside the project or ~/.omega"
    else:
        base = Path.cwd()
    if not base.is_dir():
        return f"Not a directory: {base}"
    results: list[str] = []
    for found in glob.iglob(str(base / "**" / pattern), recursive=True):
        p = Path(found)
        if p.is_file():
            results.append(str(p.relative_to(base)))
            if len(results) >= limit:
                break
    if not results:
        return f"No files matching '{pattern}' under {base}"
    return f"{len(results)} match(es) under {base}:\n" + "\n".join(results)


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
    """Launch a whitelisted desktop application (no shell, allowlisted only)."""
    key = (app or "").strip().lower()
    candidates = APPS.get(key)
    if candidates is None:
        return f"Unknown app '{app}'. Allowed: {', '.join(APPS)}"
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
                return f"Launched {key} via {binary}"
            except Exception as e:
                return f"Failed to launch {key}: {e}"
    return f"No binary found for '{key}' (tried: {', '.join(candidates)})"


def run_command(command: str) -> str:
    """
    Run a single allowlisted command without a shell.

    Rejects shell metacharacters outright — compound/redirected commands are
    refused rather than parsed. Dangerous patterns (sudo, rm -rf, ...) are
    refused by the permission gate before this is ever reached.
    """
    cmd = (command or "").strip()
    if not cmd:
        return "No command given."
    for bad in _BLOCKED_SUBSTRINGS:
        if bad in cmd:
            return f"Refused: shell metacharacter '{bad.strip()}' not allowed. Run one simple command."
    parts = cmd.split()
    binary = parts[0]
    if binary in ("python3", "python"):
        if binary == "python3" and parts[1:3] == ["-m", "pytest"]:
            pass  # module invocation for venvs without the pytest binary on PATH
        else:
            return "Refused: run Python through the run_python sandbox tool, not run_command."
    if binary not in SAFE_COMMANDS and binary != "python3":
        return f"Refused: '{binary}' is not in the command allowlist. Allowed: {', '.join(SAFE_COMMANDS)}"
    if shutil.which(binary) is None and binary != "python3":
        return f"'{binary}' is not installed."
    try:
        proc = subprocess.run(
            [binary, *parts[1:]],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(Path.cwd()),
        )
    except subprocess.TimeoutExpired:
        return "Command timed out after 30s."
    except Exception as e:
        return f"Command failed to start: {e}"
    out = (proc.stdout or "")[:4000]
    err = (proc.stderr or "")[:1500]
    text = out if out else err
    if not text:
        text = f"(no output, exit {proc.returncode})"
    elif proc.returncode != 0:
        text += f"\n[exit {proc.returncode}]"
    return text


def save_text(path: str, content: str) -> str:
    """Write text to an allowlisted path (gate normally asks first)."""
    resolved = safe_resolve(path)
    if resolved is None:
        return "Path denied: writes must stay inside the project or ~/.omega"
    if resolved.is_dir():
        return f"Refused: {resolved} is a directory"
    try:
        resolved.parent.mkdir(parents=True, exist_ok=True)
        resolved.write_text(content, encoding="utf-8")
    except OSError as e:
        return f"Write failed: {e}"
    return f"Saved {len(content)} chars to {resolved}"


def delete_file(path: str) -> str:
    """Delete a single file inside the allowlist (gate always asks first)."""
    resolved = safe_resolve(path)
    if resolved is None:
        return "Path denied: deletion must stay inside the project or ~/.omega"
    if not resolved.exists():
        return f"Not found: {resolved}"
    if resolved.is_dir():
        return f"Refused: '{resolved}' is a directory (only single files can be deleted)"
    try:
        resolved.unlink()
    except OSError as e:
        return f"Delete failed: {e}"
    return f"Deleted {resolved}"
