"""Small, reviewable text changes with optimistic concurrency and private recovery."""
import difflib
import json
import os
import re
import stat
import tempfile
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from config import Config
from tools.file_io import in_vault
from tools.result import ToolResult

APP_ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 1_048_576


class EditError(Exception):
    """Safe to show to the user."""


def private_dir(name):
    path = Config.DATA_DIR.absolute() / name
    if path.resolve() != path:
        raise EditError("Workspace links are not allowed.")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.stat().st_mode & 0o077:
        raise EditError("Workspace directory must be private (mode 0700).")
    return path


def project(task):
    flag, _, rest = task.strip().partition(" ")
    explicit = flag in ("--new", "--here")
    if explicit:
        task = rest.strip()
    if not task:
        raise EditError("Provide a development request.")
    cwd = Path.cwd()
    create = re.search(r"\b(build|create|scaffold|develop|make|generate)\b.*\b(app|application|project|game|bot|website|program|script)\b", task, re.I)
    if flag == "--new" or (flag != "--here" and (cwd.is_relative_to(APP_ROOT) or create)):
        return task, private_dir("generated") / uuid4().hex[:16], True
    return task, cwd, False


def checked_path(root, relative):
    p = Path(relative)
    lower = p.name.lower()
    if (not p.parts or p.is_absolute() or ".." in p.parts or str(p) != relative
            or not relative.isprintable() or relative.startswith(("@", "~"))
            or any(part.startswith(".") or part.lower() in {
                "tests", "test", "__tests__", "node_modules", "venv", "__pycache__"
            } for part in p.parts)
            or lower.startswith(("test_", "id_rsa", "id_ed25519", "credentials", "secrets"))
            or lower.endswith(("_test.py", ".pem", ".key", ".p12", ".pfx", ".env"))
            or ".test." in lower or ".spec." in lower
            or lower in {"conftest.py", "pytest.ini", "pytest.py", "sitecustomize.py",
                         "usercustomize.py", "pyproject.toml", "setup.cfg", "tox.ini"}):
        raise EditError("Protected or invalid destination. No changes applied.")
    path = root / p
    vault = Config.DATA_DIR / "Obsidian"
    protected = [vault, Config.DATA_DIR / "recovery"]
    if Config.VAULT_DIR:
        protected.append(Path(Config.VAULT_DIR).expanduser())
    if path.resolve() != path or in_vault(path) or any(path.is_relative_to(d.resolve()) for d in protected):
        raise EditError("Linked or protected destination.")
    for parent in path.parents:
        if parent.exists() and not parent.is_dir():
            raise EditError("Invalid parent directory.")
        if parent == root:
            break
    return path


def snapshot(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_BYTES
            or info.st_mode & 0o7000):
        raise EditError("Destination is linked, non-regular, privileged or too large.")
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES or b"\0" in data:
        raise EditError("Refusing binary or oversized content.")
    try:
        data.decode("utf-8")
    except UnicodeError:
        raise EditError("Existing file is not UTF-8.") from None
    return (data, stat.S_IMODE(info.st_mode), info.st_ino, info.st_mtime_ns)


def replace_once(original, raw):
    try:
        change = json.loads(raw)
        old, new = change["old"], change["new"]
    except (ValueError, KeyError, TypeError):
        raise EditError("Expected one exact JSON edit. Original preserved.") from None
    if (not isinstance(old, str) or not isinstance(new, str) or not old.strip()
            or not new.strip() or old == new or old not in original[:6000] or original.count(old) != 1):
        raise EditError("Edit must change one unique, nonempty block.")
    if len(original) > 500 and len(old) - len(new) > len(original) // 2:
        raise EditError("Edit would remove most of the file. Request smaller changes.")
    return original.replace(old, new, 1)


def atomic(path, data, mode, before):
    """Install complete bytes. A new destination must still be absent."""
    if path.resolve() != path:
        raise EditError("Linked destination.")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            os.fchmod(stream.fileno(), mode)
            stream.flush()
            os.fsync(stream.fileno())
        if path.resolve() != path or snapshot(path) != before:
            raise EditError("Destination changed during review.")
        if before is None:
            os.link(temp, path)
        else:
            os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


class Batch:
    def __init__(self, root, files):
        self.root = root
        self.before = {name: snapshot(checked_path(root, name)) for name in files}
        self.pending = {}
        self.recovery = None

    def stage(self, path, content):
        data = content.encode("utf-8")
        if path not in self.before or len(data) > MAX_BYTES or b"\0" in data:
            raise EditError("Invalid staged content.")
        self.pending[path] = data
        return ToolResult("save_text", "success", "Staged for commit.")

    def preview(self, path, content):
        before = self.before[path]
        old = before[0].decode() if before else ""
        lines = difflib.unified_diff(old.splitlines(True), content.splitlines(True),
                                     fromfile=path, tofile=path)
        diff = "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
                       for line in lines)
        if len(diff) > 24000:
            raise EditError("Diff too large to review. Request a smaller change.")
        return diff

    def check(self):
        for name, before in self.before.items():
            if snapshot(checked_path(self.root, name)) != before:
                raise EditError("Destination changed since generation began.")

    def installed(self):
        return all((current := snapshot(checked_path(self.root, name))) and current[0] == data
                   for name, data in self.pending.items())

    def commit(self, new=False):
        self.check()
        if self.pending.keys() != self.before.keys():
            raise EditError("Incomplete batch. No files written.")
        if new:
            self.root.mkdir(mode=0o700, exist_ok=False)
        existing = [n for n in self.pending if self.before[n] is not None]
        if existing:
            directory = private_dir("recovery") / uuid4().hex
            directory.mkdir(mode=0o700)
            entries = []
            for i, name in enumerate(existing):
                data, mode, *_ = self.before[name]
                atomic(directory / str(i), data, 0o600, None)
                entries.append(dict(name=name, mode=mode, original=sha256(data).hexdigest(),
                                    installed=sha256(self.pending[name]).hexdigest()))
            manifest = json.dumps(dict(root=str(self.root), entries=entries)).encode()
            atomic(directory / "manifest.json", manifest, 0o600, None)
            self.recovery = directory.name
        applied = []
        try:
            for name, data in self.pending.items():
                path = checked_path(self.root, name)
                before = self.before[name]
                atomic(path, data, before[1] if before else 0o600, before)
                applied.append((name, path))
        except BaseException:
            for name, path in reversed(applied):
                current = snapshot(checked_path(self.root, name))
                if current and current[0] == self.pending[name]:
                    old = self.before[name]
                    if old is None:
                        path.unlink()
                    else:
                        atomic(path, old[0], old[1], current)
            raise


def recover(registry, key):
    """Restore only unchanged replacements, after the same save permissions."""
    if not re.fullmatch("[a-f0-9]{32}", key):
        raise EditError("Expected a recovery ID.")
    directory = private_dir("recovery") / key
    if directory.resolve() != directory:
        raise EditError("Invalid recovery location.")
    manifest = json.loads(snapshot(directory / "manifest.json")[0])
    root = Path(manifest["root"])
    if root != Path.cwd() and root.parent != Config.DATA_DIR / "generated":
        raise EditError("Run recovery from the original project.")
    entries = manifest["entries"]
    batch = Batch(root, [entry["name"] for entry in entries])
    view = registry.for_project(batch)
    for i, entry in enumerate(entries):
        name = entry["name"]
        current = batch.before[name]
        original = snapshot(directory / str(i))[0]
        if sha256(original).hexdigest() != entry["original"]:
            raise EditError("Damaged recovery copy.")
        if current and current[0] == original:
            del batch.before[name]
            continue
        if not current or sha256(current[0]).hexdigest() != entry["installed"]:
            raise EditError("File changed after the edit. Recovery refused.")
        result = view.execute_result("save_text", {"path": name, "content": original.decode()})
        if not result.success:
            raise EditError(f"Recovery {result.status}.")
    batch.commit()
    return batch.recovery
