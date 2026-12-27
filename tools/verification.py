"""Conservative evidence for explicitly targeted, approved pytest checks."""
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import importlib.util
import os
import shutil
import sys
import re
import tempfile

from tools.result import ToolResult


@dataclass(frozen=True)
class TestTarget:
    path: Path
    digest: bytes


def pytest_args(command):
    parts = command.split()
    if parts[:3] == ["python3", "-m", "pytest"]:
        return parts[3:]
    if parts[:1] == ["pytest"]:
        return parts[1:]
    return None


def _digest(path):
    try:
        with path.open("rb") as stream:
            data = stream.read(1048577)
        return sha256(data).digest() if len(data) <= 1048576 else None
    except OSError:
        return None


def preflight(plan, root, *, new=False):
    """Inspect the approved scope. No imports from the project, test collection or execution."""
    command = plan["test_command"]
    args = pytest_args(command)
    info = {"runner": "pytest" if args is not None else "other",
            "cwd": str(root), "project": "new" if new else "existing",
            "supported": False, "blocking": True}
    def finish(reason, target=None, blocking=True):
        info.update(reason=reason, supported=target is not None, blocking=blocking)
        return info, target

    base = root.parent if new else root
    if (root.resolve() != root or not base.is_dir() or not os.access(base, os.R_OK | os.X_OK | os.W_OK)
            or (new and root.exists())):
        return finish("Invalid or inaccessible project directory.")
    if args is None:
        binary = command.split()[0]
        if not shutil.which(binary):
            return finish("Verification executable unavailable.")
        # Explicitly approved observations are useful, but cannot prove functionality.
        if command in ("ls", "pwd") or command.startswith("echo ") or re.fullmatch(
                r"grep [\w]+[\w.-]* [\w./-]+", command):
            if binary == "grep":
                name = command.split()[-1]
                if name not in [f["path"] for f in plan["files"]]:
                    return finish("Text check must target a planned file.")
            return finish("Limited observation only. Functionality will remain unverified.", blocking=False)
        return finish("Unsupported verification method.")
    info["interpreter"] = sys.executable
    problems = []
    if not sys.executable or not os.access(sys.executable, os.X_OK) or not Path(sys.executable).is_file():
        problems.append("Active Python executable unavailable.")
    if importlib.util.find_spec("pytest") is None:
        problems.append("Missing dependency: pytest in the active Python environment.")
    if any((root / p).exists() for p in ("pytest.py", "pytest")):
        problems.append("Local pytest shadowing is unsafe.")
    paths = [s for s in args if s not in ("-q", "-v", "-x", "--disable-warnings")]
    if len(paths) != 1 or not re.fullmatch(r"(?:[\w-]+/)*test_\w+\.py", paths[0]):
        return finish(" ".join(problems + ["Unsupported pytest scope. Name one existing test module."]))
    path = root / paths[0]
    info["target"] = paths[0]
    if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
        problems.append(f"Approved test target missing or linked: {paths[0]}.")
    if problems:
        return finish(" ".join(problems))
    files = plan["files"]
    source = root / files[0]["path"]
    if (len(files) != 1 or source.suffix != ".py" or source.stem.startswith("test_")
            or path.stem != "test_" + source.stem or source.resolve() != source):
        return finish("Test target does not match one approved Python source file.")
    with path.open("rb") as stream:
        data = stream.read(1048577)
    if len(data) > 1048576:
        return finish("Test target unreadable or too large.")
    digest = sha256(data).digest()
    missing = missing_imports(data, root, files)
    if missing:
        return finish("Missing test dependencies: " + ", ".join(missing))
    return finish("Scoped pytest check available.", TestTarget(path, digest), blocking=False)


def missing_imports(source, root, files):
    """Best effort for unconditional top-level imports, without importing generated code."""
    import ast
    try:
        module = ast.parse(source)
    except (ValueError, SyntaxError):
        return []
    names = set()
    for node in module.body:
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            names.add(node.module.split(".")[0])
    local = {Path(f["path"]).stem for f in files}
    return sorted(name for name in names - local - sys.stdlib_module_names
                  if not (root / name).is_dir() and not (root / (name + ".py")).is_file()
                  and importlib.util.find_spec(name) is None)[:12]


def approved_target(plan):
    return preflight(plan, Path.cwd())[1]


def unchanged(target):
    return (target is None or (target.path.resolve() == target.path and target.path.is_file()
            and target.path.stat().st_nlink == 1 and _digest(target.path) == target.digest))


def _report(path, target):
    """Parse a bounded, fresh JUnit report. Reject missing or contradictory evidence."""
    from xml.etree import ElementTree as ET

    try:
        if path.is_symlink() or not path.is_file():
            return "missing_report", 0
        with path.open("rb") as stream:
            data = stream.read(1048577)
        if len(data) > 1048576 or b"<!" in data or b"\x00" in data:
            return "invalid_report", 0
        root = ET.fromstring(data)
        suites = list(root) if root.tag == "testsuites" else [root]
        if len(suites) != 1 or suites[0].tag != "testsuite":
            return "invalid_report", 0
        suite = suites[0]
        cases = suite.findall("testcase")
        if int(suite.attrib["tests"]) != len(cases):
            return "invalid_report", 0
        if not cases:
            return "zero_tests", 0
        if any(int(suite.attrib[k]) for k in ("failures", "errors", "skipped")):
            return "failed_or_skipped", max(0, len(cases) - int(suite.attrib["skipped"]))
        for case in cases:
            if (target.path.stem not in case.get("classname", "").split(".")
                    or not case.get("name") or any(c.tag in {"failure", "error", "skipped"} for c in case)):
                return "invalid_report", 0
        return "passed", len(cases)
    except (ET.ParseError, ValueError, OSError, KeyError, LookupError):
        return "invalid_report", 0


def verify(registry, command: str, target: TestTarget | None) -> tuple[ToolResult, dict]:
    """Run once through the registry. The gate sees the exact command including report path."""
    pytest = pytest_args(command) is not None
    with tempfile.TemporaryDirectory(prefix="omega-check-") as directory:
        report = Path(directory) / "result.xml"
        actual = f"{command} --junitxml={report}" if target else command
        result = registry.execute_result("run_command", {"command": actual})
        passed = 0
        tests_run = None
        if pytest and result.exit_code == 5:
            tests_run = 0
            reason = "zero_tests"
        elif not result.success or result.exit_code != 0:
            reason = result.status
            if target and result.exit_code == 1 and unchanged(target):
                evidence, count = _report(report, target)
                if evidence == "failed_or_skipped":
                    tests_run = count
        elif not pytest:
            reason = "unsupported_check"
        elif target is None:
            reason = "unconfirmed_scope"
        elif not unchanged(target):
            reason = "changed_test"
        else:
            reason, count = _report(report, target)
            if reason in ("passed", "failed_or_skipped", "zero_tests"):
                tests_run = count
            if reason == "passed":
                passed = count
    facts = result.facts()
    facts.update(runner="pytest" if pytest else "other", evidence=reason, passed=passed, tests_run=tests_run,
                 executed=result.exit_code is not None or result.status == "timed_out")
    return result, facts
