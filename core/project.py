"""
Project intelligence — persistent per-project profiles so OMEGA understands a
codebase across sessions instead of re-analyzing it every time.

`scan_project()` builds a structured profile (languages, entry points, test
commands, key files) from the filesystem. `save_profile()` stores it under
~/.omega/projects/<slug>/ as profile.json + summary.md (ingestible by RAG).
"""

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from config import Config
from core.logger import get_logger
from tools.file_io import in_vault

log = get_logger("project")

_KEY_FILES = {
    "requirements.txt", "package.json", "pyproject.toml", "Cargo.toml",
    "go.mod", "Makefile", "Dockerfile", "README.md", "setup.py", "setup.cfg",
}
_ENTRY_CANDIDATES = ("main.py", "app.py", "manage.py", "index.js", "main.go", "cli.py")
_EXT_LANG = {
    ".py": "python", ".js": "javascript", ".ts": "typescript", ".go": "go",
    ".rs": "rust", ".java": "java", ".rb": "ruby", ".sh": "shell",
}
_SKIP_DIRS = {".venv", "venv", "node_modules", "__pycache__", ".git", ".pytest_cache",
              "dist", "build", ".mypy_cache", ".ruff_cache", "chroma"}


def _slug(root: Path) -> str:
    name = root.name or "project"
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in name.lower()) or "project"


def scan_project(root: Path, max_files: int = 400) -> dict:
    """Walk a project tree and summarize its shape. Read-only."""
    root = root.resolve()
    files: list[str] = []
    skipped = 0
    for path in root.rglob("*"):
        if len(files) >= max_files:
            skipped += 1
            continue
        if path.is_dir() or path.is_symlink():
            continue
        rel = path.relative_to(root)
        if any(part in _SKIP_DIRS or part.startswith(".") for part in rel.parts[:-1]):
            continue
        if not in_vault(path.parent):
            files.append(str(rel))
    langs = Counter(_EXT_LANG.get(p.rsplit(".", 1)[-1] and "." + p.rsplit(".", 1)[-1], "") for p in files)
    langs.pop("", None)
    entries = [f for f in files if Path(f).name in _ENTRY_CANDIDATES]
    key_files = [f for f in files if Path(f).name in _KEY_FILES]
    tests = [f for f in files if "test" in Path(f).parent.name.lower() or "test_" in Path(f).name]
    test_command = None
    if any(f.endswith(".py") for f in files) and tests:
        test_command = f"pytest {'tests' if (root / 'tests').is_dir() else ''}".strip()
    elif any(f.endswith((".js", ".ts")) for f in files):
        pkg = root / "package.json"
        if "package.json" in files:
            try:
                scripts = json.loads(pkg.read_text()).get("scripts", {})
                test_command = "npm test" if "test" in scripts else None
            except (json.JSONDecodeError, OSError):
                pass
    return {
        "root": str(root),
        "scanned_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "files": files,
        "truncated": skipped > 0,
        "languages": dict(langs.most_common()),
        "entry_points": entries,
        "key_files": key_files,
        "test_files": tests[:50],
        "test_command": test_command,
    }


def profile_summary(profile: dict) -> str:
    """Compact markdown summary suitable for model context and RAG."""
    lines = [
        f"# Project profile: {Path(profile['root']).name}",
        f"Root: {profile['root']} · scanned {profile['scanned_at']}"
        + (" · (file list truncated)" if profile.get("truncated") else ""),
        f"Languages: {', '.join(f'{k} ({v})' for k, v in profile['languages'].items()) or 'none'}",
        f"Entry points: {', '.join(profile['entry_points']) or 'none detected'}",
        f"Key files: {', '.join(profile['key_files']) or 'none detected'}",
        f"Test files: {len(profile['test_files'])} · suggested command: {profile['test_command'] or 'unknown'}",
        "",
        "## File map (first 100)",
    ]
    lines += [f"- {f}" for f in profile["files"][:100]]
    return "\n".join(lines)


def projects_dir() -> Path:
    p = Config.data_dir() / "projects"
    p.mkdir(parents=True, exist_ok=True)
    return p


def save_profile(profile: dict) -> Path:
    out_dir = projects_dir() / _slug(Path(profile["root"]))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "profile.json").write_text(json.dumps(profile, indent=2))
    summary = profile_summary(profile)
    (out_dir / "summary.md").write_text(summary)
    return out_dir / "summary.md"


def load_profile(root: Path) -> dict | None:
    path = projects_dir() / _slug(root.resolve()) / "profile.json"
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
