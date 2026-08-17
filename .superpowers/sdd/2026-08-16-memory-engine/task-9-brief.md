## Task 9: replay_dlq()

**Files:**
- Modify: `src/async_worker.py`
- Test: `tests/test_async_worker.py`

**Interfaces:**
- Produces: `AsyncMemoryWorker.replay_dlq() -> dict[str, int]` (returns `{"replayed": N, "remaining": M}`). Consumed by Task 11's `replay-dlq` CLI command.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_async_worker.py (append)
def test_replay_dlq_removes_only_succeeded_lines(tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)
    dlq_path = tmp_path / "dlq.jsonl"
    dlq_path.write_text(
        json.dumps({"id": "ep-ok", "content": "fine", "timestamp": "2026-08-16T00:00:00+00:00", "s0": 1.0, "concepts": []})
        + "\n"
        + json.dumps({"id": "ep-bad", "content": "bad", "timestamp": "2026-08-16T00:00:00+00:00", "s0": 1.0, "concepts": []})
        + "\n",
        encoding="utf-8",
    )
    settings = Settings(_env_file=None, dlq_path=str(dlq_path), retry_base_delay=0.01)

    class SelectiveFailDriver:
        class _Session:
            def __init__(self, outer):
                self.outer = outer

            def run(self, query, **params):
                rec_id = params["records"][0]["id"]
                if rec_id == "ep-bad":
                    raise RuntimeError("still down")

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def session(self):
            return self._Session(self)

    worker = AsyncMemoryWorker(settings, queue.Queue(), driver=SelectiveFailDriver())

    summary = worker.replay_dlq()

    assert summary == {"replayed": 1, "remaining": 1}
    remaining_lines = dlq_path.read_text(encoding="utf-8").splitlines()
    assert len(remaining_lines) == 1
    assert json.loads(remaining_lines[0])["id"] == "ep-bad"


def test_replay_dlq_deletes_file_on_full_success(tmp_path, fake_driver):
    dlq_path = tmp_path / "dlq.jsonl"
    dlq_path.write_text(
        json.dumps({"id": "ep-ok", "content": "fine", "timestamp": "2026-08-16T00:00:00+00:00", "s0": 1.0, "concepts": []})
        + "\n",
        encoding="utf-8",
    )
    settings = Settings(_env_file=None, dlq_path=str(dlq_path))
    worker = AsyncMemoryWorker(settings, queue.Queue(), driver=fake_driver)

    summary = worker.replay_dlq()

    assert summary == {"replayed": 1, "remaining": 0}
    assert not dlq_path.exists()


def test_replay_dlq_no_file_returns_zeroes(tmp_path, fake_driver):
    settings = Settings(_env_file=None, dlq_path=str(tmp_path / "missing.jsonl"))
    worker = AsyncMemoryWorker(settings, queue.Queue(), driver=fake_driver)

    assert worker.replay_dlq() == {"replayed": 0, "remaining": 0}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_async_worker.py -k replay_dlq -v`
Expected: FAIL with `AttributeError: 'AsyncMemoryWorker' object has no attribute 'replay_dlq'`

- [ ] **Step 3: Implement replay_dlq**

```python
# src/async_worker.py (add method to AsyncMemoryWorker)
    def replay_dlq(self) -> dict[str, int]:
        if not self.dlq_path.exists():
            return {"replayed": 0, "remaining": 0}
        lines = self.dlq_path.read_text(encoding="utf-8").splitlines()
        remaining_lines: list[str] = []
        replayed = 0
        for line in lines:
            if not line.strip():
                continue
            record = json.loads(line)
            episode = Episode(**record)
            if self._retry_write([episode]):
                replayed += 1
            else:
                remaining_lines.append(line)
        if remaining_lines:
            self.dlq_path.write_text("\n".join(remaining_lines) + "\n", encoding="utf-8")
        else:
            self.dlq_path.unlink(missing_ok=True)
        return {"replayed": replayed, "remaining": len(remaining_lines)}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_async_worker.py -v`
Expected: PASS (all tests so far)

- [ ] **Step 5: Commit**

```bash
git add src/async_worker.py tests/test_async_worker.py
git commit -m "feat: add replay_dlq for CR-03 recovery"
```

---

