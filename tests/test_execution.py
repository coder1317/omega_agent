"""Deterministic checks for status loss between subprocess, registry and capability."""
import json
from pathlib import Path
import subprocess
from unittest.mock import Mock

import pytest

from config import Config
from core.agent import OmegaAgent


def plan(command="pytest tests/test_widget.py", path="widget.py"):
    return json.dumps({"summary": "widget", "files": [{"path": path}], "test_command": command})


@pytest.fixture
def agent(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("tests").mkdir()
    Path("tests/test_widget.py").write_text("fixture only")
    monkeypatch.setattr("tools.desktop.shutil.which", lambda binary: "/fake/" + binary)
    a = OmegaAgent(confirm_fn=lambda *_: True)
    a.engine.chat = Mock(side_effect=[plan(), "# generated text", "no repair"])
    a.engine._request = Mock(side_effect=AssertionError("unexpected inference"))
    return a


@pytest.mark.parametrize("case,status", [
    ("long", "failed"), ("misleading", "failed"), ("missing", "unknown"),
    ("denied", "denied"), ("timeout", "timed_out"),
])
def test_dev_never_verifies_failed_or_unknown(agent, monkeypatch, case, status):
    run = Mock(return_value=subprocess.CompletedProcess([], 1, "3 passed" + "x"*6000 if case == "long" else "3 passed", ""))
    monkeypatch.setattr("tools.desktop.subprocess.run", run)
    if case == "missing":
        agent.registry.register("run_command", "", {}, lambda command: "3 passed in 0.1s")
    if case == "timeout":
        run.side_effect = subprocess.TimeoutExpired("pytest", 30)
    if case == "denied":
        agent.registry.set_gate(lambda name, args: (name != "run_command", "blocked"))
    result = agent.run("dev", "change widget")
    assert not result.metadata.get("verified"), result.metadata
    assert result.metadata["verified"] is False
    assert result.metadata["checks"][0]["status"] == status
    if case == "denied":
        run.assert_not_called()


def call(name="run_command", **args):
    return {"message": {"tool_calls": [{"function": {"name": name, "arguments": args}}]}}


def test_denial_and_model_claim(agent):
    gate = Mock(return_value=(False, "no"))
    agent.registry.set_gate(gate)
    agent.engine._request = Mock(side_effect=[
        call(command="pwd"), call(command="pwd"), {"message": {"content": "Everything completed!"}}])
    result = agent.run("jarvis", "check directory")
    assert gate.call_count == 1
    assert not result.success and "denied" in result.error.lower()
    assert "Everything completed" not in result.output
    assert not agent.memory.messages


@pytest.mark.parametrize("code,out,err,expected,truncated", [
    (0, "normal", "", "success", False),
    (1, "failed", "", "failed", False),
    (1, "everything passed successfully!", "", "failed", False),
    (0, "", "", "success", False),
    (0, "result", "warning", "success", False),
    (None, "success", "", "unknown", False),
    (1, "x"*9000, "", "failed", True),
    (1, "3 passed", "y"*9000, "failed", True),
    (0, "ERROR: failed [exit 1]", "timeout", "success", False),
], ids=["zero", "one", "misleading", "empty", "warnings", "unknown", "long_out", "long_err", "marker"])
def test_process_status(agent, monkeypatch, code, out, err, expected, truncated):
    mock = Mock(return_value=subprocess.CompletedProcess([], code, out, err))
    monkeypatch.setattr("tools.desktop.subprocess.run", mock)
    result = agent.registry.execute_result("run_command", {"command": "pwd"})
    assert result.status == expected and result.exit_code == code
    assert result.success == (code == 0)
    assert result.output == out[:4000] and result.error == err[:1500]
    assert result.truncated == truncated
    assert len(result.render()) <= 4000
    assert mock.call_count == 1
    if code == 1:
        assert result.render().endswith("[exit 1]")


@pytest.mark.parametrize("exc,status", [
    (subprocess.TimeoutExpired("pwd", 30), "timed_out"),
    (FileNotFoundError(), "unavailable"), (RuntimeError("PRIVATE"), "failed"),
    (PermissionError(), "denied"),
])
def test_process_exceptions(agent, monkeypatch, exc, status):
    monkeypatch.setattr("tools.desktop.subprocess.run", Mock(side_effect=exc))
    result = agent.registry.execute_result("run_command", {"command": "pwd"})
    assert result.status == status and not result.success
    assert result.exit_code is None and "PRIVATE" not in result.error


@pytest.mark.parametrize("name,args,status", [
    ("run_command", {}, "invalid"), ("run_command", {"command": 42}, "invalid"),
    ("run_command", ["x"], "invalid"), ("not_a_tool", {}, "unavailable"),
])
def test_invalid_before_authorization(agent, name, args, status):
    gate = Mock()
    agent.registry.set_gate(gate)
    assert agent.registry.execute_result(name, args).status == status
    gate.assert_not_called()


def test_compatibility_same_gate_and_bounded_text(agent, monkeypatch):
    run = Mock(return_value=subprocess.CompletedProcess([], 1, "x"*5000, ""))
    monkeypatch.setattr("tools.desktop.subprocess.run", run)
    gate = Mock(return_value=(True, "yes"))
    agent.registry.set_gate(gate)
    agent.registry.max_chars = 25
    text = agent.registry.execute("run_command", {"command": "pwd"})
    assert isinstance(text, str) and len(text) == 25 and text.endswith("[exit 1]")
    assert gate.call_count == run.call_count == 1


def junit(cases, count=1, skipped=0):
    return (f'<testsuites><testsuite tests="{count}" skipped="{skipped}" failures="0" errors="0">'
            f'{cases}</testsuite></testsuites>')


CASE = '<testcase name="test_add" classname="tests.test_widget"/>'


@pytest.mark.parametrize("report,reason", [
    (junit(CASE), "passed"), (junit("", 0), "zero_tests"),
    (junit(CASE, skipped=1), "failed_or_skipped"),
    (junit(CASE.replace("widget", "unrelated")), "invalid_report"),
    (junit(CASE, count=2), "invalid_report"), ("3 passed", "invalid_report"),
    (None, "missing_report"),
])
def test_scoped_report(agent, monkeypatch, report, reason):
    def run(parts, **kwargs):
        assert parts[-1].startswith("--junitxml=")
        if report:
            Path(parts[-1].split("=", 1)[1]).write_text(report)
        return subprocess.CompletedProcess(parts, 0, "PRIVATE " + "x"*6000, "SECRET")

    monkeypatch.setattr("tools.desktop.subprocess.run", run)
    result = agent.run("dev", "change widget")
    assert result.metadata["checks"][0]["evidence"] == reason
    assert result.metadata["verified"] == result.success == (reason == "passed")
    assert result.metadata["command_executed"] and result.metadata["command_succeeded"]
    assert result.metadata["files_written"] == 1
    assert result.metadata["checks"][0]["truncated"]
    for private in ("PRIVATE", "SECRET", "# generated text"):
        assert private not in str(result) + str(agent.memory.messages) + Config.audit_path().read_text()


@pytest.mark.parametrize("command", [
    "echo 3 passed", "ls", "grep generated widget.py", "pytest tests/test_other.py",
    "pytest --collect-only tests/test_widget.py", "pytest", "pytest --version",
])
def test_unrelated_or_unsupported(agent, monkeypatch, command):
    agent.engine.chat.side_effect = [plan(command), "# generated"]
    run = Mock(return_value=subprocess.CompletedProcess([], 0, "3 passed", ""))
    monkeypatch.setattr("tools.desktop.subprocess.run", run)
    result = agent.run("dev", "change widget")
    if command.startswith("pytest"):
        assert not result.success and result.metadata["preflight"]["blocking"]
        assert not result.metadata["files_written"] and not Path("widget.py").exists()
        run.assert_not_called()
        # Even a forced zero exit from an unsupported scope provides no evidence.
        from tools.verification import verify
        outcome, check = verify(agent.registry, command, None)
        assert outcome.success and check["evidence"] == "unconfirmed_scope"
    else:
        assert result.metadata["command_succeeded"]
    assert not result.metadata["verified"]
    assert not result.success and "unverified" in result.error
    assert run.call_count == 1


def test_alternative_does_not_erase_failure(agent, monkeypatch):
    monkeypatch.setattr("tools.desktop.subprocess.run", Mock(side_effect=[
        subprocess.CompletedProcess([], 1, "PRIVATE", ""), subprocess.CompletedProcess([], 0, "ok", "")]))
    agent.engine._request = Mock(side_effect=[
        call(command="ls"), call(command="pwd"), {"message": {"content": "All done!"}}])
    result = agent.run("jarvis", "inspect")
    assert not result.success and "All done!" not in result.output
    assert "PRIVATE" not in str(result)
    assert [o["status"] for o in result.metadata["outcomes"]] == ["failed", "success"]
    messages = agent.engine._request.call_args.args[0]
    assert json.loads(messages[3]["content"])["exit_code"] == 1


def test_denial_scope_and_schema_echo(agent):
    gate = Mock(return_value=(False, "no"))
    agent.registry.set_gate(gate)
    agent.engine._request = Mock(side_effect=[
        call(command="pwd"), call(command="pwd", extra="noise"), {"message": {"content": "Done"}},
        call(command="pwd"), {"message": {"content": "Done"}}])
    assert not agent.run("jarvis", "inspect").success
    assert not agent.run("jarvis", "inspect again").success
    assert gate.call_count == 2


def test_raw_observation_stays_out_of_memory(agent, monkeypatch):
    monkeypatch.setattr("tools.desktop.subprocess.run", Mock(
        return_value=subprocess.CompletedProcess([], 0, "PRIVATE", "")))
    agent.engine._request = Mock(side_effect=[call(command="echo PRIVATE"),
                                             {"message": {"content": "PRIVATE"}}])
    result = agent.run("jarvis", "inspect")
    assert result.success and not result.metadata["verified"]
    assert "PRIVATE" not in str(agent.memory.messages) + Config.audit_path().read_text()


def test_repair_requires_fresh_approval(agent, monkeypatch):
    run = Mock(return_value=subprocess.CompletedProcess([], 1, "failed", ""))
    monkeypatch.setattr("tools.desktop.subprocess.run", run)
    agent.engine.chat.side_effect = [plan(), "first", plan()]
    agent.capabilities["dev"].confirm_plan = Mock(side_effect=[True, False])
    result = agent.run("dev", "change widget")
    assert not result.success and "rejected" in result.error
    assert run.call_count == 1 and Path("widget.py").read_text() == "first"


def test_real_long_output_in_temporary_directory(agent):
    Path("large.txt").write_text("x" * 5000)
    result = agent.registry.execute_result("run_command", {"command": "cat large.txt missing.txt"})
    assert result.status == "failed" and result.exit_code == 1 and result.truncated
    assert len(result.output) == 4000 and result.error and result.render().endswith("[exit 1]")


def test_pytest_exit_five_is_zero_tests(agent, monkeypatch):
    monkeypatch.setattr("tools.desktop.subprocess.run", Mock(
        return_value=subprocess.CompletedProcess([], 5, "all passed", "")))
    result = agent.run("dev", "change widget")
    assert result.metadata["checks"][0]["evidence"] == "zero_tests"
    assert not result.metadata["verified"] and agent.engine.chat.call_count == 2


def test_repair_cannot_substitute_command(agent, monkeypatch):
    run = Mock(return_value=subprocess.CompletedProcess([], 1, "failure", ""))
    monkeypatch.setattr("tools.desktop.subprocess.run", run)
    agent.engine.chat.side_effect = [plan(), "first", plan("echo success")]
    result = agent.run("dev", "change widget")
    assert not result.success and "scope" in result.error
    assert run.call_count == 1


def test_modified_test_module_cannot_verify(agent, monkeypatch):
    def run(parts, **kwargs):
        Path("tests/test_widget.py").write_text("modified")
        Path(parts[-1].split("=", 1)[1]).write_text(junit(CASE))
        return subprocess.CompletedProcess([], 0, "passed", "")

    monkeypatch.setattr("tools.desktop.subprocess.run", run)
    result = agent.run("dev", "change widget")
    assert not result.success and result.metadata["checks"][0]["evidence"] == "changed_test"


def test_write_denial_stops_before_command(agent, monkeypatch):
    agent.registry.set_gate(lambda *_: (False, "declined"))
    run = Mock()
    monkeypatch.setattr("tools.desktop.subprocess.run", run)
    result = agent.run("dev", "change widget")
    assert not result.metadata["verified"] and not result.metadata["command_executed"]
    assert result.metadata["files_generated"] == 1 and result.metadata["files_written"] == 0
    assert result.metadata["writes"][0]["status"] == "denied"
    assert not Path("widget.py").exists()
    run.assert_not_called()


def test_browser_false_is_failure(agent, monkeypatch):
    monkeypatch.setattr("tools.desktop.webbrowser.open", Mock(return_value=False))
    result = agent.registry.execute_result("open_url", {"target": "github"})
    assert result.status == "failed"


def test_python_status_from_sandbox_without_execution(agent, monkeypatch):
    monkeypatch.setattr("tools.sandbox.run_python", Mock(
        return_value={"returncode": 1, "stdout": "success", "timed_out": False}))
    result = agent.registry.execute_result("run_python", {"code": "fixture only"})
    assert result.exit_code == 1 and not result.success


def test_no_execution_does_not_verify_model_claim(agent):
    agent.engine._request = Mock(return_value={"message": {"content": "Done!"}})
    result = agent.run("jarvis", "perform action")
    assert not result.metadata["verified"] and result.metadata["outcomes"] == []
    assert "No tools executed" in result.output


def test_failed_call_then_model_error_retains_status(agent):
    agent.registry.set_gate(lambda *_: (False, "no"))
    agent.engine._request = Mock(side_effect=[call(command="pwd"), RuntimeError("PRIVATE")])
    result = agent.run("jarvis", "inspect")
    assert not result.success and "denied" in result.error
    assert "PRIVATE" not in str(result)


def test_denied_then_successful_alternative(agent, monkeypatch):
    agent.registry.set_gate(lambda name, args: (args["command"] == "pwd", "restricted"))
    run = Mock(return_value=subprocess.CompletedProcess([], 0, "ok", ""))
    monkeypatch.setattr("tools.desktop.subprocess.run", run)
    agent.engine._request = Mock(side_effect=[
        call(command="ls"), call(command="pwd"), {"message": {"content": "All done!"}}])
    result = agent.run("jarvis", "inspect")
    assert run.call_count == 1 and not result.success
    assert [o["status"] for o in result.metadata["outcomes"]] == ["denied", "success"]
    assert "All done!" not in result.output


def test_numeric_string_is_not_integer(agent):
    fn = Mock()
    agent.registry.register("double", "", {"properties": {"x": {"type": "integer"}}}, fn)
    result = agent.registry.execute_result("double", {"x": "11"})
    assert result.status == "invalid"
    fn.assert_not_called()
