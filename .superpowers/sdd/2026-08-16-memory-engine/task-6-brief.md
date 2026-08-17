## Task 6: execute_batch_with_backoff + DLQ

**Files:**
- Modify: `src/async_worker.py`
- Test: `tests/test_async_worker.py`

**Interfaces:**
- Produces: `AsyncMemoryWorker.execute_batch_with_backoff(batch: list[Episode]) -> bool`, `AsyncMemoryWorker._retry_write(batch: list[Episode]) -> bool` (retries without touching the DLQ — reused by `replay_dlq` in Task 9), `AsyncMemoryWorker._write_to_dlq(batch: list[Episode]) -> None`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_async_worker.py (append)
import json

import pytest


def test_execute_batch_with_backoff_succeeds_first_try(fake_driver, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)
    settings = Settings(_env_file=None)
    worker = AsyncMemoryWorker(settings, queue.Queue(), driver=fake_driver)

    result = worker.execute_batch_with_backoff([make_episode(1)])

    assert result is True
    assert len(fake_driver.session_obj.queries) == 1


def test_execute_batch_with_backoff_exhausts_retries_and_writes_dlq(tmp_path, monkeypatch):
    sleeps = []
    monkeypatch.setattr("time.sleep", lambda s: sleeps.append(s))
    settings = Settings(_env_file=None, dlq_path=str(tmp_path / "dlq.jsonl"), retry_base_delay=0.01)

    class AlwaysFailDriver:
        class _Session:
            def run(self, *a, **k):
                raise RuntimeError("neo4j down")

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def session(self):
            return self._Session()

    worker = AsyncMemoryWorker(settings, queue.Queue(), driver=AlwaysFailDriver())

    result = worker.execute_batch_with_backoff([make_episode(1)])

    assert result is False
    assert len(sleeps) == settings.retry_max_attempts - 1
    dlq_lines = Path(settings.dlq_path).read_text(encoding="utf-8").splitlines()
    assert len(dlq_lines) == 1
    assert json.loads(dlq_lines[0])["id"] == "ep-1"
```

Add `from pathlib import Path` to the top of `tests/test_async_worker.py` if not already present.

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_async_worker.py -k backoff -v`
Expected: FAIL with `AttributeError: 'AsyncMemoryWorker' object has no attribute 'execute_batch_with_backoff'`

- [ ] **Step 3: Implement backoff + DLQ**

```python
# src/async_worker.py (add imports + methods)
import json
import random
```

```python
# src/async_worker.py (add methods to AsyncMemoryWorker)
    def execute_batch_with_backoff(self, batch: list[Episode]) -> bool:
        if self._retry_write(batch):
            return True
        self._write_to_dlq(batch)
        return False

    def _retry_write(self, batch: list[Episode]) -> bool:
        max_attempts = self.settings.retry_max_attempts
        base_delay = self.settings.retry_base_delay
        for attempt in range(1, max_attempts + 1):
            try:
                self._write_batch(batch)
                return True
            except Exception:
                if attempt == max_attempts:
                    return False
                delay = base_delay * (2 ** (attempt - 1)) + random.uniform(0, base_delay)
                time.sleep(delay)
        return False

    def _write_to_dlq(self, batch: list[Episode]) -> None:
        with self.dlq_path.open("a", encoding="utf-8") as f:
            for ep in batch:
                f.write(
                    json.dumps(
                        {
                            "id": ep.id,
                            "content": ep.content,
                            "timestamp": ep.timestamp,
                            "s0": ep.s0,
                            "concepts": ep.concepts,
                        }
                    )
                    + "\n"
                )
```

Also update `_process_batch` to use the new method:

```python
# src/async_worker.py (replace _process_batch body)
    def _process_batch(self, batch: list[Episode]) -> None:
        self.execute_batch_with_backoff(batch)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_async_worker.py -v`
Expected: PASS (all tests so far)

- [ ] **Step 5: Commit**

```bash
git add src/async_worker.py tests/test_async_worker.py
git commit -m "feat: add retry-with-backoff and DLQ fallback (CR-02)"
```

---

