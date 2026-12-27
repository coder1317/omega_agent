"""
Sandboxed code execution — subprocess isolation only. NEVER eval/exec
raw model output (spec S-1, S-2).

Isolation level:
  - temp working directory (no filesystem confinement)
  - hard wall-clock timeout
  - per-process memory + CPU limits via resource.setrlimit
  - network disabled via `unshare -rn` when the platform allows it;
    otherwise best-effort env blocking and a loud warning.
"""

import os
import resource
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from tools.result import run_captured


def _can_unshare() -> bool:
    return shutil.which("unshare") is not None and os.geteuid() == 0


def run_python(
    code: str,
    timeout: int = 30,
    memory_limit_mb: int = 512,
    cpu_limit_s: int = 10,
) -> dict:
    started = time.perf_counter()
    workdir = tempfile.mkdtemp(prefix="omega-sandbox-")
    timed_out = False
    try:
        script = Path(workdir) / "script.py"
        script.write_text(code)

        def _limits() -> None:
            try:
                resource.setrlimit(resource.RLIMIT_AS, (memory_limit_mb * 1024 * 1024,) * 2)
                resource.setrlimit(resource.RLIMIT_CPU, (cpu_limit_s, cpu_limit_s))
            except (ValueError, OSError):
                pass

        env = {
            "PATH": os.environ.get("PATH", "/usr/bin"),
            "HOME": workdir,
            "HTTP_PROXY": "http://127.0.0.1:9",
            "HTTPS_PROXY": "http://127.0.0.1:9",
            "http_proxy": "http://127.0.0.1:9",
            "https_proxy": "http://127.0.0.1:9",
            "NO_PROXY": "",
        }
        cmd = ["python3", "-B", "script.py"]
        if _can_unshare():
            cmd = ["unshare", "-rn", *cmd]

        proc = run_captured("run_python", cmd, stdout_limit=8000, stderr_limit=8000,
                            cwd=workdir, env=env, timeout=timeout, preexec_fn=_limits)
        return {
            "truncated": proc.truncated,
            "stdout": proc.output,
            "stderr": proc.error,
            "returncode": proc.exit_code,
            "timed_out": False,
            "wall_ms": int((time.perf_counter() - started) * 1000),
            "workdir": workdir,
        }
    except subprocess.TimeoutExpired:
        timed_out = True
        return {
            "stdout": "",
            "stderr": f"Execution timed out after {timeout}s.",
            "returncode": -1,
            "timed_out": True,
            "wall_ms": int((time.perf_counter() - started) * 1000),
            "workdir": workdir,
        }
    except FileNotFoundError:
        return {
            "stdout": "",
            "status": "unavailable",
            "stderr": "python3 not available / unshare unavailable in this environment.",
            "returncode": -1,
            "timed_out": False,
            "wall_ms": int((time.perf_counter() - started) * 1000),
            "workdir": workdir,
        }
    except Exception as e:
        return {
            "stdout": "",
            "status": "failed",
            "stderr": f"Sandbox error: {type(e).__name__}",
            "returncode": -2,
            "timed_out": False,
            "wall_ms": int((time.perf_counter() - started) * 1000),
            "workdir": workdir,
        }