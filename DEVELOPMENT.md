# Development Guide

## Layout
```
main.py            CLI entry (REPL, commands)
config.py          env-driven configuration
core/              engine (model transport), agent, memory, logger, project intelligence, vault retrieval
capabilities/      chat, research, deep_research, market_analysis, code_write, code_debugger, jarvis, dev
tools/             registry (tool loop + gate), result, verification, permissions, desktop, sandbox, file_io, web_search, mcp_bridge
rag/               chroma store + ingestion
tests/             pytest suite
```

## Conventions
- One engine (`core/engine.py`) owns all model traffic; typed errors (`OllamaError` family).
- Capabilities return `Result(success, output, sources, metadata, error)` — never raise through the REPL.
- Registered tools use `ToolRegistry.execute_result` and the agent gate. `execute` renders the same call as a string. See [security limits](SECURITY.md) for exclusions.
- Prompts are versioned in `capabilities/prompts.py` (`PROMPTS[key][active]`).
- Use [isolated tests](TESTING.md) and stub external services by default.

## Adding a capability
1. Class in `capabilities/`, extend `StreamCapability`, set `name`/`prompt_key`/temperature/max_tokens.
2. Add its prompt to `prompts.py`.
3. Register in `core/agent.py` (`self.capabilities[name] = ...`).
4. Add a slash command in `main.py` `_CAP_MAP` + banner.
5. Tests.

## Tool execution and verification

Use tools/result.py ToolResult for handlers. Set status at the point where the operation is observed. Valid statuses are success, failed, denied, timed_out, unavailable, invalid and unknown. A process needs an integer exit code for success. Output and error are separate bounded fields. The registry measures elapsed milliseconds including permission wait. facts() omits both streams and arguments. Legacy strings remain readable but have unknown execution status.

The agent registers structured desktop handlers. Direct desktop text functions remain compatibility helpers and do not provide a permission boundary. Call the agent registry for model-driven work. Registration does not automatically install a gate in a standalone registry.

JARVIS passes a task-local outcome list to run_tool_loop. It records status separately from model-visible text, blocks repeated denials after argument filtering and sends errors to the next bounded round. Failed and denied actions remain in the final report even when alternatives succeed. A normal reply can succeed as a conversation with verified=false. Only tool status is authoritative. The original two-value loop return remains available.

### Plan diagnostics

The initial Ollama plan request uses a JSON schema and an 800-token output limit. The prompt asks for under 200 tokens. Repairs and other providers use the same local validation without requiring that schema. A length stop rejects even parseable JSON. The parser accepts a JSON object or a fenced JSON document. Command checks use the same allowlist as execution. Passing these checks grants no permission.

A rejected plan reports a sanitized reason. The metadata field `plan_error` distinguishes `truncated`, `malformed_json`, `missing_field`, `unsupported_operation` and `validation_failed`. No raw plan, command or rejected path is included in those diagnostics. Always review test relevance and file paths before approval.

### Phase 2B edit and recovery workflow

- `/dev --here` edits the current project. The default from OMEGA and requests recognized as new builds use a unique directory beneath OMEGA_DATA_DIR/generated. Use `/dev --new` to explicitly isolate a task. No global directory change occurs.
- Preflight checks the working directory, interpreter or executable, pytest installation, approved test file and matching source. Missing, linked, mismatched, broad or unsupported pytest scopes stop before writing. Simple ls, pwd, echo and restricted grep requests receive an explicit limited-evidence warning. Other unsupported checks stop. No dependencies are installed. Top-level Python import inspection is best effort and cannot check dynamic imports, plugin behavior or package versions.
- Fresh projects have no inherited tests. Use `/dev --source-only` for an isolated draft without running a check. This still requires a plan and individual save permissions. It never establishes verification.
- New content may use one outer fence. Existing nonempty UTF-8 files require a unique exact old/new JSON replacement against the visible prefix. The complete original is retained locally. Oversized edits, linked files, protected names, test files, unreadable inputs and incomplete generations stop the batch. Python syntax and direct dependencies are checked without running the source.
- The CLI previews each diff through the save gate. All files are staged before replacement. Unchanged-original checks precede per-file atomic installation. A later installation error triggers best-effort rollback. Approved writes remain on disk after a failed or denied test.
- `/recover` lists recent IDs. From the original directory use `/recover <id>` to review restoration of replaced files. The gate asks before applying each restore. The current file must still match the installed digest. Restoration creates a reverse recovery copy. New files are never deleted by this command. Backups are private plaintext in OMEGA_DATA_DIR/recovery and have no automatic expiry.
- Command approval shows the exact target, report path, working directory and active interpreter. Both pytest command forms use `sys.executable -m pytest` in that directory. A changed test invalidates authorization. The approved target is never silently exchanged for a generated test, a different module or an entire suite.

### Development verification scope

- The plan approval includes test relevance. The exact command, including any temporary report destination, then passes the normal command gate. One repair may repeat the same file list and check after renewed approval. Recovery copies cover replaced files.
- The supported scope is one Python source file and one pre-existing, matching test module. For widget.py, an example is `python3 -m pytest -q tests/test_widget.py`. Direct pytest is also recognized. Only -q, -v, -x and --disable-warnings are accepted as optional flags for verified checks.
- tools/verification.py snapshots the test module before the write. It requests a fresh JUnit XML report inside a temporary directory and checks exit zero, unchanged test digest, matching testcase module, positive consistent count and no failures, errors or skips. Test modules and reports over 1 MiB are ineligible. Missing or malformed evidence fails closed. The XML parser loads only when needed.
- Result metadata distinguishes files_generated, files_written, writes, command_executed, command_succeeded, verification_succeeded and verified. checks retains bounded per-attempt status, exit, duration, clipping, runner, evidence reason and pass count. Unsupported or limited checks leave verified=false even on exit zero. A failed result can still include successful writes.
- Verified applies only to the approved test scope. A passing scoped check can set verification_succeeded while an application request still has verified=false. requirements_verified and task_complete remain false without independent acceptance evidence. The person approving must judge relevance. Naming and report validation cannot prove semantic coverage, runner integrity or a working application. Broad suites, multiple generated files and other runners remain unverified.

See [testing](TESTING.md) for reproducible cases and [security](SECURITY.md) for remaining limits.
