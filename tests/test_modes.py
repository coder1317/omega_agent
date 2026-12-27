"""Two-session-mode split: /jarvis (plain text = tasks) vs /normal (chat)."""

from main import _command_capability, _mode_switch, _update_env


def test_bare_jarvis_switches_to_jarvis_mode():
    assert _mode_switch("/jarvis") == "jarvis"
    assert _mode_switch("/j") == "jarvis"


def test_normal_switches_back():
    assert _mode_switch("/normal") == "normal"


def test_jarvis_with_task_is_not_a_mode_switch():
    # /jarvis <task> must stay a one-shot task run, not flip the mode
    assert _mode_switch("/jarvis open youtube") is None
    assert _mode_switch("/j tell me a joke") is None


def test_plain_text_is_never_a_mode_switch():
    assert _mode_switch("hello") is None
    assert _mode_switch("") is None


def test_one_shot_jarvis_command_still_maps_to_capability():
    assert _command_capability("/jarvis") == "jarvis"
    assert _command_capability("/j") == "jarvis"


def test_update_env_persists_mode(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _update_env("OMEGA_MODE", "jarvis")
    assert "OMEGA_MODE=jarvis" in (tmp_path / ".env").read_text()
    _update_env("OMEGA_MODE", "normal")
    content = (tmp_path / ".env").read_text()
    assert content.count("OMEGA_MODE=") == 1
    assert "OMEGA_MODE=normal" in content


def test_jarvis_routes_greetings_and_builds():
    from main import _task_capability

    assert _task_capability("heyy", "jarvis") == "chat"
    assert _task_capability("heyy i want you to build me a interactive todo app", "jarvis") == "dev"
    assert _task_capability("open the todo app", "jarvis") == "jarvis"
    assert _task_capability("build a todo app", "normal") == "chat"


def test_reported_todo_request_creates_file_through_cli(tmp_path, monkeypatch, capsys):
    import json
    from unittest.mock import Mock

    import main
    from config import Config
    from core.agent import OmegaAgent

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(Config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(Config, "MODE", "jarvis")
    approve = Mock(return_value=True)
    agent = OmegaAgent(confirm_fn=approve)
    monkeypatch.setattr(agent.engine, "is_healthy", lambda: True)
    monkeypatch.setattr(main, "OmegaAgent", lambda **_: agent)
    monkeypatch.setattr(main, "_pick_model", lambda _: None)
    monkeypatch.setattr(agent.capabilities["jarvis"], "mcp_loader", Mock())
    plan = {
        "summary": "Create a todo app",
        "files": [{"path": "todo/index.html", "reason": "interactive app"}],
        "test_command": "grep add-task todo/index.html",
    }
    html = """<input id="task"><button id="add-task">Add</button><ul id="list"></ul>
<script>
document.querySelector('button').onclick = () => {
    const li = document.createElement('li');
    li.textContent = document.querySelector('input').value;
    document.querySelector('ul').append(li);
};
</script>"""
    chat = Mock(side_effect=[json.dumps(plan), html])
    monkeypatch.setattr(agent.engine, "chat", chat)
    commands = iter(["heyy", "heyy i want you to build me a interactive todo app", "/exit"])
    monkeypatch.setattr("builtins.input", lambda _: next(commands))

    main.main([])

    from pathlib import Path
    project = Path(agent.last_result.metadata["project_dir"])
    assert project.parent == Config.DATA_DIR / "generated"
    assert not (tmp_path / "todo").exists()
    assert (project / "todo/index.html").read_text() == html
    assert chat.call_count == 2
    agent.capabilities["jarvis"].mcp_loader.assert_not_called()
    output = capsys.readouterr().out
    assert "Type /help" in output
    assert "Done: Create a todo app" not in output
    assert "grep found a text match" in output
    assert "Functionality unverified" in output
    assert agent.last_result.metadata["command_succeeded"] is True
    assert agent.last_result.metadata["verified"] is False
    assert any(c.args[1]["command"] == "grep add-task todo/index.html"
               for c in approve.call_args_list if c.args[0] == "run_command")
