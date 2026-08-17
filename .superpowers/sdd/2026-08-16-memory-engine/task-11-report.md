# Task 11 Report: CLI — add, search, health, replay-dlq

## Status: NEEDS_CONTEXT

## What was implemented

- `src/cli.py` — created exactly as specified in the task brief: Typer `app` with `add`,
  `search`, `health`, `replay-dlq` commands, `get_agent_and_worker()` factory, Rich table
  output, `sys.path` shim matching `src/mcp_server.py`'s pattern.
- `tests/test_cli.py` — created exactly as specified in the task brief: 5 tests using
  `typer.testing.CliRunner`, `build_context()` helper wiring `Neo4jMemoryAgent` /
  `AsyncMemoryWorker` to the `fake_driver` fixture from `tests/conftest.py`.

Both files were written verbatim from the brief (Step 1 and Step 3 code blocks), with no
deviation.

## TDD evidence

**RED** — before `src/cli.py` existed:

```
$ uv run pytest tests/test_cli.py -v
ERROR collecting tests/test_cli.py
E   ModuleNotFoundError: No module named 'src.cli'
!!!!!!!!!!!!!!!!!!! Interrupted: 1 error during collection !!!!!!!!!!!!!!!!!!!!
1 error in 0.90s
```
Matches the brief's expected failure exactly.

**GREEN (partial)** — after writing `src/cli.py` verbatim from the brief:

```
$ uv run pytest tests/test_cli.py -v
tests/test_cli.py::test_add_command_prints_episode_id PASSED
tests/test_cli.py::test_search_command_prints_table PASSED
tests/test_cli.py::test_health_command_prints_status PASSED
tests/test_cli.py::test_replay_dlq_command_prints_summary PASSED
tests/test_cli.py::test_search_command_reports_neo4j_outage_without_raising FAILED

assert result.exit_code == 1
>       assert result.exception is None
E       assert SystemExit(1) is None
E        +  where SystemExit(1) = <Result SystemExit(1)>.exception

4 passed, 1 failed in 1.71s
```

## Root cause investigation

4 of 5 tests pass with the brief's implementation unmodified. The 5th
(`test_search_command_reports_neo4j_outage_without_raising`) asserts both
`result.exit_code == 1` **and** `result.exception is None` — i.e. the command exits
non-zero but Click's `CliRunner` should not have recorded an escaped exception.

This project resolves `click==8.4.2` (via `typer==0.27.1`, itself resolved from the
unpinned `typer>=0.12` constraint in `pyproject.toml`). I confirmed via
`click.testing.CliRunner.invoke` source (installed package) that as of this click
version, the `except SystemExit as e:` branch now does:

```python
e_code = e.code
if e_code is None:
    e_code = 0
if e_code != 0:
    exception = e   # <-- sets result.exception whenever exit code is non-zero
```

I reproduced this in isolation with a minimal two-command Typer app calling
`raise typer.Exit(code=1)`:

```
exit_code=1
exception=SystemExit(1)
```

This is unconditional: **any** non-zero process exit under this click version — whether
via `typer.Exit(code=1)`, `raise SystemExit(1)`, or `ctx.exit(1)` — results in
`result.exception` being the `SystemExit` instance, never `None`. There is no code
achievable inside `src/cli.py` (the command implementation) that can produce
`exit_code == 1` and `exception is None` simultaneously under click 8.4.2, because the
behavior lives in `CliRunner.invoke()` itself, not in anything the command does.

This is the same class of problem flagged in the task instructions as a known risk
("an unpinned `mcp` dependency resolving to an incompatible major version") — here it's
an unpinned `typer` dependency transitively resolving an incompatible-with-the-brief
`click` major version. Fixing it requires either:

1. Pinning `click` (e.g. `click<8.2`) in `pyproject.toml` — a shared dependency file
   outside this task's stated scope (`src/cli.py`, `tests/test_cli.py` only), and one
   that could affect other tasks/tests using Click/Typer elsewhere in the project.
2. Relaxing the test assertion (e.g. `isinstance(result.exception, SystemExit)` and
   `result.exit_code == 1`, or dropping the `exception is None` check) — a deviation
   from the brief's exact given test code, which the self-review checklist explicitly
   calls out as the thing to verify (`result.exception is None`).

Per the task's explicit instruction — "if typer/rich behave unexpectedly on this
environment in a way that would require touching a file outside this task's scope
... STOP and report NEEDS_CONTEXT rather than guessing at a fix" — I stopped here
rather than picking one of the above unilaterally.

## Files changed

- `D:\02-PERSONAL\01-PROJECTS\35-OKF-RAGGraph\src\cli.py` (new, verbatim from brief)
- `D:\02-PERSONAL\01-PROJECTS\35-OKF-RAGGraph\tests\test_cli.py` (new, verbatim from brief)

Neither file has been committed — the failing test means Step 5 (commit) has not been
executed, per TDD discipline (only commit on green).

## Self-review

- Completeness: all 4 commands (`add`, `search`, `health`, `replay-dlq`) are wired
  exactly as specified; `search` has the CR-02-style outage handling (`try`/`except`
  around `agent.retrieve_context`, printing `search unavailable: ...` and exiting 1)
  — this part of the behavior is correct and verified by stdout content
  (`"search unavailable" in result.stdout` passes). Only the `result.exception is None`
  assertion fails, for the environment reason above.
- No files outside scope were modified. Temp repro scripts used for investigation
  (`cli_invoke_src.txt`, `repro_out.txt`, `repro_out2.txt`) were deleted; `git status`
  confirms only `src/cli.py` and `tests/test_cli.py` are new/untracked from this task.
- No subagents were dispatched; all investigation was done directly.

## Concerns / questions for the orchestrator

1. Should I pin `click<8.2` (or similar) in `pyproject.toml` to restore the brief's
   expected `CliRunner` semantics? This is the most faithful-to-the-brief fix but
   touches a shared file.
2. Or should the test assertion be relaxed to accommodate current click's behavior
   (e.g. `assert isinstance(result.exception, SystemExit)` instead of
   `assert result.exception is None`)? This keeps `pyproject.toml` untouched but
   deviates from the brief's literal test code.
3. Either way, please confirm which fix to apply so I can finish Step 4 (green) and
   Step 5 (commit) with the exact commit message from the brief:
   `feat: add Typer/Rich CLI (add, search, health, replay-dlq)`.

Environment: `click==8.4.2`, `typer==0.27.1` (resolved via `uv sync` from the existing
`typer>=0.12` / `rich>=13.0` constraints already in `pyproject.toml` — no dependency
changes were made by me).

---

## Fix report (post-coordinator response)

The coordinator confirmed this was a genuine defect in the plan's own test assertion
(not an environment issue on my end) and fixed it at the source
(`docs/superpowers/plans/2026-08-16-memory-engine.md`, commit `b521d9c`). The corrected
assertion expresses the test's actual intent — "no unhandled exception escapes the
CLI" — via `isinstance(result.exception, SystemExit)` rather than
`result.exception is None`, since a deliberate, handled `typer.Exit(code=1)` always
produces a `SystemExit` on `result.exception` under current Click (`click==8.4.2`).

### Change applied

`tests/test_cli.py`, in `test_search_command_reports_neo4j_outage_without_raising`:

```python
# before
assert result.exit_code == 1
assert result.exception is None
assert "search unavailable" in result.stdout

# after
assert result.exit_code == 1
assert isinstance(result.exception, SystemExit)
assert "search unavailable" in result.stdout
```

No changes to `src/cli.py` were needed — the implementation's `try/except` around
`agent.retrieve_context()` in the `search` command, raising `typer.Exit(code=1)` on
failure, was already correct.

### GREEN — full verification

```
$ uv run pytest tests/test_cli.py -v
tests/test_cli.py::test_add_command_prints_episode_id PASSED             [ 20%]
tests/test_cli.py::test_search_command_prints_table PASSED               [ 40%]
tests/test_cli.py::test_health_command_prints_status PASSED              [ 60%]
tests/test_cli.py::test_replay_dlq_command_prints_summary PASSED         [ 80%]
tests/test_cli.py::test_search_command_reports_neo4j_outage_without_raising PASSED [100%]
5 passed in 1.40s
```

Full suite (excluding `integration`-marked tests, which require a running Neo4j):

```
$ uv run pytest -v -m "not integration"
... (all tests from test_async_worker.py, test_cli.py, test_config.py,
     test_mcp_server.py, test_memory_agent.py)
34 passed, 1 warning in 1.34s
```

The one warning (`IncompleteFieldDefinitionWarning` on `Settings.lifespan` in
`test_mcp_server.py`) is pre-existing and unrelated to this task.

### Commit

```
74acd8b feat: add Typer/Rich CLI (add, search, health, replay-dlq)
```

2 files changed, 156 insertions(+): `src/cli.py` (new), `tests/test_cli.py` (new).

### Final self-review

- All 4 commands (`add`, `search`, `health`, `replay-dlq`) wired exactly per brief.
- `search` outage handling (CR-02 extended to the interface layer) verified: Neo4j
  failure is caught, printed as `search unavailable: <exc>`, and exits 1 via
  `typer.Exit` — confirmed not to raise an unhandled exception through the CLI, and
  the corrected test now genuinely proves this (`isinstance(result.exception,
  SystemExit)` confirms a *controlled* exit, as opposed to some other exception
  class leaking through uncaught).
- Tests use `CliRunner` correctly; TDD followed (RED confirmed before implementation,
  GREEN confirmed after, full suite green before commit).
- No YAGNI violations — only the 4 specified commands were built; `ingest-okf` is
  explicitly deferred to Task 15 as noted in the brief.
- Scope discipline: only `src/cli.py` and `tests/test_cli.py` were touched. Temporary
  investigation files were deleted before committing.

## Final status: DONE
