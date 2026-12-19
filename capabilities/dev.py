"""
DevCapability — the controlled engineering loop:

PLAN → (user approves) → IMPLEMENT → TEST → VERIFY (evidence required) → REPORT

Deterministic Python control flow; the LLM only produces the plan JSON and
file contents. Every write and test run goes through the ToolRegistry's
permission gate (confirm tier) and the audit log. Completion requires a
passing test command — code generation alone is never success.
"""

import json
import re
from pathlib import Path

from capabilities.base import ProgressFn, Result
from capabilities.prompts import PROMPTS
from capabilities.streamcap import StreamCapability
from tools.file_io import read_file

_FENCE = re.compile(r"```[a-zA-Z0-9_+\-]*\s*\n([\s\S]*?)\n```")
MAX_FILES = 3
MAX_ATTEMPTS = 2

# run_command returns these strings on failure only; their absence = pass.
_FAILURE_MARKERS = ("[exit", "(no output, exit", "not installed", "Refused",
                    "timed out", "Command failed", "No command given.")


def _tests_passed(output: str) -> bool:
    out = (output or "").strip().lower()
    if out.startswith(("permission denied:", "error:")):
        return False
    if out == "(no output, exit 0)":
        return True
    return bool(out) and not any(m.lower() in out for m in _FAILURE_MARKERS)


def _parse_plan(raw: str) -> dict | None:
    """Extract a plan JSON object from model output (fences tolerated)."""
    text = (raw or "").strip()
    m = _FENCE.search(text)
    if m:
        text = m.group(1).strip()
    from tools.registry import _balanced_json

    start = text.find("{")
    if start < 0:
        return None
    return _balanced_json(text, start)


def _validate_plan(plan: dict) -> str | None:
    """Return an error string, or None if the plan is usable."""
    if not isinstance(plan, dict):
        return "plan is not a JSON object"
    if not plan.get("summary"):
        return "plan missing 'summary'"
    files = plan.get("files")
    if not isinstance(files, list) or not files:
        return "plan has no files"
    if len(files) > MAX_FILES:
        return f"plan exceeds {MAX_FILES} files"
    for f in files:
        if not isinstance(f, dict) or not f.get("path"):
            return "plan file entry missing 'path'"
        p = Path(f["path"])
        if p.is_absolute() or ".." in p.parts:
            return f"plan path escapes the project: {f['path']}"
    if not plan.get("test_command"):
        return "plan missing 'test_command'"
    return None


def _file_content(raw: str) -> str:
    """Model output → raw file content (strip a single enclosing fence)."""
    text = (raw or "").strip()
    m = _FENCE.search(text)
    if m and not m.group(1).strip() in text.replace(m.group(0), ""):
        return m.group(1)
    if text.startswith("```") and text.endswith("```"):
        return text[3:-3].strip("\n")
    return text


class DevCapability(StreamCapability):
    name = "dev"
    description = "Controlled engineering loop: plan → approve → implement → test → verify."
    prompt_key = "dev_plan"
    temperature = 0.2
    max_tokens = 1200
    uses_search = False

    def __init__(self, engine, search=None, registry=None, confirm_plan=None):
        super().__init__(engine, search)
        self.registry = registry
        self.confirm_plan = confirm_plan or self._default_confirm

    # -- confirmations ------------------------------------------------------

    @staticmethod
    def _default_confirm(plan: dict) -> bool:
        lines = [f"  • {f.get('path')}  ({f.get('reason', '')})" for f in plan["files"]]
        print(f"\n📋 Plan: {plan['summary']}\n" + "\n".join(lines) + f"\n  Test: {plan['test_command']}")
        try:
            return input("   Approve plan? [y/N] ").strip().lower() in ("y", "yes")
        except (EOFError, KeyboardInterrupt):
            return False

    # -- loop stages --------------------------------------------------------

    def run(self, task: str, history=None, on_progress: ProgressFn | None = None, on_chunk=None) -> Result:
        try:
            if self.registry is None or not self.registry.names():
                return self._fail(error="dev capability requires the tool registry")
            plan = self._plan(task, on_progress)
            if plan is None:
                return self._fail(error="Could not produce a valid implementation plan (bad JSON).")
            err = _validate_plan(plan)
            if err:
                return self._fail(error=f"Invalid plan: {err}")
            if not self.confirm_plan(plan):
                return Result(False, "", error="Plan rejected by user — nothing was written.")

            attempts = 0
            last_output = ""
            while attempts < MAX_ATTEMPTS:
                attempts += 1
                if on_progress:
                    on_progress(f"Implementing (attempt {attempts}/{MAX_ATTEMPTS})...")
                write_err = self._implement(task, plan, on_progress)
                if write_err:
                    return self._fail(error=write_err)
                if on_progress:
                    on_progress(f"Running: {plan['test_command']}")
                last_output = self.registry.execute("run_command", {"command": plan["test_command"]})
                if _tests_passed(last_output):
                    files = "\n".join(f"- `{file['path']}`" for file in plan["files"])
                    return Result(
                        True,
                        f"✅ Done: {plan['summary']}\n\nFiles:\n{files}"
                        f"\n\nCheck: `{plan['test_command']}`\n\n```\n{last_output[:2000]}\n```",
                        metadata={"capability": self.name, "attempts": attempts,
                                  "test_command": plan["test_command"], "verified": True},
                    )
                if last_output.startswith(("PERMISSION DENIED:", "ERROR:")):
                    return self._fail(error=f"Could not verify the changes. {last_output}")
                if attempts < MAX_ATTEMPTS:
                    if on_progress:
                        on_progress("Tests failed — diagnosing...")
                    plan = self._replan(last_output, on_progress)
                    if plan is None or _validate_plan(plan):
                        break  # honest failure below; no valid fix plan

            return self._fail(
                error=("Tests still failing after %d attempt(s). Last output:\n%s"
                       % (attempts, last_output[:1500]))
            )
        except Exception as e:
            return self._fail(error=str(e))

    def _plan(self, task: str, on_progress) -> dict | None:
        if on_progress:
            on_progress("Planning...")
        system = PROMPTS["dev_plan"]["v1"]
        raw = self.engine.chat(system, task, temperature=self.temperature, max_tokens=800, model=self.model)
        return _parse_plan(raw)

    def _replan(self, test_output: str, on_progress) -> dict | None:
        if on_progress:
            on_progress("Re-planning from test failure...")
        system = PROMPTS["dev_fix"]["v1"]
        raw = self.engine.chat(system, f"Test command failed. Output:\n\n{test_output[:3000]}",
                               temperature=self.temperature, max_tokens=800, model=self.model)
        return _parse_plan(raw)

    def _implement(self, task: str, plan: dict, on_progress) -> str | None:
        """Write every planned file. Returns error string or None."""
        system = PROMPTS["dev_write_file"]["v1"]
        for f in plan["files"]:
            path = f["path"]
            existing, _ = read_file(path)
            existing_note = (
                f"Existing content of {path}:\n\n{existing[:6000]}\n\n" if existing else f"{path} does not exist yet.\n\n"
            )
            if on_progress:
                on_progress(f"✍️  writing {path}")
            raw = self.engine.chat(
                system,
                f"Task: {task}\nPlan reason for this file: {f.get('reason', '')}\n\n{existing_note}"
                f"Produce the complete final content of {path}.",
                temperature=self.temperature, max_tokens=self.max_tokens, model=self.model,
            )
            content = _file_content(raw)
            if not content:
                return f"Model returned empty content for {path}"
            result = self.registry.execute("save_text", {"path": path, "content": content})
            if not result.startswith("Saved "):
                return f"Write blocked for {path}: {result}"
        return None
