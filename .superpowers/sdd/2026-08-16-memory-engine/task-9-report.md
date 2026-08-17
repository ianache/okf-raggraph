# Task 9: replay_dlq() - Implementation Report

## Summary
Successfully implemented `AsyncMemoryWorker.replay_dlq()` method for dead-letter-queue recovery. The method reads the DLQ JSONL file, retries each record using exponential backoff, and removes only successfully-replayed lines from the file. On full success, the DLQ file is deleted entirely.

## Implementation Details

### Method: `AsyncMemoryWorker.replay_dlq()`
**Location:** `src/async_worker.py` lines 141-160

**Signature:** `def replay_dlq(self) -> dict[str, int]`

**Returns:** Dictionary with keys:
- `"replayed"`: Number of records successfully written to Neo4j
- `"remaining"`: Number of records that failed and remain in the DLQ file

**Behavior:**
1. Returns `{"replayed": 0, "remaining": 0}` if DLQ file doesn't exist (no error)
2. Reads all lines from the DLQ JSONL file
3. For each non-empty line:
   - Deserializes JSON into Episode record
   - Calls `_retry_write([episode])` for retry logic with exponential backoff
   - On success: increments replayed counter
   - On failure: keeps original line for later retry
4. Writes remaining failed lines back to DLQ file if any failures
5. Deletes DLQ file entirely if all records succeeded (PRD CR-03 requirement)

**Design Decisions:**
- Uses `_retry_write()` instead of `execute_batch_with_backoff()` to prevent double-writing to DLQ (failed replay should stay in file, not be written to DLQ again)
- Preserves original line format when writing back failed records (maintains all data)
- Skips empty lines during processing
- Uses `missing_ok=True` on `unlink()` to avoid errors if file was already deleted

## Testing

### Test Coverage
Three comprehensive test cases covering:

1. **test_replay_dlq_removes_only_succeeded_lines**
   - Tests selective failure (one succeeds, one fails)
   - Verifies only failed records remain in file
   - Verifies correct return counts
   - Uses mock driver that raises RuntimeError for specific record ID

2. **test_replay_dlq_deletes_file_on_full_success**
   - Tests complete success case
   - Verifies file is deleted when all records succeed
   - Verifies return counts show 1 replayed, 0 remaining

3. **test_replay_dlq_no_file_returns_zeroes**
   - Tests missing file case
   - Verifies graceful handling (no exception)
   - Verifies returns {"replayed": 0, "remaining": 0}

### TDD Evidence

**RED (Failing Test):**
```bash
$ uv run pytest tests/test_async_worker.py -k replay_dlq -v
AttributeError: 'AsyncMemoryWorker' object has no attribute 'replay_dlq'
```
All three tests failed with expected AttributeError.

**GREEN (Passing Tests):**
```bash
$ uv run pytest tests/test_async_worker.py -v
============================= 10 passed in 0.58s ================================
tests/test_async_worker.py::test_replay_dlq_removes_only_succeeded_lines PASSED [ 80%]
tests/test_async_worker.py::test_replay_dlq_deletes_file_on_full_success PASSED [ 90%]
tests/test_async_worker.py::test_replay_dlq_no_file_returns_zeroes PASSED [100%]
```
All tests pass including the three new replay_dlq tests.

## Files Changed
1. **src/async_worker.py** (+20 lines)
   - Added `replay_dlq()` method to AsyncMemoryWorker class
   
2. **tests/test_async_worker.py** (+65 lines)
   - Added three test functions with comprehensive coverage

## Commit
**Message:** `feat: add replay_dlq for CR-03 recovery`
**SHA:** 747738e
**Files:** 2 changed, 85 insertions(+)

## Self-Review Findings

### Completeness ✓
- ✅ Implements exact interface specified in brief
- ✅ Returns `{"replayed": N, "remaining": M}` dict
- ✅ Deletes file on full success
- ✅ Keeps only failed lines on partial success
- ✅ Returns zeroes for missing file without error
- ✅ Uses `_retry_write()` for proper retry behavior

### Code Quality ✓
- ✅ Follows existing code style in async_worker.py
- ✅ Proper error handling (missing_ok=True)
- ✅ Clear variable names and logic flow
- ✅ No unnecessary complexity
- ✅ Uses existing infrastructure (dlq_path, _retry_write)

### Testing ✓
- ✅ Tests verify return dict values
- ✅ Tests verify file contents after replay
- ✅ Tests verify file deletion on success
- ✅ Tests verify missing file handling
- ✅ All test setup matches provided brief exactly
- ✅ Tests use appropriate fixtures (tmp_path, monkeypatch, fake_driver)

### Discipline ✓
- ✅ No gold-plating or extra features
- ✅ Focused implementation of specified requirement
- ✅ Only modified specified files (src/async_worker.py, tests/test_async_worker.py)
- ✅ No changes to config, memory_agent, or conftest

## Concerns
None. The implementation is complete, tested, and ready for integration with Task 11's `replay-dlq` CLI command.
