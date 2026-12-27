"""
DevCapability — the controlled engineering loop:

PLAN → (user approves) → IMPLEMENT → TEST → VERIFY (evidence required) → REPORT

Deterministic Python control flow; the LLM only produces the plan JSON and
file contents. Every write and test run goes through the ToolRegistry's
permission gate (confirm tier) and the audit log. Completion requires a
passing test command — code generation alone is never success.
"""

from copy import deepcopy
import json
import re
from pathlib import Path

from capabilities.base import ProgressFn, Result
from capabilities.prompts import PROMPTS
from capabilities.streamcap import StreamCapability
from tools.desktop import command_error
from tools.edits import Batch, EditError, checked_path, project, replace_once
from tools.verification import missing_imports, preflight, unchanged, verify

_FENCE = re.compile(r"```[a-zA-Z0-9_+\-]*\s*\n([\s\S]*?)\n```")
MAX_FILES = 3
MAX_ATTEMPTS = 2
PLAN_TOKENS = 800
PLAN_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["summary", "files", "test_command"],
    "properties": {
        "summary": {"type": "string"},
        "files": {"type": "array", "minItems": 1, "maxItems": MAX_FILES,
                  "items": {"type": "object", "additionalProperties": False,
                            "required": ["path", "reason"],
                            "properties": {"path": {"type": "string"}, "reason": {"type": "string"}}}},
        "test_command": {"type": "string"},
    },
}


def _tests_passed(check) -> bool:
    return (isinstance(check, dict) and check.get("runner") == "pytest"
            and check.get("status") == "success" and check.get("exit_code") == 0
            and check.get("evidence") == "passed" and check.get("passed", 0) > 0)


def _parse_plan(raw: str) -> dict | None:
    """Extract a plan JSON object from model output (fences tolerated)."""
    text = (raw or "").strip()
    m = _FENCE.fullmatch(text)
    if m:
        text = m.group(1).strip()
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        return None


def _validate_plan(plan: dict) -> str | None:
    """Return an error string, or None if the plan is usable."""
    if not isinstance(plan, dict):
        return "plan is not a JSON object"
    if any(key in plan for key in ("operation", "operations", "commands", "actions")):
        return "unsupported operation in plan"
    if "summary" not in plan:
        return "plan missing 'summary'"
    if not isinstance(plan["summary"], str) or not plan["summary"].strip():
        return "invalid summary"
    if "files" not in plan:
        return "plan missing 'files'"
    files = plan.get("files")
    if not isinstance(files, list) or not files:
        return "plan has no files"
    if len(files) > MAX_FILES:
        return f"plan exceeds {MAX_FILES} files"
    for f in files:
        if not isinstance(f, dict) or not isinstance(f.get("path"), str) or not f["path"].strip():
            return "plan file entry missing 'path'"
        if "reason" in f and not isinstance(f["reason"], str):
            return "invalid file reason"
        if any(key in f for key in ("operation", "action", "op")):
            return "unsupported file operation"
        p = Path(f["path"])
        if not p.parts or p.is_absolute() or ".." in p.parts or "\x00" in f["path"]:
            return "plan path escapes the project"
    if "test_command" not in plan:
        return "plan missing 'test_command'"
    if not isinstance(plan["test_command"], str) or not plan["test_command"].strip():
        return "invalid test command"
    if command_error(plan["test_command"]):
        return "unsupported test command"
    return None


def _plan_issue(plan, engine):
    if getattr(engine, "_last_done", None) == "length":
        reason = f"output truncated at the token limit (budget {PLAN_TOKENS})"
        if getattr(engine, "last_stats", {}).get("think"):
            reason += ". Thinking shares this budget. Try /think off"
        return "truncated", reason
    if plan is None:
        return "malformed_json", "malformed JSON or empty response"
    reason = _validate_plan(plan)
    if reason:
        category = ("unsupported_operation" if "unsupported" in reason else
                    "missing_field" if "missing" in reason else "validation_failed")
        return category, reason
    return None


def _file_content(raw: str) -> str:
    """Model output → raw file content (strip a single enclosing fence)."""
    text = (raw or "").strip()
    m = _FENCE.fullmatch(text)
    if m:
        return m.group(1)
    if text.startswith("```"):
        raise EditError("Unclosed code fence. Batch withheld.")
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
        lines = [f"  • {f.get('path')!r}  ({f.get('reason', '')!r})" for f in plan["files"]]
        info = plan["preflight"]
        print(f"Project ({info['project']}): {info['cwd']!r}\n{info['reason']}")
        if info.get("interpreter"):
            print(f"Runner: {info['interpreter']!r} -m pytest")
        print(f"\n📋 Plan: {plan['summary']!r}\n" + "\n".join(lines) + f"\n  Proposed check: {plan['test_command']!r}")
        try:
            return input("   Approve plan and test relevance? [y/N] ").strip().lower() in ("y", "yes")
        except (EOFError, KeyboardInterrupt):
            return False

    # -- loop stages --------------------------------------------------------

    def run(self, task: str, history=None, on_progress: ProgressFn | None = None, on_chunk=None) -> Result:
        checks, written = [], set()
        meta = {"capability": self.name, "verified": False, "attempts": 0,
                "files_generated": 0, "files_written": 0, "writes": [], "recovery": [],
                "checks": checks, "command_executed": False, "command_succeeded": False,
                "tests_executed": False, "verification_succeeded": False,
                "requirements_verified": False, "task_complete": False}

        def report(reason, success=False):
            text = f"{reason} Files written: {len(written)}."
            if written:
                text += f" Project: {root}"
            for key in reversed(meta["recovery"]):
                text += f" Recovery: /recover {key}"
            if not success:
                text += " Functionality unverified."
            return Result(success, text, error=None if success else text, metadata=meta)

        try:
            if self.registry is None or "save_text" not in self.registry.names():
                return report("Dev capability requires the tool registry.")
            source_only = task.startswith("--source-only ")
            if source_only:
                task = "--new " + task.removeprefix("--source-only ")
            task, root, new = project(task)
            meta.update(project_dir=str(root), project_kind="new" if new else "existing")
            application = bool(re.search(r"\b(app|application|interactive|cli|gui|website|bot|game|todo)\b", task, re.I))
            context = "New isolated project. No pre-existing tests." if new else "Existing project."
            plan = self._plan(f"{context}\n{task}", on_progress)
            if issue := _plan_issue(plan, self.engine):
                meta["plan_error"] = issue[0]
                return report(f"Invalid implementation plan — {issue[1]}.")
            original = plan
            paths = [f["path"] for f in plan["files"]]
            if len(set(paths)) != len(paths):
                return report("Duplicate file in plan.")
            for name in paths:
                checked_path(root, name)
            target = None
            for attempt in range(1, MAX_ATTEMPTS + 1):
                fresh = new and attempt == 1
                if source_only:
                    info = {"cwd": str(root), "project": "new", "supported": False,
                            "reason": "Source only. No verification command will run.", "blocking": False}
                    candidate = None
                else:
                    info, candidate = preflight(plan, root, new=fresh)
                    if "run_command" not in self.registry.names():
                        return report("Verification tool unavailable.")
                meta["preflight"] = info
                if info["blocking"]:
                    return report(f"Preflight blocked in {root}. {info['reason']} "
                                  "Correct the project or check. For isolated drafts request /dev --source-only.")
                if attempt == 1:
                    target = candidate
                elif target != candidate:
                    return report("Approved test changed. Repair stopped.")
                plan["preflight"] = info
                if on_progress:
                    on_progress(info["reason"])
                if not self.confirm_plan(deepcopy(plan)):
                    return report("Plan rejected by user.")
                if not unchanged(target):
                    return report("Approved test changed.")
                meta["attempts"] = attempt
                batch = Batch(root, paths)
                view = self.registry.for_project(batch, target)
                if on_progress:
                    on_progress(f"Preparing changes (attempt {attempt}/{MAX_ATTEMPTS})...")
                problem = self._implement(task, plan, on_progress, batch, view, meta)
                if problem:
                    return report(problem)
                if not unchanged(target):
                    return report("Approved test changed during preparation.")
                try:
                    batch.commit(new=fresh)
                finally:
                    if batch.recovery:
                        meta["recovery"].append(batch.recovery)
                written.update(paths)
                meta["files_written"] = len(written)
                if source_only:
                    return report("Source draft saved. No tests executed.")
                command = plan["test_command"]
                if on_progress:
                    on_progress("Running approved check...")
                result, check = verify(view, command, target)
                checks.append(check)
                passed = _tests_passed(check)
                meta.update(command_executed=check["executed"], command_succeeded=result.success,
                            verification_succeeded=passed, tests_executed=(check.get("tests_run") or 0) > 0)
                if passed:
                    if not batch.installed():
                        return report("Source changed during verification.")
                    summary = f"Verified against approved pytest scope. {check['passed']} passed."
                    if application or meta.get("demo"):
                        return report(summary + " Interactive behavior and full requirements remain unverified.")
                    meta.update(verified=True, memory_summary=summary)
                    return report(summary, True)
                if result.success:
                    fact = "Command exited 0."
                    if command.startswith("grep "):
                        fact += " grep found a text match."
                    return report(f"{fact} Evidence: {check['evidence']}.")
                if check["runner"] != "pytest" or result.exit_code != 1 or result.status != "failed":
                    code = f" (exit {result.exit_code})" if result.exit_code is not None else ""
                    return report(f"Check outcome: {check['evidence']}{code}.")
                if attempt < MAX_ATTEMPTS:
                    plan = self._replan(result.render(3000), on_progress, task, original)
                    if issue := _plan_issue(plan, self.engine):
                        meta["plan_error"] = issue[0]
                        return report(f"Invalid repair plan — {issue[1]}. pytest exit 1.")
                    if (plan["test_command"] != original["test_command"] or
                            [f["path"] for f in plan["files"]] != paths):
                        return report("Repair changed the approved scope.")
                    if not batch.installed():
                        return report("Source changed during verification.")
            return report(f"Tests still failing after {len(checks)} attempt(s). pytest exit 1.")
        except EditError as exc:
            return report(str(exc))
        except (OSError, UnicodeError):
            return report("File access or atomic update failed. Check project permissions and recovery copies.")
        except Exception as exc:
            return report(f"Development interrupted ({type(exc).__name__}).")

    def _plan(self, task: str, on_progress) -> dict | None:
        if on_progress:
            on_progress("Planning...")
        system = PROMPTS["dev_plan"]["v1"]
        raw = self.engine.chat(system, task, temperature=self.temperature,
                               max_tokens=PLAN_TOKENS, model=self.model, schema=PLAN_SCHEMA)
        return _parse_plan(raw)

    def _replan(self, test_output: str, on_progress, task, original) -> dict | None:
        if on_progress:
            on_progress("Re-planning from test failure...")
        system = PROMPTS["dev_fix"]["v1"]
        raw = self.engine.chat(system, f"Task: {task}\nOriginal scope: {original['files']}\nCheck: {original['test_command']}\nTest command failed. Output:\n\n{test_output[:3000]}",
                               temperature=self.temperature, max_tokens=PLAN_TOKENS, model=self.model)
        return _parse_plan(raw)

    def _implement(self, task, plan, on_progress, batch, view, meta):
        for f in plan["files"]:
            path = f["path"]
            before = batch.before[path]
            existing = before[0].decode() if before else ""
            if on_progress:
                on_progress(f"Preparing {path}")
            prompt = f"Task: {task}\nFile: {path}\nPurpose: {f.get('reason', '')}\n"
            system = PROMPTS["dev_write_file"]["v1"]
            if existing:
                system = ('Return only JSON {"old":"exact unique text","new":"replacement text"}. '
                          "Make one minimal change. Preserve all unrelated content. "
                          "If the relevant text is not visible, return {}.")
                prompt += "Existing text (prefix only if long):\n" + existing[:6000]
            else:
                prompt += "Produce complete file contents. Implement requested interaction, not a sample demo."
            raw = self.engine.chat(system, prompt, temperature=self.temperature,
                                   max_tokens=self.max_tokens, model=self.model)
            if getattr(self.engine, "_last_done", "") == "length":
                meta["generation_error"] = "truncated"
                return f"File generation reached the token limit ({self.max_tokens}). Partial file withheld."
            content = replace_once(existing, raw) if existing else _file_content(raw)
            if not content.strip():
                return "Empty or incomplete generation. Batch withheld."
            if re.search(r"(?im)^\s*(?:#|//)\s*(?:simple |example )?(?:demo|sample)\b", content):
                meta["demo"] = True
            meta["files_generated"] += 1
            if path.endswith(".py"):
                import ast
                try:
                    ast.parse(content)
                except (SyntaxError, ValueError, RecursionError):
                    return "Python syntax check failed. Batch withheld."
                missing = missing_imports(content, batch.root, plan["files"])
                if missing:
                    return "Missing source dependencies: " + ", ".join(missing)
            result = view.execute_result("save_text", {"path": path, "content": content})
            meta["writes"].append(result.facts())
            if not result.success:
                return f"Write blocked ({result.status})."
        return None
