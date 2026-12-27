"""Tool permission tiers and best-effort audit of decisions before execution."""

import json
import re
from datetime import datetime, timezone
from typing import Callable

from config import Config
from core.logger import get_logger

log = get_logger("permissions")

ConfirmFn = Callable[[str, dict], bool]

_DANGEROUS_COMMANDS: tuple[str, ...] = (
    r"\bsudo\b",
    r"\brm\s+(-[a-z]*[rf][a-z]*\s+)+",
    r"\brm\s+--recursive",
    r"\bmkfs\.",
    r"\bdd\s+if=",
    r">\s*/dev/(sd|nvme|mmcblk)",
    r"\bshutdown\b",
    r"\breboot\b",
    r"\bpoweroff\b",
    r"\bhalt\b",
    r":\(\)\s*\{.*\|.*&\s*\}",
    r"\bchmod\s+(-[a-z]+\s+)*777",
    r"\bchown\s+-R\b",
    r"\bkill\s+-9\s+1\b",
    r"\bwget\b[^|]*\|\s*(ba)?sh",
    r"\bcurl\b[^|]*\|\s*(ba)?sh",
    r"\bmv\s+[^ ]*\s+/dev/null",
    r"\bhistory\s+-c",
)

_DANGEROUS_PATTERNS = tuple(re.compile(p) for p in _DANGEROUS_COMMANDS)


def classify(tool: str, auto: set[str] | None = None, confirm: set[str] | None = None) -> str:
    """
    Map a tool name to its tier.

    An explicit confirm entry always wins over auto, and unknown tools
    deliberately fall through to "confirm" — never classified means never
    silent.
    """
    name = (tool or "").strip().lower()
    auto_set = auto if auto is not None else Config.AUTO_TOOLS
    confirm_set = confirm if confirm is not None else Config.CONFIRM_TOOLS
    if name in confirm_set:
        return "confirm"
    if name in auto_set:
        return "auto"
    return "confirm"


def command_is_dangerous(command: str) -> bool:
    text = command or ""
    return any(p.search(text) for p in _DANGEROUS_PATTERNS)


def _redact(args: dict) -> dict:
    # Values may contain command lines, nested credentials or whole documents.
    return {key: (value if key == "command" and value in ("ls", "pwd") else "***REDACTED***")
            for key, value in args.items()}


def audit(tool: str, args: dict, decision: str, detail: str = "", source: str = "agent") -> None:
    """Append one JSONL audit record. Never raises."""
    record = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tool": tool,
        "args": _redact(args or {}),
        "decision": decision,
        "detail": (detail or "")[:500],
        "source": source,
    }
    try:
        path = Config.audit_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, default=str) + "\n")
    except OSError as e:
        log.warning("audit write failed: %s", e)


def cli_confirm(tool: str, args: dict) -> bool:
    """Blocking y/N prompt used by the CLI (and tests can inject their own)."""
    if tool == "save_text" and "diff" in args:
        # Show the complete proposed diff locally. Escape terminal controls.
        print("".join(c if c.isprintable() or c in "\n\t" else repr(c) for c in args["diff"]))
        args = {k: args[k] for k in ("cwd", "path")}
    summary = ", ".join(f"{k}={v!r}" for k, v in list((args or {}).items())[:4])
    try:
        answer = input(f"\n⚠️  Permission required for '{tool}'({summary})\n   Allow? [y/N] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return False
    return answer in ("y", "yes")


def build_gate(
    confirm_fn: ConfirmFn | None = None,
    auto: set[str] | None = None,
    confirm: set[str] | None = None,
    auto_execute: bool | None = None,
) -> Callable[[str, dict], tuple[bool, str]]:
    """
    Return gate(tool, args) -> (allowed, reason).

    auto-tier tools run without asking when OMEGA_AUTO_EXECUTE is on;
    confirm-tier tools always require an explicit yes (or are refused
    with auto_execute disabled).
    """
    fn = confirm_fn or cli_confirm
    execute_allowed = Config.AUTO_EXECUTE if auto_execute is None else auto_execute

    def gate(tool: str, args: dict) -> tuple[bool, str]:
        tier = classify(tool, auto=auto, confirm=confirm)
        if tier == "auto":
            if not execute_allowed:
                audit(tool, args, "denied", "auto-execute disabled")
                return False, f"auto-execute is disabled; re-run with OMEGA_AUTO_EXECUTE=1"
            audit(tool, args, "auto")
            return True, "auto"
        if tier == "confirm":
            approved = bool(fn(tool, args or {}))
            audit(tool, args, "confirmed" if approved else "denied", "user decision")
            if approved:
                return True, "confirmed"
            return False, "permission denied by user"
        audit(tool, args, "denied", "unexpected tier")
        return False, "tool is not on the allowlist"

    return gate
