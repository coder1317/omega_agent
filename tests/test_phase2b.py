"""Phase 2B uses isolated fixtures. No model output is executed."""
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock

import pytest

from capabilities.dev import _file_content
from config import Config
from core.agent import OmegaAgent
from core.vault import prepare_workspace, selected_workspace
from tools import desktop, edits, verification
from tools.file_io import save_report, safe_resolve
from tools.permissions import build_gate


def plan(*paths, command="pytest tests/test_widget.py"):
    return json.dumps({"summary": "fixture", "files": [{"path": p} for p in paths or ["widget.py"]],
                       "test_command": command})


@pytest.fixture
def project(monkeypatch, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setattr(Config, "VAULT_DIR", "")
    monkeypatch.setattr(Config, "CONFIRM_TOOLS", {"save_text", "run_command"})
    agent = OmegaAgent(confirm_fn=lambda *_: True)
    agent.engine.chat = Mock()
    agent.engine._request = Mock(side_effect=AssertionError("unexpected model request"))
    run = Mock(side_effect=AssertionError("unexpected process"))
    monkeypatch.setattr(subprocess, "run", run)
    return agent


def test_unavailable_target_before_generation(project):
    project.engine.chat.side_effect = [plan("todo.py", command="pytest tests/test_todo.py")]
    result = project.run("dev", "--here edit todo")
    assert "target missing" in result.error and not result.metadata["files_written"]
    assert result.metadata["preflight"]["target"] == "tests/test_todo.py"
    assert project.engine.chat.call_count == 1
    assert not Path("todo.py").exists()
    subprocess.run.assert_not_called()


def test_active_python_exact_target_and_approval(project, monkeypatch):
    Path("tests").mkdir()
    Path("tests/test_widget.py").write_text("# test fixture")
    monkeypatch.setattr(desktop.shutil, "which", lambda _: None)
    gate = Mock(return_value=True)
    project.registry.set_gate(build_gate(gate))
    project.engine.chat.side_effect = [plan(command="pytest -q tests/test_widget.py"), "x = 1"]
    subprocess.run.side_effect = None
    subprocess.run.return_value = subprocess.CompletedProcess([], 0, "", "")
    result = project.run("dev", "update widget")
    call = subprocess.run.call_args
    assert call.args[0][:-1] == [sys.executable, "-m", "pytest", "-q", "tests/test_widget.py"]
    assert call.kwargs["cwd"] == str(Path.cwd())
    name, args = gate.call_args.args
    assert name == "run_command" and args["interpreter"] == sys.executable
    assert args["command"] == "pytest -q tests/test_widget.py " + call.args[0][-1]
    assert not result.metadata["verified"] and result.metadata["command_executed"]


@pytest.mark.parametrize("missing", ["interpreter", "pytest", "source", "test", "runner"])
def test_missing_dependencies_block_writes(project, monkeypatch, missing):
    Path("tests").mkdir()
    dependency = "import definitely_missing_omega_fixture_222"
    Path("tests/test_widget.py").write_text(dependency if missing == "test" else "# fixture")
    command = "pytest tests/test_widget.py"
    if missing == "interpreter":
        monkeypatch.setattr(sys, "executable", "/definitely/not/python")
    if missing == "pytest":
        monkeypatch.setattr(verification.importlib.util, "find_spec", lambda _: None)
    if missing == "runner":
        command = "npm test"
        monkeypatch.setattr(desktop.shutil, "which", lambda _: None)
    project.engine.chat.side_effect = [plan(command=command), dependency]
    result = project.run("dev", "change widget")
    assert not result.success and not result.metadata["files_written"]
    assert "Missing" in result.error or "unavailable" in result.error
    assert not Path("widget.py").exists()
    subprocess.run.assert_not_called()


def test_isolation_no_inherited_tests_or_collisions(project):
    Path("tests").mkdir()
    Path("tests/test_widget.py").write_text("# unrelated parent suite")
    Path("widget.py").write_text("preserve me")
    project.engine.chat.side_effect = [plan(), plan(), "# draft one", plan(), "# draft two"]
    r = project.run("dev", "create a new application")
    assert not r.success and "target missing" in r.error
    assert not Path(r.metadata["project_dir"]).exists()
    paths = []
    for content in ("# draft one", "# draft two"):
        r = project.run("dev", "--source-only create an application")
        root = Path(r.metadata["project_dir"])
        paths.append(root)
        assert root.parent == Config.DATA_DIR / "generated"
        assert (root / "widget.py").read_text() == content
        assert not r.metadata["verified"] and not r.metadata["command_executed"]
        assert not r.metadata["task_complete"]
    assert paths[0] != paths[1] and Path("widget.py").read_text() == "preserve me"
    subprocess.run.assert_not_called()


def test_isolation_in_application_root_even_without_build_keyword(project, monkeypatch):
    monkeypatch.setattr(edits, "APP_ROOT", Path.cwd())
    assert edits.project("add a helper")[2]
    assert not edits.project("--here add a helper")[2]
    assert not desktop.save_text_result("unsafe.py", "content").success


def test_existing_long_file_edit_recovery_and_diff(project):
    path = Path("guide.md")
    original = b"before\r\n" + b"line\r\n" * 1500 + b"tail marker\n```py\npass\n```\n"
    path.write_bytes(original)
    path.chmod(0o640)
    project.engine.chat.side_effect = [plan("guide.md", command="ls"), '{"old":"before","new":"after"}']
    gate = Mock(return_value=True)
    project.registry.set_gate(build_gate(gate))
    subprocess.run.side_effect = None
    subprocess.run.return_value = subprocess.CompletedProcess([], 0, "", "")
    result = project.run("dev", "edit guide")
    assert result.metadata["files_written"] == 1
    assert path.read_bytes() == original.replace(b"before", b"after")
    assert path.stat().st_mode & 0o777 == 0o640
    assert "-before" in gate.call_args_list[0].args[1]["diff"]
    assert "before" not in Config.audit_path().read_text()
    key = result.metadata["recovery"][0]
    backup = Config.DATA_DIR / "recovery" / key / "0"
    assert backup.read_bytes() == original and backup.stat().st_mode & 0o777 == 0o600
    assert safe_resolve(str(backup)) is None
    gate.return_value = False
    with pytest.raises(edits.EditError):
        edits.recover(project.registry, key)
    assert path.read_bytes().startswith(b"after")
    gate.return_value = True
    redo = edits.recover(project.registry, key)
    assert path.read_bytes() == original
    path.write_text("manual changes")
    with pytest.raises(edits.EditError, match="changed"):
        edits.recover(project.registry, redo)
    assert path.read_text() == "manual changes"


def test_second_denial_no_partial_batch(project):
    project.registry.set_gate(lambda name, args: (args["path"] != "b.txt", "decision"))
    project.engine.chat.side_effect = [plan("a.txt", "b.txt", command="ls"), "one", "two"]
    r = project.run("dev", "edit project")
    assert "denied" in r.error and not r.metadata["files_written"]
    assert not Path("a.txt").exists() and not Path("b.txt").exists()
    subprocess.run.assert_not_called()


def test_interrupted_commit_rolls_back(project, monkeypatch):
    for name in ("a.txt", "b.txt"):
        Path(name).write_text("old")
    batch = edits.Batch(Path.cwd(), ["a.txt", "b.txt"])
    for name in batch.before:
        batch.stage(name, "new")
    original = os.replace

    def interrupt(src, dest):
        if dest.name == "b.txt":
            raise OSError("interrupted")
        original(src, dest)

    monkeypatch.setattr(os, "replace", interrupt)
    with pytest.raises(OSError):
        batch.commit()
    assert Path("a.txt").read_text() == Path("b.txt").read_text() == "old"
    assert batch.recovery


def test_concurrent_edit_and_test_change(project):
    Path("widget.py").write_text("before")
    Path("tests").mkdir()
    test = Path("tests/test_widget.py")
    test.write_text("original")
    for path in (Path("widget.py"), test):
        def gate(name, args):
            path.write_text("user update")
            return True, "allowed"
        project.registry.set_gate(gate)
        project.engine.chat.side_effect = [plan(), '{"old":"before","new":"after"}']
        r = project.run("dev", "edit widget")
        assert "changed" in r.error and path.read_text() == "user update"
        Path("widget.py").write_text("before")
        assert not r.metadata["files_written"]
    subprocess.run.assert_not_called()


@pytest.mark.parametrize("path", [".env", ".git/config", "tests/test_app.py", "conftest.py",
                                  "keys/id_rsa", "credentials.json", "../escape", "a.test.js"])
def test_protected_paths(project, path):
    project.engine.chat.side_effect = [plan(path, command="ls")]
    result = project.run("dev", "edit file")
    assert not result.success and not result.metadata["files_written"]
    assert project.engine.chat.call_count == 1
    assert not desktop.save_text_result(path, "unsafe").success


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "binary", "utf8", "oversize", "read_error"])
def test_invalid_original_preserved(project, kind, monkeypatch):
    path = Path("item")
    src = Path("src")
    src.write_bytes(b"original")
    if kind == "symlink":
        path.symlink_to(src)
    elif kind == "hardlink":
        os.link(src, path)
    else:
        path.write_bytes({"binary": b"\0", "utf8": b"\xff", "oversize": b"x"*1048577,
                          "read_error": b"original"}[kind])
    original = path.read_bytes()
    with monkeypatch.context() as m:
        if kind == "read_error":
            opener = Path.open
            def refuse(self, *a, **kw):
                if self.name == "item":
                    raise PermissionError
                return opener(self, *a, **kw)
            m.setattr(Path, "open", refuse)
        project.engine.chat.side_effect = [plan("item", command="ls"), "replacement"]
        result = project.run("dev", "edit item")
    assert not result.metadata["files_written"] and path.read_bytes() == original


def test_fences_and_nonunique_edits():
    markdown = "Intro\n```py\npass\n```\nTail"
    assert _file_content(markdown) == markdown
    with pytest.raises(edits.EditError):
        _file_content("```py\npartial")
    for raw in ("short", '{"old":"x","new":"z"}', '{"old":"absent","new":"z"}'):
        with pytest.raises(edits.EditError):
            edits.replace_once("x x", raw)


def test_demo_not_interactive_even_if_unit_tests_pass(project):
    Path("tests").mkdir()
    Path("tests/test_widget.py").write_text("# fixture")
    project.engine.chat.side_effect = [plan(), '# Simple demo\nprint("sample")']
    def runner(argv, **kw):
        Path(argv[-1].split("=", 1)[1]).write_text(
            '<testsuite tests="1" failures="0" errors="0" skipped="0">'
            '<testcase classname="tests.test_widget" name="test_helper"/></testsuite>')
        return subprocess.CompletedProcess(argv, 0, "", "")
    subprocess.run.side_effect = runner
    r = project.run("dev", "--here implement an interactive application")
    assert r.metadata["files_written"] == 1 and r.metadata["tests_executed"]
    assert r.metadata["verification_succeeded"]
    assert not r.metadata["task_complete"] and not r.metadata["requirements_verified"]
    assert not r.metadata["verified"] and not r.success


def test_dedicated_workspace_is_idempotent_and_separate(project, monkeypatch):
    assert selected_workspace() is None
    (Path.cwd() / ".obsidian").mkdir()
    monkeypatch.setattr(Config, "MEMORY_ROOT", str(Path.cwd() / "OMEGA Memory"))
    workspace = prepare_workspace()
    assert selected_workspace() == workspace
    assert len(list(workspace.rglob("*.md"))) == 14
    note = workspace / "00 Inbox" / "note.md"
    note.write_text("fixture only")
    assert prepare_workspace() == workspace and note.read_text() == "fixture only"
    assert not desktop.save_text_result(str(note), "replace").success
    assert not desktop.delete_file_result(str(note)).success
    other = Path.cwd() / "other"
    monkeypatch.setattr(Config, "VAULT_DIR", str(other))
    assert selected_workspace() == workspace and prepare_workspace() == workspace and not other.exists()


def test_reports_and_direct_save_cannot_overwrite(project):
    out = save_report("first", "name")
    assert out and save_report("second", "name") is None and out.read_text() == "first"
    assert save_report("escape", "../outside") is None
    assert not desktop.save_text_result(str(out), "overwritten").success
    assert out.read_text() == "first"


def test_manual_model_switch_never_persists_or_changes_routing(project, monkeypatch):
    import main
    names = ["hermes3:3b", "lfm3:1.7b", "nemotron-3-nano:4b"]
    monkeypatch.setattr(project.engine, "list_models", lambda: names)
    save = Mock(side_effect=AssertionError("unexpected dotenv write"))
    monkeypatch.setattr(main, "_update_env", save)
    monkeypatch.setattr(main.Prompt, "ask", lambda *a, **kw: "0")
    assert main._pick_model(project) == names[0]
    for model in names:
        assert project.switch_model(model)
        assert model in project.run("chat", "Which model are you using?").output
    save.assert_not_called()


def test_no_test_substitution_at_final_gate(project):
    Path("tests").mkdir()
    test = Path("tests/test_widget.py")
    test.write_text("# initial")
    def gate(name, args):
        if name == "run_command":
            test.write_text("# substituted")
        return True, "approved"
    project.registry.set_gate(gate)
    project.engine.chat.side_effect = [plan(), "x = 1"]
    result = project.run("dev", "edit widget")
    assert not result.metadata["command_executed"] and not result.metadata["verified"]
    subprocess.run.assert_not_called()


def test_linked_test_and_invalid_working_dir(project):
    p = json.loads(plan())
    info, target = verification.preflight(p, Path.cwd() / "missing")
    assert info["blocking"] and target is None
    Path("tests").mkdir()
    Path("real.py").write_text("# fixture")
    Path("tests/test_widget.py").symlink_to("../real.py")
    info, target = verification.preflight(p, Path.cwd())
    assert info["blocking"] and target is None


def test_incomplete_python_and_whole_replacement_refused(project):
    project.engine.chat.side_effect = [plan(command="ls"), "def incomplete("]
    result = project.run("dev", "edit widget")
    assert not result.metadata["files_written"] and not Path("widget.py").exists()
    Path("widget.py").write_text("x=1\n" * 200)
    project.engine.chat.side_effect = [plan(command="ls"), "x=2"]
    result = project.run("dev", "edit widget")
    assert "exact JSON edit" in result.error
    assert Path("widget.py").read_text() == "x=1\n" * 200
    subprocess.run.assert_not_called()
