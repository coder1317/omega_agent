# Testing OMEGA

## v0.3.0 release checks

The full suite passed 345 tests with 10 opt-in live prompt checks skipped. Phase 2B.1 adds 20 tests using temporary vaults. Run `.venv/bin/python -B -m pytest -q tests/test_vault.py tests/test_vault_workspace.py` for discovery, containment, repeat initialization, dashboard links and scoped retrieval. See [installation](INSTALLATION.md) for the full dependency set.

## Phase 2B safety checks

```bash
.venv/bin/python -B -m pytest -q tests/test_phase2b.py
.venv/bin/python -B -m pytest -q -ra
.venv/bin/python -B main.py --doctor
.venv/bin/python -B -m pip check
git diff --check
```

The baseline was 290 passing tests and 10 optional skips. Phase 2B adds 35 isolated tests. The old CLI creation fixture now checks the private project and absence of repository writes. Repair fixtures supply exact replacements. Unsupported pytest plans must be rejected before writes, and the lower-level verifier still rejects forced successful process results without approved scope.

Bare pytest was unavailable on this shell PATH. The active virtual environment contained pytest. A separate approved smoke check ran a copy of tests/test_engine.py in a temporary working directory using the active interpreter and recorded 18 passes from a fresh JUnit report. The missing tests/test_todo.py was never substituted or executed.

## Session thinking

```bash
.venv/bin/python -B -m pytest -q tests/test_thinking.py
.venv/bin/python -B -m pytest -q -ra
OMEGA_MODEL=lfm3:1.7b .venv/bin/python -B benchmark.py --thinking
```

The full suite passed 290 tests with 10 optional prompt tests skipped. The 20 additional cases include toggling, model overrides, mocked tools, private fields, split and incomplete tags, metrics and length stops. The older test that expected an unfinished thinking block to be displayed now requires the text to be withheld and the limit recorded.

The optional live comparison uses loopback Ollama with local fallback disabled. It streams the same arithmetic question in both modes and requests a schema-constrained initial plan for `create a personal todo app` in both modes. It never enters approval, file generation or execution. It prints counts, timings, checks and system memory snapshots without responses or plans. A failed exact-answer check or rejected plan produces exit code 1. Ollama durations in the JSON are nanoseconds.

### Warm LFM3 1.7B sample

| Case | Thinking | Input / generated tokens | Prompt / generation seconds | Wall seconds | Result |
|---|---|---:|---:|---:|---|
| Arithmetic | off | 246 / 200 | 2.58 / 15.70 | 18.33 | Did not return exactly 10 |
| Arithmetic | on | 245 / 188 | 2.76 / 14.69 | 17.47 | Returned exactly 10 |
| Initial plan | off | 250 / 67 | 2.72 / 5.00 | 7.76 | Passed structural validation |
| Initial plan | on | 249 / 800 | 2.63 / 63.19 | 65.85 | Stopped at token limit |

Both runs gave the same check outcomes. The first arithmetic call included 4.38 seconds of cold loading. Its wall time was 22.77 seconds. The first planning comparison took 7.77 seconds off and 64.72 seconds on. The arithmetic check measures exact response format. No test relevance or implementation was evaluated.

The warm comparison used 4096 context tokens and four threads. OMEGA started in 0.253 seconds with 40.61 MiB idle RSS. System-wide available RAM ranged from 1982 to 2087 MiB and swap use from 1554 to 1562 MiB. Other processes, including automated tests during the last plan, can affect those samples. Generated counts include any thinking tokens, with no separate reasoning count reported.

## Phase 2A.1 routing and interaction

Run `.venv/bin/python -B -m pytest -q tests/test_interaction.py` for mocked interaction tests. The full run passed 270 tests with the same 10 optional prompt tests skipped. The Phase 2A baseline was 215 passes.

Use `.venv/bin/python -B benchmark.py --routing` for the optional local comparison. It offers one simulated open_url tool, checks exact arguments, uses temporary audit storage and exits nonzero for incorrect selections. Each model case measures a single selection with identical user and system messages, excluding the normal follow-up model reply. Direct rows time matching and mocked registry dispatch. No browser runs. Durations from Ollama are nanoseconds in the JSON output. Swap counters are system-wide page deltas.

Warm LFM3 1.7B sample, 4096 context, four threads, 40.44 MiB idle RSS and 0.1274 s startup. Available RAM ranged from 2225 to 2248 MiB, swap usage stayed at 1 MiB and no swap pages moved. The search prompt was `open youtube and search for CodeWithHarry`.

| Request | Route | Calls | Input/output tokens | Prompt/generation ms | Selection ms | Mock dispatch ms | Total ms |
|---|---|---:|---|---|---:|---:|---:|
| open youtube | direct | 0 | — | — | 0.121 | 0.145 | 0.266 |
| open youtube | native | 1 | 148/23 | 856/1343 | 2208.26 | 0.214 | 2208.48 |
| open youtube | schema | 1 | 52/19 | 339/1095 | 1445.17 | blocked, wrong arguments | 1445.18 |
| search | direct | 0 | — | — | 0.257 | 0.140 | 0.397 |
| search | native | 1 | 154/27 | 912/1679 | 2602.92 | 0.204 | 2603.12 |
| search | schema | 1 | 58/16 | 401/911 | 1324.24 | 0.278 | 1324.52 |

Before the change, scripted tool calls and final replies reproduced two inference requests per example. With the direct path, 100 mocked agent turns per prompt triggered zero inference requests even during history overflow. Median times including temporary history writes were 0.123 and 0.134 ms. Timing samples are illustrative.

Planning-only probes in disposable workspaces for `create a personal todo app` reproduced a length stop with 212 input and 800 generated tokens in 62.45 s including a 3.07 s model load. A compact schema-constrained plan initially proposed an unsupported command. With clearer command guidance the warm run stopped normally after 250 input and 78 generated tokens in 6.21 s. It passed structural validation. No plan was approved, written to application files or executed. No test relevance was established.

## Phase 2A execution regression results

Baseline 162 passed, 10 opt-in live tests skipped. The final Phase 2A suite passed 215 with the same 10 skipped, no failures and no deselections. The focused run passed 156 including MCP. No model inference is needed for these tests.

```bash
.venv/bin/python -B -m pytest -q tests/test_execution.py
.venv/bin/python -B -m pytest -q tests/test_dev.py tests/test_jarvis.py tests/test_modes.py tests/test_tool_call_fallback.py tests/test_tools.py tests/test_capabilities.py tests/test_mcp_bridge.py tests/test_execution.py
.venv/bin/python -B -m pytest -q -ra
.venv/bin/python -B main.py --doctor
.venv/bin/python -B -m pip check
git diff --check
```

### Before and after

All six initial cases failed before implementation. Run the original regression group with `-k 'dev_never_verifies_failed_or_unknown or denial_and_model_claim'` on tests/test_execution.py. Fixtures use a temporary directory, scripted model and mocked process results. A separate real cat command reads a temporary 5000-character file followed by a missing path.

| Case | Phase 1 observation | Phase 2A observation |
|---|---|---|
| Exit 1 and long stdout | Verified true after clipping | Failed, exit 1 preserved, verified false |
| Exit 1 with short misleading text | No false success, missing structured result | Failed with exit 1 |
| Status-free legacy pass string | Verified true | Unknown, verified false |
| Denial | No false success, missing structured result | Denied, no subprocess |
| Timeout | No false success, missing structured result | Timed out, verified false |
| Same denied call twice then a completion claim | Two gate prompts | One gate prompt, no execution, no completion claim |

The [historical audit](OMEGA_CODEBASE_AUDIT.md) combined destructive replacement and a long failing command. In a disposable directory the result changed from `short True` to `short False`. Whole-file replacement still occurred. The new module also covers clipping both streams, exceptions, zero and skipped tests, malformed reports, mismatched targets, changed tests, approval scope, alternatives, memory and compatibility. The JUnit reader was checked against an actual pytest report from the first 52 execution cases. No generated application code was executed.

Earlier development fakes now provide structured status and report evidence. The todo CLI case verifies the generated file and exact grep command and requires an unverified message. The text-call denial test rejects the model's final claim. The integer tool fixture now checks the actual doubled observation and a separate regression rejects a numeric string.

## Phase 1 checks on 25 December 2026

Run from the checkout with the existing virtual environment.

```bash
.venv/bin/python -B -m pytest -q -ra
.venv/bin/python -B -m pytest -q tests/test_mcp_bridge.py::test_mcp_roundtrip_registers_and_calls
.venv/bin/python -B main.py --doctor
OMEGA_OLLAMA_URL=http://127.0.0.1:1 .venv/bin/python -B main.py /doctor
```

Before changes, 151 passed and 10 live prompt tests skipped. After changes, 162 passed and the same 10 skipped. No deselections. MCP also passed separately in 2.36 seconds. The earlier timeout did not reproduce and remains unexplained. The test fixture directs OMEGA data to a temporary directory. Normal routing tests mock inference and grounding. The MCP test runs its own local stdio server.

## Optional benchmark

```bash
.venv/bin/python -B benchmark.py
OMEGA_NUM_CTX=2048 .venv/bin/python -B benchmark.py
```

Use trusted loopback Ollama. The script checks model residency before each request, runs a greeting twice and measures four other short tasks. For a cold sample wait for the selected model to disappear from the loaded list in --doctor. The default benchmark never unloads models, downloads weights, invokes the registry or loads user history. An already resident model may still reload on configuration changes. Inspect load_s in addition to state.

Startup includes imports and agent construction after Python starts. Idle RSS is the Python process before inference. Each row reports client elapsed time, TTFT to the first content or tool event, server load time, prompt and generation rates from Ollama counts and nanoseconds, plus system memory and swap snapshots. A missing metric is null. JSON and tool cases validate the expected object and call. Other cases check for nonempty completed output only. The benchmark uses temperature zero and caps generation at 128 tokens.

### Measured sample

Dell Latitude 3420, Python 3.14.4, Ollama 0.40.13, lfm3:1.7b Q4_K_M, four CPU threads. /api/ps reported context length 4096 and zero VRAM. Startup took 0.2234 seconds and idle RSS was 39.67 MiB. Swap use remained zero throughout.

| Case | Load s | TTFT s | Prompt tokens/s | Generated tokens/s | Total s | Available MiB before → after |
|---|---:|---:|---:|---:|---:|---:|
| Cold greeting | 4.3935 | 4.8519 | 60.50 | 14.64 | 5.5294 | 4137 → 3105 |
| Warm greeting | 0.0006 | 0.3818 | 70.90 | 12.64 | 1.1726 | 3105 → 3050 |
| Warm factual | 0.0012 | 0.5508 | 61.44 | 19.17 | 0.7064 | 3049 → 3044 |
| Warm reasoning | 0.0009 | 0.4758 | 76.38 | 13.31 | 4.6835 | 3044 → 3033 |
| Warm JSON | 0.0006 | 0.5103 | 71.27 | 14.33 | 1.2079 | 3033 → 3033 |
| Warm simulated tool | 0.0055 | 2.4282 | 89.42 | 12.51 | 2.4914 | 3033 → 3024 |

One run, no statistical averaging. System memory includes other processes. /api/show advertised completion, tools and thinking with Boolean thinking control. Explicit JSON mode produced the expected object. The native tool result selected lookup_weather with Paris. This synthetic case does not establish multi-step reliability.

## Historical audit reproduction

The [audit](OMEGA_CODEBASE_AUDIT.md) describes the original baseline. Run its disposable probes only in a private temporary copy.

```bash
python_bin="$PWD/.venv/bin/python"
work=$(mktemp -d)
mkdir "$work/home"
git archive HEAD | tar -x -C "$work/"
cd "$work"
env -i HOME="$work/home" PATH="$PATH" "$python_bin" -B -m pytest -q -ra
env -i HOME="$work/home" PATH="$PATH" "$python_bin" -B -m pytest -s -o faulthandler_timeout=10 tests/test_mcp_bridge.py::test_mcp_roundtrip_registers_and_calls
```

For the audit's secondary run, use synthetic settings in the disposable copy, set OMEGA_SEARCH_BACKEND=none and OMEGA_OLLAMA_URL=http://127.0.0.1:1 inside env and add `-k 'not mcp_roundtrip_registers_and_calls'`. The default suite includes this test, which requires the optional MCP SDK. To run the audit's Python probes in the copy, use `env -i HOME="$work/home" PATH="$PATH" "$python_bin" -B`.

| tests/test_*.py group | Coverage |
|---|---|
| local | Laptop settings, cloud rejection, diagnostics, lazy imports, mocked benchmark and transport |
| engine, providers | Requests, errors, fallback, streaming, tool payloads and command exclusions |
| capabilities, router, modes, dev | Fake model workflows, aliases, dispatch, project profiles, development attempts and CLI fixture |
| jarvis, tools, tool_call_fallback, mcp_bridge | Gate decisions, file and desktop helpers, Python subprocess, web failures, text calls and local stdio server |
| memory, rag_ingest, vault, vault_workspace | Persistence, trimming, chunks, synthetic vault discovery, exclusive initialization, internal links and scoped retrieval |
| prompt_regression | Ten opt-in tests. Use OMEGA_RUN_PROMPT=1 with an intentionally configured live provider and isolated data directory. |
