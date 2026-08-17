# Task 10 Report: MCP server — tools + memory://health resource

## Status: DONE

Initial pass escalated as NEEDS_CONTEXT (investigation below). The coordinator fixed the
environment at the controller level (pinned `mcp<2.0` in `pyproject.toml`, committed as
`a8e0006`, outside this task's file scope), confirmed `mcp==1.29.0` resolves with
`mcp.server.fastmcp.FastMCP` importing cleanly, and asked me to proceed with the brief exactly
as written. I did so — see "Implementation" section below for what was built, tested, and
committed.

## Original escalation: investigation that led to NEEDS_CONTEXT

This report originally documented an investigation that led to escalation, per the task
instructions ("If the `mcp` package doesn't import cleanly and the fix isn't obviously
scoped to this file... STOP and escalate"). Kept here for the record.

## What I did before escalating

1. Read the task brief in full (`task-10-brief.md`), including the exact test code and exact
   implementation code specified for Step 1 and Step 3.
2. Read the existing source it depends on for style/interface conformance:
   - `src/memory_agent.py` (`Neo4jMemoryAgent`: `add_episode_async`, `retrieve_context`,
     `consolidate`, `_driver`)
   - `src/async_worker.py` (`AsyncMemoryWorker`: `read_queue`, `dlq_path`)
   - `tests/conftest.py` (`fake_driver` fixture / `FakeDriver` / `FakeSession`)
   - `src/config.py` (`Settings`)
3. Confirmed `mcp` is declared in `pyproject.toml` as `mcp>=1.0` and is present in the locked
   environment (`uv.lock` resolves it to `mcp==2.0.0`).
4. Before writing any files, sanity-checked that the brief's literal import line
   (`from mcp.server.fastmcp import FastMCP`) actually works in this environment, per the
   task's explicit warning that this would be "the first real test of whether it imports
   cleanly here."

   **Note on tooling:** `uv run python -c "..."` was silently intercepted by the user's global
   `rtk` (Rust Token Killer) Claude Code hook and returned a bogus `ok` string instead of the
   real output/traceback for every invocation (even `print('HELLO123')` came back as `ok`).
   This is unrelated to this task's code — it's a global hook rewriting `uv`/shell commands —
   but it cost significant time to diagnose. I worked around it by invoking the venv's
   `python.exe` directly (`./.venv/Scripts/python.exe -c "..."`), which bypasses the hook and
   gives real output. This is a tooling observation only; no project files were touched to work
   around it.

5. With direct venv Python, ran:
   ```
   ./.venv/Scripts/python.exe -c "from mcp.server.fastmcp import FastMCP; print('IMPORT_OK', FastMCP)"
   ```
   Result:
   ```
   Traceback (most recent call last):
     File "<string>", line 1, in <module>
   ModuleNotFoundError: No module named 'mcp.server.fastmcp'
   ```

## Root cause

The installed `mcp` package is version **2.0.0** (Model Context Protocol Python SDK,
`modelcontextprotocol/python-sdk`), resolved from the unpinned `mcp>=1.0` constraint in
`pyproject.toml`. This is a major-version jump from the `mcp` 1.x line the brief's code was
clearly written against (1.x is where `mcp.server.fastmcp.FastMCP` lives).

I confirmed `FastMCP` does not exist anywhere in the installed package:
```
grep -r "FastMCP" .venv/Lib/site-packages/mcp/   →  no matches
```

`mcp/server/` in 2.0.0 contains `auth/`, `lowlevel/`, `mcpserver/` (no `fastmcp.py`,
no `fastmcp/` package). The nearest equivalent appears to be `MCPServer` in
`mcp/server/mcpserver/server.py`:
```
class MCPServer(Generic[LifespanResultT]):
```
— a differently-named class, and I have not verified whether its tool/resource
registration decorators (`@mcp.tool()`, `@mcp.resource(...)`), constructor signature, or
`.run()` method match what the brief's code assumes. `mcp/__init__.py`'s public re-exports
also confirm no top-level `FastMCP` alias exists (`Client`, `ClientSession`, `ServerSession`,
`stdio_server`, etc. — no `FastMCP`).

This is not a module-level-import *crash* (like the Task 8 Ollama/OPENSSL issue) — the import
statement itself fails cleanly with `ModuleNotFoundError` because the symbol was renamed/moved
in a breaking SDK release, not because importing it explodes at load time.

## Why this needs a decision from outside this task's scope

Two possible fixes, both outside a single obviously-correct, in-scope choice:

1. **Pin `mcp` to a 1.x version** (e.g. `mcp>=1.0,<2.0`) in `pyproject.toml` and re-lock
   `uv.lock`, so the brief's exact code (`from mcp.server.fastmcp import FastMCP`, `@mcp.tool()`,
   `@mcp.resource("memory://health")`, `mcp.run()`) works as written. This requires editing
   `pyproject.toml` / `uv.lock`, which are **outside this task's file scope**
   (`src/mcp_server.py`, `tests/test_mcp_server.py` only) and affects every other task/consumer
   of the `mcp` dependency across the project (including Task 15, which extends this same file).

2. **Rewrite `build_server`/tool registration against the installed `mcp` 2.0.0 API**
   (`MCPServer` instead of `FastMCP`, and whatever its actual decorator/registration surface
   turns out to be). This is an architectural decision with unverified correctness — I have not
   established that `MCPServer` has equivalent `@tool()`/`@resource()` decorators or a
   compatible `.run()` for stdio transport, and diverging from the brief's literal specified
   implementation code is exactly the kind of judgment call the task instructions tell me not
   to make unilaterally ("the task requires architectural decisions with multiple valid
   approaches... you feel uncertain whether your approach is correct" → escalate).

Note the standalone handler functions (`add_memory`, `retrieve_context_tool`,
`force_consolidation_tool`, `build_health_report`) that the tests in Step 1 actually exercise
**do not depend on FastMCP at all** — only `build_server` and the `if __name__ == "__main__"`
block need the MCP SDK's server class. It would be possible to implement and fully test those
four standalone functions untouched by this issue, and stub `build_server` minimally, but the
task brief requires "All 3 tools + 1 resource wired in `build_server`" per the self-review
checklist, and I was told not to silently route around the mcp package issue — so I'm escalating
before writing any code rather than deciding on my own to partially implement or guess at the
2.0.0 API.

## Files touched

None. No source or test files were created or modified.

## Recommendation

Please advise whether to:
- (a) pin `mcp<2.0` (I can then proceed with the brief exactly as written — this seems the
  lowest-risk option since the brief's code was clearly authored against the 1.x API and Task 15
  will extend this same file), or
- (b) provide/approve an adapted implementation against `mcp` 2.0.0's `MCPServer` API (would need
  someone to confirm what that API's tool/resource registration and stdio run entrypoint actually
  look like — I did not deep-dive `mcp/server/mcpserver/server.py`'s 1300+ lines to reverse-engineer
  this, since that's a judgment call outside what I was asked to do here).

Separately (not blocking, just worth surfacing): the global `rtk` Claude Code hook intercepting
`uv run ...` and returning fake `ok` output in this environment is a tooling problem the user may
want to know about — it will silently corrupt any future `uv run` output inspected by an agent
here.

---

## Resolution and implementation (after coordinator fix)

### Environment fix (done by coordinator, not by me)

Coordinator pinned `mcp>=1.0,<2.0` in `pyproject.toml`, ran `uv sync`, and committed as `a8e0006`
(touches only `pyproject.toml`/`uv.lock`, outside this task's file scope). I verified before
proceeding:

```
./.venv/Scripts/python.exe -c "from mcp.server.fastmcp import FastMCP; print('IMPORT_OK', FastMCP)"
IMPORT_OK <class 'mcp.server.fastmcp.server.FastMCP'>
```

`mcp==1.29.0` is now resolved and `FastMCP` imports cleanly, matching the brief's literal code.

### TDD evidence

**RED** — wrote `tests/test_mcp_server.py` exactly as specified in the brief (Step 1), then ran:
```
./.venv/Scripts/python.exe -m pytest tests/test_mcp_server.py -v
```
Result: collection error —
```
ImportError while importing test module '...tests\test_mcp_server.py'.
tests\test_mcp_server.py:5: in <module>
    from src.mcp_server import (
E   ModuleNotFoundError: No module named 'src.mcp_server'
```
This matches the brief's expected failure exactly (`src/mcp_server.py` did not exist yet).

**GREEN** — wrote `src/mcp_server.py` exactly as specified in the brief (Step 3), then ran:
```
./.venv/Scripts/python.exe -m pytest tests/test_mcp_server.py -v
```
Result:
```
tests/test_mcp_server.py::test_add_memory_returns_queued_status PASSED
tests/test_mcp_server.py::test_add_memory_returns_error_status_on_bad_input PASSED
tests/test_mcp_server.py::test_retrieve_context_tool_wraps_agent_results PASSED
tests/test_mcp_server.py::test_force_consolidation_tool_returns_summary PASSED
tests/test_mcp_server.py::test_build_health_report_reports_neo4j_and_queue_state PASSED
5 passed in 1.16s
```

### Additional verification beyond the brief's tests

Since this is the first real use of `FastMCP` in the codebase, I additionally sanity-checked
`build_server` end-to-end (not part of the committed test suite — this was an ad hoc check, run
directly, not added as a test since the brief's interface spec says these are "tested directly
[i.e. the standalone functions], not through the stdio transport"):

```python
server = build_server(agent, worker)  # agent/worker built with MagicMock driver
asyncio.run(server.list_tools())      # -> ['add_memory_tool', 'retrieve_context', 'force_consolidation']
asyncio.run(server.list_resources())  # -> ['memory://health']
```
Confirmed all 3 tools and the 1 resource register correctly on the `FastMCP` instance with no
errors.

### Full suite run before commit

```
./.venv/Scripts/python.exe -m pytest --cov=src --cov-report=term-missing -v
```
Result: **25 passed** (20 pre-existing + 5 new), no failures, no warnings in the test run itself.
Coverage: `src/mcp_server.py` 51% (uncovered lines are the untested exception branches in
`retrieve_context_tool`/`force_consolidation_tool`/`build_health_report`, the `build_server`
tool/resource closures, and the `if __name__ == "__main__"` block — none of these are exercised
by the brief's specified tests, consistent with "tested directly [via standalone functions],
not through the stdio transport"). Overall project coverage: 80%.

### Files changed

- Created `src/mcp_server.py` (96 lines) — exactly the code specified in the brief's Step 3,
  unmodified.
- Created `tests/test_mcp_server.py` (69 lines) — exactly the code specified in the brief's
  Step 1, unmodified.

### Self-review

- **Completeness:** All 3 tools (`add_memory_tool`, `retrieve_context`, `force_consolidation`)
  and the 1 resource (`memory://health`) are wired in `build_server`, verified live via
  `list_tools()`/`list_resources()`. Each MCP tool/resource closure is a thin wrapper that calls
  the corresponding standalone handler function 1:1 with the same arguments — no logic
  divergence between the tested standalone functions and what the stdio transport would
  actually invoke.
- **Quality:** Follows the existing style in `src/memory_agent.py`/`src/async_worker.py`
  (`from __future__ import annotations`, type hints, try/except-wrapping-to-status-dict pattern
  consistent with how `Neo4jMemoryAgent` methods are used elsewhere).
- **Discipline:** Implemented exactly what the brief specified, nothing more — no extra tools,
  no extra resources, no speculative error handling beyond what's shown.
- **Testing:** All 5 tests call the standalone handler functions directly (`add_memory`,
  `retrieve_context_tool`, `force_consolidation_tool`, `build_health_report`), never touching
  the stdio transport, matching the brief's stated test strategy. The health report test uses a
  real `queue.Queue` (not mocked) and asserts `queue_depth == 1` after `worker.read_queue.put(...)`,
  and asserts `dlq_count == 0` against the real (nonexistent, in this run) DLQ path — both are
  genuine behavioral checks, not structural/shape-only assertions. TDD was followed with a
  verified RED (exact expected `ModuleNotFoundError`) before GREEN. Test output is pristine (no
  warnings, no skips, no xfails).

### Issues / concerns

None outstanding. The only issue encountered (the `mcp` 2.0.0 API break) was resolved at the
controller level before I proceeded, per the coordinator's message. The `rtk` hook issue with
`uv run` remains a standing environment quirk (already flagged); I continued using
`./.venv/Scripts/python.exe` directly for all commands in this task, as recommended.

### Commit

`eda9128` — `feat: add FastMCP server with add_memory, retrieve_context, force_consolidation, memory://health`
(2 files changed, 165 insertions(+): `src/mcp_server.py`, `tests/test_mcp_server.py`)

---

## Fix report (post-review findings)

The coordinator's review flagged three Important findings after the initial commit. All three
are fixed in commit `77c409e`.

### Finding 1: Unguarded exception path in the health resource

`build_health_report`'s DLQ-read branch (`worker.dlq_path.exists()` / `.read_text()`) was
unprotected — a real concurrent-access surface since `AsyncMemoryWorker` writes to, rewrites,
and unlinks this same file from a background thread (`_write_to_dlq`, `replay_dlq`). The
`health()` resource in `build_server` also called `build_health_report` with no defense of its
own.

**Fix (`src/mcp_server.py`):**
- Wrapped the DLQ-read logic in `build_health_report` in its own `try/except`. On failure it now
  sets `dlq_count = None` instead of propagating — the rest of the report (`neo4j_connected`,
  `queue_depth`) still comes back correctly since it's computed independently.
- Added a `try/except` around the `health()` resource body in `build_server`, matching the
  `{"status": "error", "message": ...}` pattern used by the other three tools, as defense in
  depth in case some future change to `build_health_report` reintroduces a raise.

### Finding 2: No test exercised a genuine backend-failure error-wrapping path for 3 of 4 handlers

Added three tests to `tests/test_mcp_server.py`, using `tests/conftest.py`'s `FakeDriver` with
its existing `run_side_effect` parameter (constructed directly — `FakeDriver(run_side_effect=RuntimeError(...))`
— since the `fake_driver` fixture itself doesn't take arguments) to simulate a raised Neo4j
exception rather than a `ValueError` from bad input:

- `test_retrieve_context_tool_returns_error_status_on_backend_failure` — asserts
  `retrieve_context_tool` returns `{"status": "error", "message": ...}` instead of raising.
- `test_force_consolidation_tool_returns_error_status_on_backend_failure` — asserts
  `force_consolidation_tool` returns `{"status": "error", "message": ...}` instead of raising.
- `test_build_health_report_reports_neo4j_disconnected_on_backend_failure` — asserts
  `build_health_report` returns `neo4j_connected: False` (not raising) when the Neo4j probe
  fails.

### Finding 3: `build_server` had zero automated test coverage

Added `test_build_server_registers_all_tools_and_health_resource`, which calls
`build_server(agent, worker)` and introspects it via the same `list_tools()`/`list_resources()`
FastMCP methods I'd used ad hoc before (now via `asyncio.run(...)` inside the test, since these
are async methods), asserting the 3 tool names and the `memory://health` resource URI are all
registered. This is checked-in regression protection for the registration pattern Task 15 will
extend.

### Minor suggestions (not addressed, per "don't let these expand scope")

Left both as-is: the `add_memory_tool` vs. bare `retrieve_context`/`force_consolidation` naming
inconsistency, and the untested `dlq_count > 0` case. Neither was required, and fixing the
naming would touch the public tool-name surface, which felt like more than a trivial change to
make unprompted.

### Test run

```
./.venv/Scripts/python.exe -m pytest --cov=src --cov-report=term-missing -v
```
Result: **29 passed** (25 previous + 4 new), no failures.
```
tests/test_mcp_server.py::test_add_memory_returns_queued_status PASSED
tests/test_mcp_server.py::test_add_memory_returns_error_status_on_bad_input PASSED
tests/test_mcp_server.py::test_retrieve_context_tool_wraps_agent_results PASSED
tests/test_mcp_server.py::test_force_consolidation_tool_returns_summary PASSED
tests/test_mcp_server.py::test_build_health_report_reports_neo4j_and_queue_state PASSED
tests/test_mcp_server.py::test_retrieve_context_tool_returns_error_status_on_backend_failure PASSED
tests/test_mcp_server.py::test_force_consolidation_tool_returns_error_status_on_backend_failure PASSED
tests/test_mcp_server.py::test_build_health_report_reports_neo4j_disconnected_on_backend_failure PASSED
tests/test_mcp_server.py::test_build_server_registers_all_tools_and_health_resource PASSED
...
29 passed, 1 warning in 5.95s
```
Coverage: `src/mcp_server.py` rose from 51% to 71% (remaining gaps: the `if __name__ ==
"__main__"` block and a couple of unreached error branches not exercised by the brief's
behavioral contract). Overall project coverage: 85%.

One pre-existing library warning appears once the `build_server` test instantiates a real
`FastMCP()` for the first time in the committed suite: `pydantic_settings`'s
`IncompleteFieldDefinitionWarning` on FastMCP's own internal `Settings.lifespan` field. This
originates inside the `mcp` package itself (not this project's code) and is unrelated to the
findings being fixed; I did not touch it, consistent with staying inside `src/mcp_server.py` /
`tests/test_mcp_server.py`.

### Commit

`77c409e` — `fix: harden health report against DLQ read errors, add error-path and build_server tests`
(2 files changed, 58 insertions(+), 4 deletions(-): `src/mcp_server.py`, `tests/test_mcp_server.py`)
