# OMEGA repository audit

20 December 2026 · baseline `dae891e` · documentation only

> Historical baseline. [Phase 1](TESTING.md) changed model selection, request options, Python confirmation defaults, authentication plumbing and test isolation. The MCP timeout did not recur. Phase 2A separated process status from display output and added denial and scoped verification controls. Phase 2B replaced the original whole-file path with gated staging, preflight and recovery. The historical probe describes the old behavior. See [current evidence](TESTING.md). Original evidence and line references below remain specific to the audited commit.

**Keep autonomous edits and private retrieval off until the P0 checks pass.** A disposable edit lost its tail and OMEGA marked a failing command verified. The audited default permitted model-generated Python without confirmation. Phase 1 changed that default. Local project questions can enter web search.

Reviewed all 48 tracked Python files including test support and package markers, all 14 root Markdown files, configuration and dependency manifests. See [execution flow](OMEGA_ARCHITECTURE.md), [module inventory](OMEGA_MODULE_INVENTORY.md), [test protocol](TESTING.md), [design debt](OMEGA_TECHNICAL_DEBT.md) and [implementation order](OMEGA_DEVELOPMENT_ROADMAP.md). Locations refer to the baseline. **Reproduced** means an isolated runtime observation. **Trace** means the implementation establishes the behavior or risk. No real private document, external model, desktop action or destructive command was needed for the probes.

## Test and installation evidence

| Check | Observation |
|---|---|
| Default configuration, full pytest run in a copy without .env | 161 collected, **150 passed, 1 failed, 10 skipped** in 52.82 s |
| MCP round trip alone | Same failure in 40.28 s. Zero tools at `tests/test_mcp_bridge.py:88-89`. The timeout comes from `tools/mcp_bridge.py:79-84`. A separate diagnostic sampled the client awaiting initialize at line 102. SDK imports succeeded. Cause unresolved. |
| Checkout routing, search disabled, loopback port 1, MCP round trip deselected | 150 passed, 10 skipped, 1 deselected in 20.30 s. This excludes the failure. |
| Linux, Python 3.14.4, pytest 9.2.0 | pip check clean. Offline dry run satisfied in existing venv with requests 2.34.2, rich 15.0.0, python-dotenv 1.2.4, ddgs 9.16.1, trafilatura 2.3.1, chromadb 1.5.9, pyjokes 0.8.3. MCP 2.3.0 installed separately. |

The ten opt-in live tests at `tests/test_prompt_regression.py:20-24,51,86-88` stayed skipped. No fresh install, Python 3.10–3.13 matrix, real provider quality, browser interaction, user vault, external MCP servers or live embedding service verified. Historical green counts and Ollama inventories are snapshots.

## P0 · data integrity, privacy and execution boundaries

**01 · Whole-file replacement loses data. Reproduced.** `capabilities/dev.py:75-83,91,177-199`, `core/engine.py:256,332-333`, `tools/desktop.py:184-196`. The writer discards read errors, treats empty as absent, shows just 6,000 characters and requests 1,200 output tokens. It accepts nonempty output even at the length limit. An internal Markdown fence can replace the entire document with the first block. Direct writes lack staging, concurrency checks, backup and rollback. Earlier files remain changed after later denial or failure. Reproduce with the script below. Separate probe of `_file_content` with prose around a fenced Python assignment returned only the assignment. Ordinary /code only generates text.

**02 · A failed check can return verified=True. Reproduced.** `tools/desktop.py:163-181` keeps stdout ahead of stderr and appends exit status after clipping. `tools/registry.py:83-86` clips again at 4,000 characters, dropping that status. `capabilities/dev.py:26-36,70-72,136-145` infers success from text. Even an unrelated successful echo qualifies. The todo test at `tests/test_modes.py:66-92` checks a string in HTML, leaving interaction unverified.

**03 · Silent Python and incomplete command policy. Trace.** `config.py:45-61`, `tools/permissions.py:73-75,137-153`, `tools/sandbox.py:33-67`, `tools/desktop.py:36-44,145-169`. Confirmed default classification of run_python is auto. A temporary working directory and resource limits do not confine filesystem access. Non-root proxy variables cannot enforce network isolation. The dangerous-command predicate has only test callers. The separate executable and metacharacter checks are active after approval, but arguments and subcommands are broadly allowed. Tests and package tools run with user privileges. No unsafe command was executed.

**04 · Private prompts enter search. Reproduced at the search boundary.** `main.py:113-119,315-326,455-465`, `capabilities/research.py:15-21`, `capabilities/streamcap.py:50-55`, `tools/web_search.py:53-65,93-102`. Capture `agent.search.search` with a mock returning an empty list. A synthetic /project ask included the file map. Direct invocation of the RAG query handler included the document marker and path. Standard RAG dispatch is separately broken (09). Search-enabled @file research has the same flow. Successful expanded prompts also enter shared history. No external delivery established. This checkout routes dev and code_write to a cloud-named model, so local CLI use alone gives no local inference guarantee.

### Reproduce 01 and 02 together

Run inside the disposable copy from [Testing](TESTING.md), with default settings. The model is scripted, the registry, file writer and command are real. The confirmation callback only belongs in this fixture.

```python
import json, os, tempfile
from pathlib import Path
from core.agent import OmegaAgent
from tools.desktop import run_command

with tempfile.TemporaryDirectory() as directory:
    old = Path.cwd()
    try:
        os.chdir(directory)
        f = Path("sample.txt")
        f.write_text("x" * 6000 + "TAIL")
        Path("big.txt").write_text("a" * 5000)
        cmd = "cat big.txt absent.txt"
        agent = OmegaAgent(confirm_fn=lambda *_: True)
        def reply(system, message, **kwargs):
            if "complete final" in message:
                assert "TAIL" not in message
                agent.engine._last_done = "length"
                return "short"
            return json.dumps(dict(summary="demo", files=[dict(path=str(f))],
                                   test_command=cmd))
        agent.engine.chat = reply
        assert "[exit 1]" in run_command(cmd)
        result = agent.run("dev", "goal")
        print(f.read_text(), result.metadata["verified"])  # short True
    finally:
        os.chdir(old)
```

## P1 · correctness and recovery

**05 · Retry scope changes without plan approval. Reproduced.** `capabilities/dev.py:112-155,162-193`, `capabilities/prompts.py:120-127,145-155`. Script chat replies as plan for one.txt with a missing-file check, first content, revised plan for two.txt with echo ok, second content. Confirmation order was dev_plan, save_text, run_command, save_text, run_command. **Both operations remained gated on each attempt.** Only the first plan was approved. The final report listed only two.txt. Replanning receives the first 3,000 output characters without goal, history, approved plan, explicit command, changes or project profile. Writing sees task, reason and one prefix. The test protection rule exists only in the prompt. The environmental failure prompt requests an empty file list, which validation rejects. Two attempts allow one repair.

**06 · Multi-turn tasks lose context. Reproduced.** `core/agent.py:309-323`, `capabilities/jarvis.py:47-64`, `tools/registry.py:156-170`. Pass a PRIOR history message and record the first request. Only system and current user appear with tools. Later turns include current tool exchanges. Only the no-registry fallback forwards history. Dev ignores it too. Deep research omits it in planning, passes and synthesis (`capabilities/deep_research.py:24-34,62-103`). Failures and tool observations have no durable task record.

**07 · Tool failure can become success. Reproduced.** `tools/registry.py:63-89,169-192`, `capabilities/jarvis.py:65-70`, `capabilities/prompts.py:77-87`. Return two identical structured pwd calls then “Done” from a fake engine and decline both. Two prompts appeared, no command ran, the result was successful. Errors are strings fed back for model-led recovery. No deterministic denial stop, repeated-action guard, dependency check or evidence requirement. Iterations bound model rounds, each may contain many calls. Metadata lists available tools. At exhaustion or empty output another model call runs without schemas. Separately, mocking browser open to return false still produced “Opened” and lowercased a mixed-case path (`tools/desktop.py:56-72`).

**08 · Keyed OpenAI transport fails. Reproduced.** `core/engine.py:93-106,162-169,207-223,412-416,445-463`. Set an engine's provider to openai and openai_key to dummy. Calling chat, consuming chat_stream and calling embed all fail on unexpected keyword headers before HTTP, wrapped for embed. Discovery GET omits authorization. Provider mocks accept arbitrary keywords (`tests/test_providers.py:30-50`). Tool round trip also loses original IDs and type and emits dictionary arguments with synthesized IDs (`core/engine.py:263-281,305-313,465-470`, `tools/registry.py:92-99`). Strict endpoint acceptance unverified.

**09 · Document commands discard their verb. Reproduced.** `main.py:200-201,427-467`. With startup stubbed, capture _rag_command while entering /rag query hello and /rag ingest file.md. It receives hello and file.md. Both hit usage. Address 04 first. Store initialization and ingestion exceptions can propagate through the REPL. Query silently maps embedding and collection query errors to empty results (`rag/store.py:43-70`).

**10 · Retrieval loses and retains incorrect text. Reproduced.** `rag/ingest.py:19-51`, `core/vault.py:40`, `rag/store.py:43-67`. Joining chunks of `"a"*450 + "\n\nXYZ" + "b"*900` loses XYZ because the end moves but the next start advances 650. In temporary Chroma with constant two-dimensional embeddings, reindexing a 1,500-character source as one character left three searchable chunks. No stale-chunk deletion, project filter or distance threshold.

**11 · Model choice and stopping are inconsistent. Trace and probes.** `core/agent.py:263-269,309`, `main.py:77-106,160-167,395-413`, `core/engine.py:90-91,143-150,182-202,345-405,407-443`. The checkout default route overrides interactive selection for ordinary capabilities. Vault pins lfm3:1.7b with a loopback guard. Deep planning and memory summaries omit the capability override. Thinking policy uses the startup/current model even for overrides and sends think=false when disabling is turned off. A simulated streaming connection failure made one POST despite a fallback. OpenAI streaming ignores finish reasons. Interrupted streams can return partial text normally. A simulated length stop showed only the partial chunk while the returned result included a warning (`capabilities/streamcap.py:26-41`, `main.py:124-149`). Streaming /code can similarly hide the missing-fence warning.

**12 · Shared history is fragile. Trace and probe.** `core/memory.py:22-40,54-82,102-123`, `core/agent.py:320-323`. One global path, two non-atomic rewrites per successful turn, no session identity or load-time trimming. User prompt retained, assistant capped at 4,000 characters. Token trimming stops with two messages even if oversized. A 100-character user turn and one-character reply counted 26 against a budget of 5. System, tools, retrieved text and output have no joint budget. Regex cleaning applies only to disk. The default-path fixture at `tests/test_router.py:69-85` can overwrite real history when tests use a normal home.

**13 · File and audit scope. Trace.** `config.py:127-128`, `tools/file_io.py:16-35,50-60`, `tools/desktop.py:75-98,199-209`, `rag/ingest.py:54-73`. Launch directory and data dir include sensitive files. Resolution before unlink means deleting an in-scope symlink can delete its target. Recursive discovery and ingestion lack per-file resolved containment. Named reports overwrite. `tools/permissions.py:78-108,111-118,137-153` previews four arguments, redacts selected keys and logs decisions before execution. No outcome or plan record. Free text can persist sensitive content. Git tracks .env and 87 bytecode files. Tracking alone does not establish credential exposure.

## P2 · resilience and performance

**14 · MCP lifecycle and collisions.** See failure above. `core/agent.py:74-80` caches failed discovery as an empty list. `tools/mcp_bridge.py:59-61,75-84,105-119,123-158,177-189` connects sequentially, leaves timed-out workers without cancellation and derives prefixes from the second argument. Duplicate names replace registry entries by name (`tools/registry.py:30-46`). CLI exits without disconnect (`main.py:172-183`). These code risks do not establish the timeout cause.

**15 · Blocking work.** `tools/web_search.py:24-31,60-65,81-118` waited about 152 ms for a 150 ms sleeping worker despite a 10 ms timeout. Executor shutdown waits. Page fetches, deep passes and MCP starts are serial. `core/project.py:33-52,105-118` traverses ignored trees even beyond the cap and keys by basename. Two synthetic roots ending in foo wrote the same profile. Vault rescans and sorts all matches per question (`core/vault.py:26-48`). Sandbox workdirs are retained and subprocess output is buffered before clipping (`tools/sandbox.py:33-103`, `tools/desktop.py:163-176`). These are code-level costs, not production latency measurements.

**16 · Parsing and test isolation.** `tools/registry.py:68-76,113-153` filters keys without type validation. A valid JSON argument containing a literal closing brace failed recovery. Prose examples can trigger execution. The same brace counter parses dev plans. `requirements.txt:1-13` uses open lower bounds and omits the MCP SDK needed for the unconditional round trip. `tests/test_dev.py:18-32` calls real engine and search paths. Tests depend on local configuration unless isolated.

## P3 · polish and missing capabilities

**17 · Misleading feedback and disconnected features.** Startup/status label every backend Ollama (`main.py:82-84,160-165`, `core/agent.py:247-260`). Search prompts assert grounding whenever enabled even on empty results (`capabilities/base.py:47-57`). PDF appears only in the ingest description (`rag/ingest.py:2,16`). No durable task resume, preference store, scheduling, voice interface or graphical client was found. See the [debt register](OMEGA_TECHNICAL_DEBT.md) for dormant code and duplication. The former monolith is absent, /help and nonstreamed Markdown rendering exist, model lists filter missing names, and token trimming no longer summarizes each pair. No implementation work was performed.
