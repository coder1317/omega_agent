"""Metadata discovery, explicit initialization and local-only Markdown retrieval."""

import json
import os
import re
import stat
from contextlib import contextmanager
from pathlib import Path

from config import Config
from core.vault_notes import FOLDERS, WORKSPACE, initial_notes


class VaultError(ValueError):
    pass


def _valid_vault(path):
    try:
        legacy = (Config.DATA_DIR / "Obsidian", Path.home() / ".omega/Obsidian")
        return (path.is_absolute() and path != Path("/") and path.resolve() == path
                and ".obsidian" not in path.parts
                and not any(path.is_relative_to(old.absolute()) for old in legacy)
                and (path / ".obsidian").is_dir() and not (path / ".obsidian").is_symlink())
    except (ValueError, RuntimeError, OSError):
        return False


def discover_vaults():
    """Read registration metadata and directory markers only."""
    home = Path.home()
    configs = {home / ".config", home / ".var/app/md.obsidian.Obsidian/config"}
    if os.environ.get("XDG_CONFIG_HOME"):
        configs.add(Path(os.environ["XDG_CONFIG_HOME"]))
    configs.update((home / "snap/obsidian").glob("*/.config"))
    candidates = set()
    for config in configs:
        for app in ("obsidian", "Obsidian"):
            path = config / app / "obsidian.json"
            try:
                if path.is_symlink() or not path.is_file() or path.stat().st_size > 1048576:
                    continue
                data = json.loads(path.read_bytes())
                vaults = data.get("vaults") if isinstance(data, dict) else None
                if isinstance(vaults, dict):
                    for entry in vaults.values():
                        if isinstance(entry, dict) and isinstance(entry.get("path"), str):
                            candidates.add(Path(entry["path"]))
            except (OSError, ValueError, RecursionError):
                continue
    for base in (home / "Documents", home / "Obsidian"):
        for directory, dirs, _ in os.walk(base):
            folder = Path(directory)
            if ".obsidian" in dirs:
                candidates.add(folder)
            dirs[:] = [d for d in dirs if not d.startswith(".")
                       and len(folder.relative_to(base).parts) < 4 and d != WORKSPACE]
    return sorted(p for p in candidates if _valid_vault(p))


def selected_workspace():
    """An old vault selection identifies the parent. It never widens retrieval."""
    if Config.MEMORY_ROOT:
        root = Path(Config.MEMORY_ROOT).expanduser()
    elif Config.VAULT_DIR:
        parent = Path(Config.VAULT_DIR).expanduser()
        root = parent if parent.name == WORKSPACE else parent / WORKSPACE
    else:
        candidates = discover_vaults()
        if not candidates:
            return None
        if len(candidates) > 1:
            raise VaultError("Choose an existing vault with OMEGA_MEMORY_ROOT. Candidates:\n"
                             + "\n".join(map(str, candidates)))
        root = candidates[0] / WORKSPACE
    if (root.name != WORKSPACE or not _valid_vault(root.parent) or root.is_symlink()
            or (root.exists() and not root.is_dir()) or os.path.lexists(root / ".obsidian")):
        raise VaultError("Invalid memory root. Use an existing vault followed by /OMEGA Memory. No links.")
    return root


@contextmanager
def _directory(path, create=False):
    """Pin every directory component without following links, including during creation."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    if not path.is_absolute() or ".." in path.parts:
        raise VaultError("Unsafe workspace path.")
    fd = os.open("/", flags)
    try:
        for index, name in enumerate(path.parts[1:], 1):
            if create and index == len(path.parts) - 1:
                try:
                    os.mkdir(name, mode=0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(name, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _layout(root, notes):
    """Check the entire intended layout before writing. Never open existing notes."""
    complete = True
    for name in (*FOLDERS, *notes):
        path = root / name
        try:
            info = path.lstat()
        except FileNotFoundError:
            complete = False
            continue
        if name in FOLDERS:
            if not stat.S_ISDIR(info.st_mode) or os.path.lexists(path / ".obsidian"):
                raise VaultError("Unsafe workspace folder. Initialization stopped.")
        elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise VaultError("Unsafe workspace file. Initialization stopped.")
    return complete


def prepare_workspace():
    root = selected_workspace()
    if root is None:
        raise VaultError("No existing vault found. Set OMEGA_MEMORY_ROOT to <vault>/OMEGA Memory.")
    notes = initial_notes(Config.USER_NAME)
    _layout(root, notes)
    for folder in (root, *(root / name for name in FOLDERS)):
        with _directory(folder, create=True):
            pass
    for name, body in notes.items():
        path = root / name
        with _directory(path.parent) as directory:
            try:
                fd = os.open(path.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o600, dir_fd=directory)
            except FileExistsError:
                continue
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(body)
    if not _layout(root, notes):
        raise VaultError("Incomplete workspace. Review access permissions.")
    return root


def _markdown(root):
    """Yield entries with the containing directory pinned until the next iteration."""
    with _directory(root) as base:
        for directory, dirs, files, fd in os.fwalk(".", dir_fd=base, follow_symlinks=False):
            if directory != "." and (".obsidian" in dirs or ".obsidian" in files):
                dirs.clear()
                continue
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for name in files:
                if name.startswith(".") or not name.lower().endswith(".md"):
                    continue
                try:
                    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                except OSError:
                    continue
                if stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                    yield Path(directory) / name, fd


def workspace_status():
    root = selected_workspace()
    available = root is not None and root.is_dir()
    complete = available and _layout(root, initial_notes())
    count = sum(1 for _ in _markdown(root)) if available else 0
    mode = "read-only, dedicated workspace"
    if Config.VAULT_ALLOW_PERSONAL:
        mode += " (personal scope requires --personal)"
    return (f"Memory root: {root or 'not selected'}\n"
            f"Available: {'yes' if available else 'no'}\n"
            f"Initialized: {'yes' if complete else 'no'}\n"
            f"Dedicated Markdown notes: {count}\nAccess: {mode}")


_WORDS = re.compile(r"[^\W_]{3,}", re.UNICODE)
_COMMON_WORDS = set(
    ("about and are can could did does for from had has have how into our should "
     "that the their this was were what when where which who why will with would you your").split()
)
_MAX_NOTE_BYTES = 128 * 1024


def _terms(text: str) -> set[str]:
    return set(_WORDS.findall(text.casefold())) - _COMMON_WORDS


def note_context(root: Path, question: str, limit: int = 4, *, personal=False) -> tuple[str, list[str]]:
    from rag.ingest import chunk_text

    if root != selected_workspace() or root is None:
        raise VaultError("Retrieval outside the selected memory workspace is denied.")
    if personal:
        if not Config.VAULT_ALLOW_PERSONAL or not (Config.MEMORY_ROOT or Config.VAULT_DIR):
            raise VaultError("Personal vault access requires explicit configuration and authorization.")
        root = root.parent
    terms = _terms(question)
    if not terms:
        return "", []

    matches = []
    for relative, directory in _markdown(root):
        try:
            fd = os.open(relative.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(fd, "rb") as note:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    continue
                text = note.read(_MAX_NOTE_BYTES).decode("utf-8", errors="replace")
        except OSError:
            continue
        name = relative.as_posix()
        title_score = len(terms & _terms(relative.stem))
        for chunk in chunk_text(text):
            score = title_score * 2 + len(terms & _terms(chunk))
            if score:
                matches.append((score, name, chunk))
        matches.sort(key=lambda item: (-item[0], item[1]))
        del matches[limit:]

    names = []
    blocks = []
    for _, name, chunk in matches:
        if name not in names:
            names.append(name)
        blocks.append(f"[{names.index(name) + 1}] {name}\n{chunk}")
    return "\n\n".join(blocks), names
