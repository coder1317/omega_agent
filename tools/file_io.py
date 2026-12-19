"""
Safe file I/O — /debug @file.py, /save reports, and reading files into
context. Enforces the allowed-directory allowlist (spec S-3): every path
must resolve inside the project dir or the OMEGA data dir.
"""

from datetime import datetime
from pathlib import Path

from config import Config
from core.logger import get_logger

log = get_logger("file_io")


def safe_resolve(raw_path: str, allowed_dirs: list[Path] | None = None) -> Path | None:
    if not raw_path or "@" in raw_path[:1]:
        raw_path = raw_path.lstrip("@")
    try:
        candidate = Path(raw_path).expanduser()
        if not candidate.is_absolute():
            candidate = (Path.cwd() / candidate).resolve()
        else:
            candidate = candidate.resolve()
    except OSError:
        return None
    allowed = allowed_dirs if allowed_dirs is not None else Config.allowed_dirs()
    for base in allowed:
        try:
            candidate.relative_to(base.resolve())
            return candidate
        except ValueError:
            continue
    log.warning("denied path outside allowed dirs: %s", candidate)
    return None


def read_file(raw_path: str, allowed_dirs: list[Path] | None = None) -> tuple[str | None, str | None]:
    path = safe_resolve(raw_path, allowed_dirs=allowed_dirs)
    if path is None:
        return None, "Path denied: must be inside the project or ~/.omega"
    if not path.is_file():
        return None, f"File not found: {path}"
    try:
        return path.read_text(errors="replace"), None
    except OSError as e:
        return None, f"Cannot read file: {e}"


def save_report(content: str, name: str | None = None, reports_dir: Path | None = None) -> Path | None:
    out_dir = reports_dir or Config.reports_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    if name:
        filename = name if name.endswith(".md") else f"{name}.md"
    else:
        filename = f"report-{datetime.now():%Y%m%d-%H%M%S}.md"
    path = safe_resolve(str(out_dir / filename), allowed_dirs=[out_dir, Config.data_dir()])
    if path is None:
        return None
    path.write_text(content, encoding="utf-8")
    return path