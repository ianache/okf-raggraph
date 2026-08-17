## Task 2: Neo4jMemoryAgent — connection & schema bootstrap

**Files:**
- Create: `src/memory_agent.py`
- Test: `tests/test_memory_agent.py`
- Test: `tests/conftest.py`

**Interfaces:**
- Consumes: `Settings` from `src.config`.
- Produces: `Episode` dataclass (`id: str`, `content: str`, `timestamp: str`, `s0: float`, `concepts: list[str]`), used by Task 3, 5, 6, 9. `Neo4jMemoryAgent(settings, write_queue, driver=None)` with `.ensure_schema()`, `.close()`. `driver` param lets tests inject a fake driver.

- [ ] **Step 1: Write the failing test**

```python
# tests/conftest.py
from unittest.mock import MagicMock

import pytest


class FakeSession:
    def __init__(self, run_results=None, run_side_effect=None):
        self.queries: list[tuple[str, dict]] = []
        self._run_results = run_results or []
        self._run_side_effect = run_side_effect

    def run(self, query, **params):
        self.queries.append((query, params))
        if self._run_side_effect is not None:
            effect = self._run_side_effect
            if isinstance(effect, Exception):
                raise effect
            if callable(effect):
                return effect(query, params)
        result = MagicMock()
        result.__iter__ = lambda self_: iter(self._run_results)
        result.single = lambda: (self._run_results[0] if self._run_results else None)
        return result

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeDriver:
    def __init__(self, run_results=None, run_side_effect=None):
        self.session_obj = FakeSession(run_results=run_results, run_side_effect=run_side_effect)

    def session(self):
        return self.session_obj

    def close(self):
        pass


@pytest.fixture
def fake_driver():
    return FakeDriver()
```

```python
# tests/test_memory_agent.py
import queue

from src.config import Settings
from src.memory_agent import Neo4jMemoryAgent


def test_ensure_schema_creates_constraints_and_index(fake_driver):
    settings = Settings(_env_file=None)
    agent = Neo4jMemoryAgent(settings, queue.Queue(), driver=fake_driver)

    agent.ensure_schema()

    queries = [q for q, _ in fake_driver.session_obj.queries]
    assert any("episode_id" in q for q in queries)
    assert any("concept_id" in q for q in queries)
    assert any("FULLTEXT INDEX" in q for q in queries)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_memory_agent.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.memory_agent'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/memory_agent.py
from __future__ import annotations

import time
import queue
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from neo4j import GraphDatabase

from src.config import Settings


@dataclass
class Episode:
    id: str
    content: str
    timestamp: str
    s0: float
    concepts: list[str] = field(default_factory=list)


class Neo4jMemoryAgent:
    def __init__(
        self,
        settings: Settings,
        write_queue: "queue.Queue[Episode]",
        driver: Any = None,
    ) -> None:
        self.settings = settings
        self.write_queue = write_queue
        self._driver = driver or GraphDatabase.driver(
            settings.neo4j_uri, auth=(settings.neo4j_user, settings.neo4j_password)
        )

    def close(self) -> None:
        self._driver.close()

    def ensure_schema(self) -> None:
        with self._driver.session() as session:
            session.run(
                "CREATE CONSTRAINT episode_id IF NOT EXISTS "
                "FOR (e:Episode) REQUIRE e.id IS UNIQUE"
            )
            session.run(
                "CREATE CONSTRAINT concept_id IF NOT EXISTS "
                "FOR (c:Concept) REQUIRE c.id IS UNIQUE"
            )
            session.run(
                "CREATE FULLTEXT INDEX episode_content IF NOT EXISTS "
                "FOR (e:Episode) ON EACH [e.content]"
            )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_memory_agent.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/memory_agent.py tests/test_memory_agent.py tests/conftest.py
git commit -m "feat: add Neo4jMemoryAgent with schema bootstrap"
```

---

