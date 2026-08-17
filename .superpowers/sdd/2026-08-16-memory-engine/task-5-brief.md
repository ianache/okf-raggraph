## Task 5: AsyncMemoryWorker — batch drain + UNWIND write

**Files:**
- Create: `src/async_worker.py`
- Test: `tests/test_async_worker.py`

**Interfaces:**
- Consumes: `Episode` from `src.memory_agent`, `Settings` from `src.config`.
- Produces: `AsyncMemoryWorker(settings, read_queue, driver=None, batch_size=50, batch_timeout=0.5)` with `.start()`, `.stop()`, `._drain_batch() -> list[Episode]`, `._write_batch(batch: list[Episode]) -> None`. Task 6 adds `.execute_batch_with_backoff`, `._write_to_dlq`; Task 7 adds `.refresh_pagerank`; Task 9 adds `.replay_dlq`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_async_worker.py
import queue

from src.async_worker import AsyncMemoryWorker
from src.config import Settings
from src.memory_agent import Episode


def make_episode(i: int) -> Episode:
    return Episode(id=f"ep-{i}", content=f"content {i}", timestamp="2026-08-16T00:00:00+00:00", s0=1.0, concepts=["c1"])


def test_drain_batch_respects_batch_size(fake_driver):
    settings = Settings(_env_file=None)
    q: "queue.Queue[Episode]" = queue.Queue()
    for i in range(5):
        q.put(make_episode(i))
    worker = AsyncMemoryWorker(settings, q, driver=fake_driver, batch_size=3, batch_timeout=0.2)

    batch = worker._drain_batch()

    assert len(batch) == 3
    assert q.qsize() == 2


def test_write_batch_sends_unwind_merge_query(fake_driver):
    settings = Settings(_env_file=None)
    worker = AsyncMemoryWorker(settings, queue.Queue(), driver=fake_driver)
    batch = [make_episode(1), make_episode(2)]

    worker._write_batch(batch)

    query_text, params = fake_driver.session_obj.queries[-1]
    assert "UNWIND $records AS rec" in query_text
    assert "MERGE (e:Episode {id: rec.id})" in query_text
    assert len(params["records"]) == 2
    assert params["records"][0]["id"] == "ep-1"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_async_worker.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.async_worker'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/async_worker.py
from __future__ import annotations

import queue
import threading
import time
from pathlib import Path
from typing import Any

from neo4j import GraphDatabase

from src.config import Settings
from src.memory_agent import Episode


class AsyncMemoryWorker:
    def __init__(
        self,
        settings: Settings,
        read_queue: "queue.Queue[Episode]",
        driver: Any = None,
        batch_size: int = 50,
        batch_timeout: float = 0.5,
    ) -> None:
        self.settings = settings
        self.read_queue = read_queue
        self._driver = driver or GraphDatabase.driver(
            settings.neo4j_uri, auth=(settings.neo4j_user, settings.neo4j_password)
        )
        self.batch_size = batch_size
        self.batch_timeout = batch_timeout
        self.dlq_path = Path(settings.dlq_path)
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _run(self) -> None:
        while not self._stop_event.is_set():
            batch = self._drain_batch()
            if batch:
                self._process_batch(batch)

    def _drain_batch(self) -> list[Episode]:
        batch: list[Episode] = []
        deadline = time.monotonic() + self.batch_timeout
        while len(batch) < self.batch_size:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                batch.append(self.read_queue.get(timeout=remaining))
            except queue.Empty:
                break
        return batch

    def _process_batch(self, batch: list[Episode]) -> None:
        self._write_batch(batch)

    def _write_batch(self, batch: list[Episode]) -> None:
        records = [
            {
                "id": ep.id,
                "content": ep.content,
                "timestamp": ep.timestamp,
                "s0": ep.s0,
                "concepts": ep.concepts,
            }
            for ep in batch
        ]
        cypher = """
        UNWIND $records AS rec
        MERGE (e:Episode {id: rec.id})
        SET e.content = rec.content, e.timestamp = rec.timestamp, e.s0 = rec.s0
        WITH e, rec
        UNWIND rec.concepts AS concept_name
        MERGE (c:Concept {id: concept_name})
        MERGE (e)-[:RELATES_TO]->(c)
        """
        with self._driver.session() as session:
            session.run(cypher, records=records)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_async_worker.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/async_worker.py tests/test_async_worker.py
git commit -m "feat: add AsyncMemoryWorker with batch drain and UNWIND write"
```

---

