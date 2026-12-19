# Security Model

## Permission tiers
- **auto** (`OMEGA_AUTO_TOOLS`): `web_search, open_url, find_file, tell_joke, read_file, run_python` — run silently only when `OMEGA_AUTO_EXECUTE=1`.
- **confirm**: `run_command, launch_app, save_text, delete_file` — always ask `Allow? [y/N]`. Unclassified tools (including every MCP tool) always land in confirm; explicit confirm entries beat auto.
- **dev plan approval**: the `/dev` loop additionally requires plan approval before any file is written; each write is still individually gated and audited.

## Hard refusals (before the gate)
- Dangerous shell patterns: sudo, rm -rf, mkfs, dd if=, shutdown/reboot, fork bomb, curl|sh, chmod 777, chown -R, mv → /dev/null.
- Shell metacharacters (`&&`, `;`, `|`, `>`, backticks, `$()`...) — single-command allowlist only (`ls`, `git`, `pytest`, `python3 -m pytest`, ...).
- `env`/`printenv` removed (secret dump); arbitrary `python3` refused — code execution goes through the sandbox (`run_python`: subprocess, rlimits, temp dir, best-effort network block).

## Data protection
- File reads/writes/deletes restricted to the project dir and `~/.omega` (path-traversal guarded).
- Persisted history is regex-scrubbed for leaked secrets; audit-log args redact password/token/secret/api_key keys and truncate long values.
- API keys come only from `.env`/environment; never in source or logs.

## Audit trail
Every tool decision (auto/confirmed/denied/failed) appends to `~/.omega/audit.jsonl`. Review with `/audit 20`.

## Known limitations
- Sandbox network isolation is enforced only when running as root (`unshare -rn`); otherwise proxy-blocking is best-effort.
- The dev loop's test command runs with the user's permissions after explicit approval — by design, gated by the confirm tier.
