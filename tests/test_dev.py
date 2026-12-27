"""Tests for hybrid model routing, project intelligence, and the dev loop."""

import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from capabilities.base import Result
from capabilities.dev import DevCapability, _file_content, _parse_plan, _validate_plan
from config import Config
from core.engine import OllamaEngine
from core.project import profile_summary, save_profile, scan_project
from tools.registry import ToolRegistry
from tools.result import ToolResult


# -- hybrid model routing ---------------------------------------------------

def test_routing_config_parses_json(monkeypatch):
    monkeypatch.setattr(Config, "MODEL_ROUTING", {"code_write": "big:model", "default": "tiny:model"})
    from core.agent import OmegaAgent
    agent = OmegaAgent(model="m")
    assert agent.capabilities["code_write"].model is None  # set per-run
    monkeypatch.setattr(agent.engine, "chat", Mock(return_value="sample"))
    agent.run("code_write", "write a function", history=[])
    assert agent.engine.chat.call_args.kwargs["model"] == "big:model"
    assert agent.capabilities["code_write"].model == "big:model"


def test_routing_default_key_applies_to_unlisted(monkeypatch):
    monkeypatch.setattr(Config, "MODEL_ROUTING", {"default": "tiny:model"})
    from core.agent import OmegaAgent
    agent = OmegaAgent(model="m")
    monkeypatch.setattr(agent.search, "ground", Mock(return_value=("", [])))
    monkeypatch.setattr(agent.engine, "chat", Mock(return_value="answer"))
    agent.run("research", "q", history=[])
    assert agent.engine.chat.call_args.kwargs["model"] == "tiny:model"
    assert agent.capabilities["research"].model == "tiny:model"


def test_engine_chat_honors_model_override(monkeypatch):
    e = OllamaEngine(model="m1", url="http://test.local:11434", timeout=5)
    captured = {}

    class R:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": "ok"}}

    def post(url, json, timeout):
        captured["payload"] = json
        return R()

    monkeypatch.setattr(e, "_http_post", post)
    e.chat("sys", "hi", model="m2")
    assert captured["payload"]["model"] == "m2"


# -- project intelligence ----------------------------------------------------

def test_scan_project_detects_shape(tmp_path):
    (tmp_path / "main.py").write_text("print('hi')\n")
    (tmp_path / "requirements.txt").write_text("rich\n")
    t = tmp_path / "tests"
    t.mkdir()
    (t / "test_main.py").write_text("def test_x(): pass\n")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "junk.py").write_text("x")
    profile = scan_project(tmp_path)
    assert "main.py" in profile["entry_points"]
    assert "requirements.txt" in profile["key_files"]
    assert profile["test_command"] == "pytest tests"
    assert "python" in profile["languages"]
    assert not any(".venv" in f for f in profile["files"])
    assert "test_main.py" in " ".join(profile["test_files"])


def test_profile_persist_and_load(tmp_path, monkeypatch):
    monkeypatch.setattr(Config, "DATA_DIR", tmp_path / "omega-data")
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "app.py").write_text("x=1\n")
    profile = scan_project(tmp_path / "pkg")
    path = save_profile(profile)
    assert path.name == "summary.md"
    assert "# Project profile: pkg" in path.read_text()
    from core.project import load_profile
    assert load_profile(tmp_path / "pkg")["root"] == str((tmp_path / "pkg").resolve())


# -- dev loop: plan parsing ---------------------------------------------------

def test_parse_plan_handles_fences():
    raw = '```json\n{"summary": "s", "files": [{"path": "a.py", "reason": "r"}], "test_command": "pytest"}\n```'
    plan = _parse_plan(raw)
    assert plan["summary"] == "s"


def test_validate_plan_rejects_escape():
    assert _validate_plan({"summary": "s", "files": [{"path": "../etc/x", "reason": ""}],
                           "test_command": "pytest"}) is not None
    assert _validate_plan({"summary": "s", "files": [], "test_command": "pytest"}) is not None
    assert _validate_plan({"summary": "s", "files": [{"path": "a.py", "reason": "r"}],
                           "test_command": "pytest"}) is None


def test_file_content_strips_fence():
    assert _file_content("```python\nx = 1\n```") == "x = 1"
    assert _file_content("x = 1") == "x = 1"


def test_tests_passed_requires_real_evidence():
    from capabilities.dev import _tests_passed
    assert _tests_passed(dict(runner="pytest", status="success", exit_code=0, evidence="passed", passed=3))
    assert not _tests_passed("3 passed in 0.1s")
    assert not _tests_passed("")  # empty is not evidence
    assert not _tests_passed("'pytest' is not installed.")
    assert not _tests_passed("(no output, exit 1)")
    assert not _tests_passed("[exit 1] 1 failed")


# -- dev loop: end to end with fakes ------------------------------------------

class FakeEngine:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []
        self._last_done = ""
        self.model = "fake"

    def chat(self, system, message, **kw):
        self.calls.append({"system": system, "message": message})
        return self.replies.pop(0)


@pytest.fixture(autouse=True)
def dev_workspace(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


def make_registry(tmp_path, test_outputs):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_helper.py").write_text("# pre-existing test fixture")
    reg = ToolRegistry()
    reg.set_gate(lambda tool, args: (True, "test-auto"))
    from tools.desktop import save_text_result
    reg.register("save_text", "d", {"type": "object", "properties": {"path": {}, "content": {}}},
                 save_text_result)
    outs = list(test_outputs)
    def check(command):
        code, text = outs.pop(0)
        assert command.startswith("pytest tests/test_helper.py --junitxml=")
        if code == 0:
            cases = "".join(f'<testcase name="test_{i}" classname="tests.test_helper"/>' for i in range(3))
            Path(command.split("--junitxml=")[1]).write_text(
                f'<testsuite tests="3" errors="0" failures="0" skipped="0">{cases}</testsuite>')
        return ToolResult.process("run_command", code, text)

    reg.register("run_command", "d", {"type": "object", "properties": {"command": {}}}, check)
    return reg


PLAN = json.dumps({
    "summary": "add helper",
    "files": [{"path": "helper.py", "reason": "new helper"}],
    "test_command": "pytest tests/test_helper.py",
})


def test_dev_loop_success_on_first_attempt(tmp_path):
    engine = FakeEngine([PLAN, "x = 1\n"])
    reg = make_registry(tmp_path, [(0, "3 passed in 0.1s")])
    cap = DevCapability(engine=engine, registry=reg, confirm_plan=lambda p: True)
    result = cap.run("add helper module")
    assert isinstance(result, Result) and result.success
    assert result.metadata["verified"] is True
    assert (tmp_path / "helper.py").read_text() == "x = 1"
    assert "3 passed" in result.output


def test_dev_loop_retries_then_succeeds(tmp_path):
    engine = FakeEngine([PLAN, "x = 1\n",
                         json.dumps({"summary": "fix", "files": [{"path": "helper.py", "reason": "bug"}],
                                     "test_command": "pytest tests/test_helper.py"}),
                         json.dumps({"old": "x = 1", "new": "x = 2"})])
    reg = make_registry(tmp_path, [(1, "[exit 1] 1 failed"), (0, "3 passed in 0.1s")])
    cap = DevCapability(engine=engine, registry=reg, confirm_plan=lambda p: True)
    result = cap.run("add helper module")
    assert result.success and result.metadata["attempts"] == 2
    assert len(engine.calls) == 4  # plan, write, replan, rewrite


def test_dev_loop_reports_honest_failure(tmp_path):
    engine = FakeEngine([PLAN, "x = 1\n",
                         json.dumps({"summary": "fix", "files": [{"path": "helper.py", "reason": "bug"}],
                                     "test_command": "pytest tests/test_helper.py"}),
                         json.dumps({"old": "x = 1", "new": "x = 2"})])
    reg = make_registry(tmp_path, [(1, "[exit 1] 1 failed"), (1, "[exit 1] still failing")])
    cap = DevCapability(engine=engine, registry=reg, confirm_plan=lambda p: True)
    result = cap.run("add helper module")
    assert not result.success
    assert "Tests still failing after 2 attempt(s)" in result.error
    assert "still failing" in result.error


def test_dev_loop_rejection_writes_nothing(tmp_path):
    engine = FakeEngine([PLAN])
    reg = make_registry(tmp_path, [])
    cap = DevCapability(engine=engine, registry=reg, confirm_plan=lambda p: False)
    result = cap.run("add helper module")
    assert not result.success and "rejected" in result.error
    assert not (tmp_path / "helper.py").exists()


def test_dev_loop_bad_plan_json(tmp_path):
    cap = DevCapability(engine=FakeEngine(["not json at all"]), registry=make_registry(tmp_path, []))
    result = cap.run("task")
    assert not result.success and "plan" in result.error.lower()


def test_denied_command_is_not_test_evidence():
    from capabilities.dev import _tests_passed

    assert not _tests_passed("PERMISSION DENIED: 'run_command' was not executed")
    assert not _tests_passed("ERROR: tool 'run_command' raised RuntimeError")
