import json

from core.memory import MemoryManager


def make_mem(tmp_path, max_history=20, **kw):
    return MemoryManager(data_path=tmp_path / "hist.json", max_history=max_history, max_tokens=100000, engine=None, **kw)


def test_add_and_context(tmp_path):
    mem = make_mem(tmp_path)
    mem.add_user("question")
    mem.add_assistant("answer")
    ctx = mem.get_context()
    assert ctx == [
        {"role": "user", "content": "question"},
        {"role": "assistant", "content": "answer"},
    ]


def test_trim_caps_history(tmp_path):
    mem = make_mem(tmp_path, max_history=4)
    for i in range(10):
        mem.add_user(f"u{i}")
        mem.add_assistant(f"a{i}")
    assert len(mem.get_context()) <= 8
    assert mem.get_context()[-1] == {"role": "assistant", "content": "a9"}


def test_token_trim_keeps_last_messages(tmp_path):
    mem = make_mem(tmp_path)
    mem.max_tokens = 50
    big = "x" * 40
    small = "y" * 3
    mem.add_user(big)
    mem.add_assistant(small)
    mem.add_user(small)
    mem.add_assistant(small)
    assert mem.total_tokens() <= 50
    assert mem.get_context()[-1]["content"] == small


def test_persist_and_load(tmp_path):
    mem = make_mem(tmp_path)
    mem.add_user("q1")
    mem.add_assistant("a1")
    mem2 = make_mem(tmp_path)
    mem2.load()
    assert mem2.get_context() == mem.get_context()


def test_persist_sanitizes_secrets(tmp_path):
    mem = make_mem(tmp_path)
    mem.add_user("my api_key=sk-abcdef123456")
    mem.add_assistant("ok")
    raw = json.loads((tmp_path / "hist.json").read_text())
    assert "sk-abcdef123456" not in raw[0]["content"]
    assert "REDACTED" in raw[0]["content"]


def test_clear(tmp_path):
    mem = make_mem(tmp_path)
    mem.add_user("q")
    mem.add_assistant("a")
    mem.clear()
    assert mem.get_context() == []


def test_load_invalid_file_is_ignored(tmp_path):
    (tmp_path / "hist.json").write_text("not json{")
    mem = make_mem(tmp_path)
    mem.load()
    assert mem.get_context() == []