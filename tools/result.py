"""Execution facts. Only the text projection may be clipped for display."""
from dataclasses import dataclass, replace
import subprocess
import tempfile
from typing import Literal

Status = Literal["success", "failed", "denied", "timed_out", "invalid", "unavailable", "unknown"]


@dataclass(frozen=True)
class ToolResult:
    tool_name: str
    status: Status
    output: str = ""
    error: str = ""
    exit_code: int | None = None
    truncated: bool = False
    duration_ms: int = 0

    def __post_init__(self):
        if self.tool_name in {"run_command", "run_python"} and self.status == "success":
            if type(self.exit_code) is not int:
                object.__setattr__(self, "status", "unknown")
            elif self.exit_code != 0:
                object.__setattr__(self, "status", "failed")

    @property
    def success(self) -> bool:
        return self.status == "success"

    @classmethod
    def process(cls, name, code, stdout="", stderr="", *, truncated=False):
        if type(code) is not int:
            return cls(name, "unknown", stdout, stderr, truncated=truncated)
        return cls(name, "success" if code == 0 else "failed", stdout, stderr, code, truncated)

    def bounded(self, limit: int):
        out, err = self.output[:limit], self.error[:limit]
        length = len(out) + len(err) + int(bool(out and err))
        if self.exit_code not in (None, 0):
            length += len(f"\n[exit {self.exit_code}]")
        return replace(self, output=out, error=err,
                       truncated=self.truncated or length > limit or out != self.output or err != self.error)

    def facts(self) -> dict:
        # Safe for capability metadata. Never include arguments or response bodies.
        return dict(tool_name=self.tool_name, status=self.status, exit_code=self.exit_code,
                    truncated=self.truncated, duration_ms=self.duration_ms)

    def render(self, limit=4000) -> str:
        text = "\n".join(x for x in (self.output, self.error) if x)
        suffix = ""
        if self.exit_code is not None:
            if not text:
                text = f"(no output, exit {self.exit_code})"
            elif self.exit_code != 0:
                suffix = f"\n[exit {self.exit_code}]"
        return (text[:max(0, limit - len(suffix))] + suffix)[:limit]


def _read_stream(stream, captured, limit):
    # Test doubles may return captured text instead of writing to the descriptor.
    if captured is None:
        stream.seek(0)
        captured = stream.read(limit + 1)
    if isinstance(captured, bytes):
        return captured[:limit].decode("utf-8", errors="replace"), len(captured) > limit
    return captured[:limit], len(captured) > limit


def run_captured(name, argv, *, stdout_limit=4000, stderr_limit=1500, **kwargs):
    """Use anonymous temporary streams so output volume cannot fill the Python heap."""
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        proc = subprocess.run(argv, stdout=out, stderr=err, **kwargs)
        stdout, clipped_out = _read_stream(out, getattr(proc, "stdout", None), stdout_limit)
        stderr, clipped_err = _read_stream(err, getattr(proc, "stderr", None), stderr_limit)
        return ToolResult.process(name, getattr(proc, "returncode", None), stdout, stderr,
                                  truncated=clipped_out or clipped_err)
