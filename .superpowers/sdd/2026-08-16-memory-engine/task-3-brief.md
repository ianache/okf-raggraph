## Task 3: add_episode_async (non-blocking enqueue)

**Files:**
- Modify: `src/memory_agent.py`
- Test: `tests/test_memory_agent.py`

**Interfaces:**
- Consumes: `Episode` dataclass from Task 2.
- Produces: `Neo4jMemoryAgent.add_episode_async(content: str, concepts: list[str] | None = None) -> str` (returns `episode_id`). Later tasks (5, 10, 11) put/get `Episode` objects on `agent.write_queue`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_memory_agent.py (append)
import time

import pytest


def test_add_episode_async_enqueues_and_returns_id(fake_driver):
    settings = Settings(_env_file=None)
    q = queue.Queue()
    agent = Neo4jMemoryAgent(settings, q, driver=fake_driver)

    episode_id = agent.add_episode_async("remember this fact", concepts=["fact"])

    assert isinstance(episode_id, str) and episode_id
    assert q.qsize() == 1
    queued = q.get_nowait()
    assert queued.content == "remember this fact"
    assert queued.concepts == ["fact"]
    assert queued.s0 == settings.salience_s0


def test_add_episode_async_is_non_blocking(fake_driver):
    settings = Settings(_env_file=None)
    agent = Neo4jMemoryAgent(settings, queue.Queue(), driver=fake_driver)

    start = time.perf_counter()
    agent.add_episode_async("fast path")
    elapsed_ms = (time.perf_counter() - start) * 1000

    assert elapsed_ms < 1.0


def test_add_episode_async_rejects_empty_content(fake_driver):
    settings = Settings(_env_file=None)
    agent = Neo4jMemoryAgent(settings, queue.Queue(), driver=fake_driver)

    with pytest.raises(ValueError):
        agent.add_episode_async("   ")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_memory_agent.py -k add_episode_async -v`
Expected: FAIL with `AttributeError: 'Neo4jMemoryAgent' object has no attribute 'add_episode_async'`

- [ ] **Step 3: Implement add_episode_async**

```python
# src/memory_agent.py (add method to Neo4jMemoryAgent)
    def add_episode_async(self, content: str, concepts: list[str] | None = None) -> str:
        if not content or not content.strip():
            raise ValueError("content must be a non-empty string")
        episode_id = f"ep-{time.time_ns()}"
        episode = Episode(
            id=episode_id,
            content=content,
            timestamp=datetime.now(timezone.utc).isoformat(),
            s0=self.settings.salience_s0,
            concepts=concepts or [],
        )
        self.write_queue.put_nowait(episode)
        return episode_id
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_memory_agent.py -k add_episode_async -v`
Expected: PASS (3 tests). Note: the <1ms timing test may be flaky on a loaded CI machine; if it flakes, it is testing the right thing (no network I/O on this path) — do not loosen it by adding I/O, only widen the threshold slightly if needed.

- [ ] **Step 5: Commit**

```bash
git add src/memory_agent.py tests/test_memory_agent.py
git commit -m "feat: add non-blocking add_episode_async (CR-01)"
```

---

