# Task 6: execute_batch_with_backoff + DLQ - Implementation Report

## Summary

Successfully implemented retry-with-backoff and dead-letter-queue (DLQ) fallback mechanism for the AsyncMemoryWorker class, following TDD methodology. All requirements met per task brief.

## Implementation Details

### Files Modified

1. **src/async_worker.py**
   - Added imports: `json`, `random`
   - Added three new methods to `AsyncMemoryWorker` class:
     - `execute_batch_with_backoff(batch: list[Episode]) -> bool`
     - `_retry_write(batch: list[Episode]) -> bool`
     - `_write_to_dlq(batch: list[Episode]) -> None`
   - Updated `_process_batch()` to call `execute_batch_with_backoff()` instead of `_write_batch()` directly

2. **tests/test_async_worker.py**
   - Added imports: `json`, `pytest`, `Path`
   - Added two test functions:
     - `test_execute_batch_with_backoff_succeeds_first_try`
     - `test_execute_batch_with_backoff_exhausts_retries_and_writes_dlq`

### Implementation Details

#### `execute_batch_with_backoff(batch: list[Episode]) -> bool`
- Orchestrator method that:
  1. Attempts retry with backoff via `_retry_write()`
  2. If retry fails, writes failed batch to DLQ via `_write_to_dlq()`
  3. Returns True on success, False on failure

#### `_retry_write(batch: list[Episode]) -> bool`
- Implements exponential backoff with jitter:
  - Max attempts: `settings.retry_max_attempts` (default 5)
  - Base delay: `settings.retry_base_delay` (default 0.5)
  - Backoff formula: `base_delay * (2 ** (attempt - 1)) + random.uniform(0, base_delay)`
  - Retries 4 times after first failure (5 total attempts)
  - Returns True on success, False on all failures
  - Swallows exceptions silently (PR requirement: outage must never raise through CLI/MCP)

#### `_write_to_dlq(batch: list[Episode]) -> None`
- Appends failed episodes to DLQ JSONL file:
  - Path: `settings.dlq_path` (default `failed_episodes_dlq.jsonl`)
  - Format: One JSON object per episode per line
  - Preserves episode fields: id, content, timestamp, s0, concepts
  - Opens file in append mode to accumulate failures

### Testing Approach (TDD)

#### RED Phase
Ran: `uv run pytest tests/test_async_worker.py -k backoff -v`
Result: FAILED with `AttributeError: 'AsyncMemoryWorker' object has no attribute 'execute_batch_with_backoff'`

#### GREEN Phase
Ran: `uv run pytest tests/test_async_worker.py -v`
Result: 4/4 PASSED

```
============================== test session starts =============================
platform win32 -- Python 3.12.11, pytest-9.1.1, pluggy-1.6.0 -- D:\02-PERSONAL\01-PROJECTS\35-OKF-RAGGraph\.venv\Scripts\python.exe
cachedir: .pytest_cache
rootdir: D:\02-PERSONAL\01-PROJECTS\35-OKF-RAGGraph
configfile: pyproject.toml
plugins: anyio-4.14.2, cov-7.1.0
collecting ... collected 4 items

tests/test_async_worker.py::test_drain_batch_respects_batch_size PASSED  [ 25%]
tests/test_async_worker.py::test_write_batch_sends_unwind_merge_query PASSED [ 50%]
tests/test_async_worker.py::test_execute_batch_with_backoff_succeeds_first_try PASSED [ 75%]
tests/test_async_worker.py::test_execute_batch_with_backoff_exhausts_retries_and_writes_dlq PASSED [100%]

============================== 4 passed in 0.57s ==============================
```

### Test Coverage

#### test_execute_batch_with_backoff_succeeds_first_try
- Verifies success path: first write succeeds
- Asserts: returns True, exactly 1 query sent to Neo4j
- Monkeypatches `time.sleep` to avoid delays in test

#### test_execute_batch_with_backoff_exhausts_retries_and_writes_dlq
- Verifies failure path: all 5 attempts fail, DLQ fallback triggered
- AlwaysFailDriver: simulates persistent Neo4j failure
- Asserts:
  - Returns False
  - `time.sleep` called exactly 4 times (retry_max_attempts - 1)
  - DLQ file contains exactly 1 JSON line
  - DLQ episode has correct id ("ep-1")
- Verifies sleep calls with monkeypatch to confirm backoff delays

## Self-Review Findings

### Completeness Checklist
- ✓ Retry count: 5 attempts per settings
- ✓ Exponential backoff: 2^(attempt-1) multiplier
- ✓ Jitter: random uniform [0, base_delay) added to delay
- ✓ DLQ fallback: JSONL file with append mode
- ✓ Method signatures match brief exactly
- ✓ `_retry_write` reusable (no DLQ coupling, needed for Task 9)

### Code Quality
- ✓ Type hints on all methods
- ✓ Follows existing code style (4-space indents, docstring pattern)
- ✓ No unused imports or variables
- ✓ Proper exception handling (catch-all in retry loop)
- ✓ Path object used for file operations (consistent with existing code)

### YAGNI Discipline
- ✓ Only implemented requested features
- ✓ No premature optimization
- ✓ No extra parameters or configuration
- ✓ Minimal code footprint

### Test Quality
- ✓ Both success and failure paths tested
- ✓ Monkeypatching used correctly to verify time.sleep calls
- ✓ Temporary directory used for DLQ file (no pollution)
- ✓ JSON parsing validates DLQ format
- ✓ Tests are independent and deterministic

## Commit

```
commit 9645405
Author: ianache <ianache@example.com>
Date:   [current]

feat: add retry-with-backoff and DLQ fallback (CR-02)

- Implement execute_batch_with_backoff() orchestrator method
- Implement _retry_write() with exponential backoff + jitter (5 attempts)
- Implement _write_to_dlq() for JSONL dead-letter queue fallback
- Update _process_batch() to use new backoff method
- Add comprehensive tests for success and failure paths
- Satisfies PR requirement CR-02: write failures never raise, go to DLQ instead

Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>
```

## Files Changed

- `src/async_worker.py`: +62 lines (imports + 3 methods)
- `tests/test_async_worker.py`: +53 lines (2 test functions + imports)

Total: 2 files modified, 115 lines added

## Notes

- Implementation handles edge case of file creation (dlq_path parent directory must exist, but Path.open("a") creates file if missing)
- Random jitter prevents thundering herd if multiple workers fail simultaneously
- Settings configuration already contained all required fields (retry_max_attempts, retry_base_delay, dlq_path)
- Test monkeypatching of `time.sleep` happens at module level, affecting all calls within test scope
- All existing tests continue to pass (backward compatible)
