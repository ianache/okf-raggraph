# Task 15 Report: Wire ingest_okf_bundle into MCP tool + CLI command

## What was implemented

Exactly as specified in the task brief, with no deviations:

1. **`src/okf_ingest.py`** — added two functions at the bottom, after `resolve_bundle_path`:
   - `ingest_okf_bundle(source: str, settings, driver, ref: str | None = None) -> dict` — resolves the bundle path (local or git) via `resolve_bundle_path`, then delegates to `ingest_bundle`.
   - `ingest_okf_bundle_tool(settings, driver, source: str, ref: str | None = None) -> dict` — wraps `ingest_okf_bundle` in the same `try/except Exception as exc: return {"status": "error", "message": str(exc)}` pattern used by the other MCP-facing tool functions in `src/mcp_server.py`. Note the intentional parameter-order difference from `ingest_okf_bundle` (settings/driver before source) — this was explicitly called out in the task instructions as already-verified-consistent, not something to "fix".

2. **`src/mcp_server.py`** — added `from src.okf_ingest import ingest_okf_bundle_tool` import, and a 4th `@mcp.tool()` function `ingest_okf_bundle(source, ref=None)` inside `build_server`, calling `ingest_okf_bundle_tool(agent.settings, agent._driver, source, ref)`. Placed alongside the other three tool registrations, before the `memory://health` resource.

3. **`src/cli.py`** — added `from src.okf_ingest import ingest_okf_bundle` import, and a new `ingest-okf` command (`ingest_okf(source, ref=typer.Option(None, "--ref"))`) that calls `get_agent_and_worker()`, then `ingest_okf_bundle(source, agent.settings, agent._driver, ref)` inside a try/except that prints a red `ingest-okf failed: ...` message and raises `typer.Exit(code=1)` on error — matching the exact pattern used by the existing `search` command. On success it prints a Rich table titled "OKF ingestion summary" with the summary dict's key/value pairs.

## Tests added (TDD)

- `tests/test_okf_ingest.py`: `test_ingest_okf_bundle_uses_local_path_directly` (plus new imports: `Settings`, `ingest_okf_bundle`).
- `tests/test_mcp_server.py`: `test_ingest_okf_bundle_tool_wraps_ingest_bundle` (plus new import: `ingest_okf_bundle_tool`).
- `tests/test_cli.py`: `test_ingest_okf_command_prints_summary` and `test_ingest_okf_command_reports_failure_without_raising` (using the already-corrected `assert isinstance(result.exception, SystemExit)` per the known plan-defect fix from commit b521d9c / Task 11).

All test code copied verbatim from the brief.

## TDD evidence

**RED** — ran before any implementation changes:

```
uv run pytest tests/test_okf_ingest.py tests/test_mcp_server.py tests/test_cli.py -k "ingest_okf" -v
```

Collection errors for the first two files (expected — symbols don't exist yet):
```
ERROR collecting tests/test_okf_ingest.py
E   ImportError: cannot import name 'ingest_okf_bundle' from 'src.okf_ingest'
ERROR collecting tests/test_mcp_server.py
E   ImportError: cannot import name 'ingest_okf_bundle_tool' from 'src.okf_ingest'
```

Ran `test_cli.py` separately (it collects fine since it only monkeypatches `src.cli.ingest_okf_bundle` by string, doesn't import it) to confirm its two new tests fail for the right reason:
```
tests/test_cli.py::test_ingest_okf_command_prints_summary FAILED
tests/test_cli.py::test_ingest_okf_command_reports_failure_without_raising FAILED
E   AttributeError: module 'src.cli' has no attribute 'ingest_okf_bundle'
2 failed, 5 deselected in 2.18s
```

All four failures are exactly the "symbol doesn't exist yet" failures the brief predicted.

**GREEN** — after implementing Steps 3-5:

```
uv run pytest tests/test_okf_ingest.py tests/test_mcp_server.py tests/test_cli.py -k "ingest_okf" -v
```
```
tests/test_okf_ingest.py::test_ingest_okf_bundle_uses_local_path_directly PASSED
tests/test_mcp_server.py::test_ingest_okf_bundle_tool_wraps_ingest_bundle PASSED
tests/test_cli.py::test_ingest_okf_command_prints_summary PASSED
tests/test_cli.py::test_ingest_okf_command_reports_failure_without_raising PASSED
4 passed, 33 deselected in 1.62s
```

**Full suite** — run once before committing:
```
uv run pytest tests/ -v
```
```
57 passed, 1 warning in 2.08s
```
(The 1 warning is a pre-existing, unrelated `pydantic_settings` `IncompleteFieldDefinitionWarning` about the `lifespan` field, present before this task's changes — not caused by this work.)

## Files changed

- `D:\02-PERSONAL\01-PROJECTS\35-OKF-RAGGraph\src\okf_ingest.py` (+14 lines)
- `D:\02-PERSONAL\01-PROJECTS\35-OKF-RAGGraph\src\mcp_server.py` (+5 lines)
- `D:\02-PERSONAL\01-PROJECTS\35-OKF-RAGGraph\src\cli.py` (+17 lines)
- `D:\02-PERSONAL\01-PROJECTS\35-OKF-RAGGraph\tests\test_okf_ingest.py` (+11 lines)
- `D:\02-PERSONAL\01-PROJECTS\35-OKF-RAGGraph\tests\test_mcp_server.py` (+16 lines)
- `D:\02-PERSONAL\01-PROJECTS\35-OKF-RAGGraph\tests\test_cli.py` (+34 lines)

## Self-review

- **Completeness**: All 5 implementation steps from the brief were followed exactly, plus the test-writing step. The new MCP tool (`ingest_okf_bundle` inside `build_server`) follows the identical `try/except Exception as exc: return {"status": "error", "message": str(exc)}` pattern as the 3 existing tools — verified this lives inside `ingest_okf_bundle_tool` in `okf_ingest.py`, which the MCP tool function delegates to, consistent with how `force_consolidation` delegates to `force_consolidation_tool`. The CLI command follows the exact same catch/print-friendly-error/`typer.Exit(1)` pattern as `search`.
- **Quality**: Code matches existing style in all three files — same import ordering conventions, same Rich `Table` usage pattern as `health`/`search` commands, same docstring-free minimal style as the rest of the module.
- **Discipline**: Implemented only what the brief specified; no extra validation, no extra CLI options, no speculative refactoring.
- **Testing**: TDD followed strictly — tests written first, confirmed failing for the expected reason (import errors / AttributeError), then implementation added, then confirmed passing. Full 57-test suite passes cleanly with no new warnings. Test output is pristine.

## Issues / concerns

None. No blockers encountered; no files outside the task's listed scope were touched; the `Settings.okf_cache_dir` field and `agent.settings` / `agent._driver` attributes needed by the new code already existed exactly as expected from prior tasks.

## Commit

`4204914` — `feat: expose OKF ingestion via MCP tool and ingest-okf CLI command`
