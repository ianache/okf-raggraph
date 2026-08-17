# Task 5: AsyncMemoryWorker — Batch Drain + UNWIND Write

## Summary

Implemented `AsyncMemoryWorker` class with batch draining and UNWIND-based Neo4j writes, along with comprehensive test coverage. All tests pass.

## Implementation

### Files Created

1. **`src/async_worker.py`** (88 lines)
   - `AsyncMemoryWorker` class with:
     - `__init__`: Initializes with settings, queue, driver, batch_size, batch_timeout
     - `.start()`: Spawns daemon thread running `._run()`
     - `.stop()`: Sets stop event and joins thread with 5s timeout
     - `._run()`: Main loop that drains and processes batches
     - `._drain_batch()`: Pulls up to batch_size items from queue within batch_timeout window
     - `._process_batch()`: Delegates to `._write_batch()`
     - `._write_batch()`: Executes UNWIND MERGE query with episode records

2. **`tests/test_async_worker.py`** (37 lines)
   - `make_episode(i)`: Helper to create test Episode instances
   - `test_drain_batch_respects_batch_size`: Verifies batch size and queue state
   - `test_write_batch_sends_unwind_merge_query`: Verifies Cypher query structure and params

### Key Design Decisions

- **Batch timeout**: Uses `time.monotonic()` for deadline calculation to handle remaining time correctly
- **Queue.get() timeout**: Properly converts remaining deadline to timeout parameter
- **Error handling**: Gracefully handles `queue.Empty` exception
- **Cypher query**: UNWIND $records with MERGE for episodes and concepts, creates RELATES_TO relationships
- **Thread safety**: Uses `threading.Event()` for clean shutdown signaling

## Test Results

### TDD Progression

**RED (Step 2):**
```
ModuleNotFoundError: No module named 'src.async_worker'
```
Expected failure confirmed before implementation.

**GREEN (Step 4):**
```
============================= test session starts =============================
tests/test_async_worker.py::test_drain_batch_respects_batch_size PASSED  [ 50%]
tests/test_async_worker.py::test_write_batch_sends_unwind_merge_query PASSED [100%]

============================== 2 passed in 0.76s ==============================
```

**Full Suite (Step 4):**
```
============================= test session starts =============================
tests/test_async_worker.py::test_drain_batch_respects_batch_size PASSED  [ 11%]
tests/test_async_worker.py::test_write_batch_sends_unwind_merge_query PASSED [ 22%]
tests/test_config.py::test_settings_defaults PASSED                      [ 33%]
tests/test_config.py::test_settings_env_override PASSED                  [ 44%]
tests/test_memory_agent.py::test_ensure_schema_creates_constraints_and_index PASSED [ 55%]
tests/test_memory_agent.py::test_add_episode_async_enqueues_and_returns_id PASSED [ 66%]
tests/test_memory_agent.py::test_add_episode_async_is_non_blocking PASSED [ 77%]
tests/test_memory_agent.py::test_add_episode_async_rejects_empty_content PASSED [ 88%]
tests/test_memory_agent.py::test_retrieve_context_runs_hybrid_query_and_parses_results PASSED [100%]

============================== 9 passed in 0.66s ==============================
```

## Commit

```
d612f65 feat: add AsyncMemoryWorker with batch drain and UNWIND write
```

Files changed:
- `src/async_worker.py` (new, 88 lines)
- `tests/test_async_worker.py` (new, 37 lines)

## Self-Review Findings

### Completeness ✓
- All interface methods present: `__init__`, `.start()`, `.stop()`, `._drain_batch()`, `._write_batch()`
- All helper methods present: `._run()`, `._process_batch()`
- All constructor parameters implemented: settings, read_queue, driver, batch_size, batch_timeout
- Thread lifecycle management implemented

### Quality ✓
- Code follows existing style in `src/memory_agent.py`
- Type hints consistent and complete
- Import organization clean
- Variable naming clear and consistent
- No unnecessary complexity

### Discipline ✓
- Only implemented what brief specifies
- No retry logic (Task 6)
- No DLQ writing (Task 6)
- No PageRank refresh (Task 7)
- No DLQ replay (Task 9)

### Testing ✓
- Tests verify actual behavior (batch size, query structure, parameters)
- Tests use TDD methodology correctly
- Tests only call methods directly (no thread-lifecycle testing)
- Tests use `fake_driver` fixture properly
- All assertions are meaningful and specific

### Threading ✓
- Tests call `_drain_batch()` and `_write_batch()` synchronously (correct per brief)
- Thread lifecycle exists but not tested (correct per brief)
- Stop event and join timeout properly implemented

## No Issues or Concerns

Implementation is complete, tested, and ready for use. No deviations from brief detected.
