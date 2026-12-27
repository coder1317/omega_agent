import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch, request):
    from config import Config

    monkeypatch.setattr(Config, "DATA_DIR", tmp_path / "omega-state")
    monkeypatch.setattr(Config, "MEMORY_ROOT", "")
    monkeypatch.setattr(Config, "VAULT_DIR", "")
    monkeypatch.setattr(Config, "VAULT_ALLOW_PERSONAL", False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    if request.node.get_closest_marker("prompt") is None:
        monkeypatch.setattr(Config, "PROVIDER", "ollama")
        monkeypatch.setattr(Config, "FALLBACK_MODELS", [])
        monkeypatch.setattr(Config, "MODEL_ROUTING", {})
