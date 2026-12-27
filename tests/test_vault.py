from types import SimpleNamespace
from unittest.mock import Mock

from rich.console import Console

import main
from core.vault import note_context


def test_vault_retrieves_current_markdown_and_excludes_hidden_and_symlinked_notes(tmp_path, monkeypatch):
    monkeypatch.setattr(main.Config, "VAULT_DIR", str(tmp_path))
    (tmp_path / ".obsidian").mkdir()
    vault = tmp_path / "OMEGA Memory"
    vault.mkdir()
    note = vault / "Onboarding.md"
    note.write_text("The onboarding priority is activation.", encoding="utf-8")
    hidden = vault / ".hidden"
    hidden.mkdir()
    (hidden / "private.md").write_text("Private onboarding evidence.", encoding="utf-8")
    outside = tmp_path / "outside.md"
    outside.write_text("Linked onboarding evidence.", encoding="utf-8")
    (vault / "Linked.md").symlink_to(outside)

    context, names = note_context(vault, "Why prioritize onboarding?")
    assert names == ["Onboarding.md"]
    assert "activation" in context
    note.unlink()
    assert note_context(vault, "onboarding") == ("", [])


def test_vault_ask_uses_local_model_and_displays_evidence(tmp_path, monkeypatch):
    (tmp_path / ".obsidian").mkdir()
    (tmp_path / "OMEGA Memory").mkdir()
    (tmp_path / "OMEGA Memory" / "Goals.md").write_text("Onboarding is the priority.", encoding="utf-8")
    monkeypatch.setattr(main.Config, "VAULT_DIR", str(tmp_path))
    console = Console(record=True)
    monkeypatch.setattr(main, "console", console)
    engine = SimpleNamespace(
        provider="ollama",
        model="lfm3:1.7b",
        base_url="http://localhost:11434",
        chat_stream=Mock(return_value=iter(["Focus on onboarding [1]."])),
    )

    engine.is_healthy = lambda: True
    agent = SimpleNamespace(engine=engine, memory=SimpleNamespace(load=lambda: None))
    monkeypatch.setattr(main, "OmegaAgent", lambda **_: agent)
    monkeypatch.setattr(main, "_pick_model", lambda _: None)
    commands = iter(["/vault ask What about onboarding?", "/exit"])
    monkeypatch.setattr("builtins.input", lambda _: next(commands))

    main.main([])
    assert "Onboarding is the priority." in engine.chat_stream.call_args.args[1]
    assert engine.chat_stream.call_args.kwargs["model"] == "lfm3:1.7b"
    output = console.export_text()
    assert "Focus on onboarding [1]." in output
    assert "[1] Goals.md" in output


def test_vault_ask_refuses_remote_endpoint(tmp_path, monkeypatch):
    monkeypatch.setattr(main.Config, "VAULT_DIR", str(tmp_path))
    engine = SimpleNamespace(
        provider="openai", base_url="https://example.com", chat_stream=Mock()
    )

    main._vault_command(SimpleNamespace(engine=engine), "ask onboarding")
    engine.chat_stream.assert_not_called()
