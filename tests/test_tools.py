import time

from config import Config
from tools.file_io import read_file, safe_resolve, save_report
from tools.sandbox import run_python
from tools.web_search import WebSearch


def test_safe_resolve_allows_project_path(tmp_path):
    p = tmp_path / "ok.txt"
    p.write_text("x")
    resolved = safe_resolve(str(p), allowed_dirs=[tmp_path])
    assert resolved == p.resolve()
    content, err = read_file(str(p), allowed_dirs=[tmp_path])
    assert err is None
    assert content == "x"


def test_safe_resolve_rejects_outside(tmp_path, tmp_path_factory):
    other = tmp_path_factory.mktemp("elsewhere") / "evil.txt"
    other.write_text("boom")
    resolved = safe_resolve(str(other), allowed_dirs=[tmp_path])
    assert resolved is None


def test_safe_resolve_blocks_traversal(tmp_path):
    candidate = str(tmp_path / ".." / ".." / "etc" / "passwd")
    assert safe_resolve(candidate, allowed_dirs=[tmp_path]) is None


def test_read_missing_file(tmp_path):
    content, err = read_file(str(tmp_path / "nope.txt"), allowed_dirs=[tmp_path])
    assert content is None
    assert "not found" in (err or "").lower()


def test_save_report_writes_md(tmp_path):
    out_dir = tmp_path / "reports"
    path = save_report("# hello", name="myreport", reports_dir=out_dir)
    assert path is not None and path.exists()
    assert path.read_text() == "# hello"
    assert path.name == "myreport.md"


def test_save_report_autoname(tmp_path):
    path = save_report("x", reports_dir=tmp_path / "r2")
    assert path is not None
    assert path.read_text() == "x"


def test_sandbox_runs_clean_code():
    r = run_python("print(40 + 2)")
    assert r["stdout"].strip() == "42"
    assert r["returncode"] == 0
    assert r["timed_out"] is False


def test_sandbox_times_out():
    r = run_python("import time; time.sleep(5)", timeout=1)
    assert r["timed_out"] is True


def test_sandbox_captures_stderr():
    r = run_python("1/0")
    assert r["returncode"] != 0
    assert "ZeroDivisionError" in r["stderr"]


def test_web_search_disabled_backend_returns_nothing(monkeypatch):
    ws = WebSearch(backend="none")
    assert ws.enabled is False
    assert ws.search("anything") == []
    ctx, sources = ws.ground("anything")
    assert ctx == "" and sources == []


def test_web_search_duckduckgo_failure_is_graceful(monkeypatch):
    ws = WebSearch(backend="duckduckgo")
    monkeypatch.setattr(ws, "_get_ddgs", lambda: (_ for _ in ()).throw(RuntimeError("no net")))
    assert ws.search("x") == []
    ctx, sources = ws.ground("x")
    assert ctx == "" and sources == []


def test_fetch_text_robust_on_bad_url():
    assert WebSearch.fetch_text("http://127.0.0.1:1/") == ""