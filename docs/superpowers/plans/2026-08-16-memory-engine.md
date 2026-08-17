# Memory Engine Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a decoupled, asynchronous, Neo4j-backed episodic-semantic memory engine — a `Neo4jMemoryAgent` core, a background `AsyncMemoryWorker` with DLQ resilience, an MCP stdio server, a Typer/Rich CLI, and OKF v0.2 bundle ingestion feeding the same graph.

**Architecture:** A `queue.Queue` decouples the fast synchronous write path (`add_episode_async`) from a background thread (`AsyncMemoryWorker`) that batches writes into Neo4j via `UNWIND`, retries with backoff, and falls back to a JSONL dead-letter queue. Reads run a single hybrid Cypher query combining exponential temporal salience with GDS PageRank. The MCP server and CLI are thin wrappers over the same `Neo4jMemoryAgent`/`AsyncMemoryWorker` pair. OKF v0.2 bundles are ingested as `:Concept` nodes into the identical schema, so ingested knowledge is retrievable through the same hybrid query without a separate code path.

**Tech Stack:** Python >=3.11, `uv` + `pyproject.toml`, `neo4j` (official driver), Neo4j 5 Community + GDS plugin (via `docker-compose`), `ollama` (official client), `mcp` (FastMCP), `typer`, `rich`, `pydantic-settings`, `pyyaml`, `pytest` + `pytest-cov`.

**Spec:** `docs/superpowers/specs/2026-08-16-memory-engine-design.md` (implements `requirements/PRD.md`)

## Global Constraints

- `add_episode_async()` MUST return in under 1ms — no network I/O on that path (PRD CR-01).
- On Neo4j outage, writes MUST go to the DLQ without raising an exception through the CLI or MCP server (PRD CR-02).
- `replay-dlq` MUST insert DLQ records into Neo4j and leave the file empty on full success (PRD CR-03).
- Retry policy is exactly 5 attempts, exponential backoff, with jitter.
- File paths are fixed and flat: `src/memory_agent.py`, `src/async_worker.py`, `src/mcp_server.py`, `src/cli.py`, `src/okf_ingest.py`, `src/config.py` — no `src/<package>/` nesting, so `pytest tests/ -v --cov=src` and `python src/cli.py health` work exactly as PRD specifies.
- OKF-ingested concepts are stored as `:Concept` nodes in the *same* schema/label consolidation uses — one retrieval path, not two.
- OKF trust tier (`verified_tier`) is stored as metadata only in v1 — it does NOT affect the hybrid retrieval score formula `S(t) + coalesce(c.globalRelevance, 0.0)`.
- Consolidation runs only on-demand via `force_consolidation` — no background scheduler.
- Dependencies managed with `uv`; Neo4j via `docker-compose` (`neo4j:5-community` + GDS plugin); Ollama assumed already running locally at `http://localhost:11434`, default model `llama3.1`.

---

## Task 1: Project scaffolding & config

**Files:**
- Create: `pyproject.toml`
- Create: `docker-compose.yml`
- Create: `.env.example`
- Create: `src/config.py`
- Test: `tests/test_config.py`

**Interfaces:**
- Produces: `Settings` (pydantic-settings `BaseSettings` subclass) with fields: `neo4j_uri: str`, `neo4j_user: str`, `neo4j_password: str`, `ollama_host: str`, `ollama_model: str`, `salience_s0: float`, `salience_lambda: float`, `dlq_path: str`, `queue_maxsize: int`, `retry_max_attempts: int`, `retry_base_delay: float`, `okf_cache_dir: str`, `pagerank_relationship_type: str`. All later tasks import `Settings` from `src.config`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_config.py
import os

from src.config import Settings


def test_settings_defaults():
    settings = Settings(_env_file=None)
    assert settings.neo4j_uri == "bolt://localhost:7687"
    assert settings.neo4j_user == "neo4j"
    assert settings.ollama_host == "http://localhost:11434"
    assert settings.ollama_model == "llama3.1"
    assert settings.salience_s0 == 1.0
    assert settings.salience_lambda == 0.05
    assert settings.dlq_path == "failed_episodes_dlq.jsonl"
    assert settings.retry_max_attempts == 5
    assert settings.pagerank_relationship_type == "RELATED_TO"


def test_settings_env_override(monkeypatch):
    monkeypatch.setenv("NEO4J_URI", "bolt://otherhost:7687")
    monkeypatch.setenv("OLLAMA_MODEL", "nemotron-3-nano")
    settings = Settings(_env_file=None)
    assert settings.neo4j_uri == "bolt://otherhost:7687"
    assert settings.ollama_model == "nemotron-3-nano"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_config.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.config'` (or `src` has no `__init__.py` yet — that's fine, pytest with rootdir-relative imports works via `pyproject.toml`'s `[tool.pytest.ini_options]` `pythonpath`).

- [ ] **Step 3: Create pyproject.toml**

```toml
[project]
name = "memory-engine"
version = "0.1.0"
description = "Dynamic episodic-semantic memory engine with MCP + CLI interfaces"
requires-python = ">=3.11"
dependencies = [
    "neo4j>=5.0",
    "ollama>=0.3",
    "mcp>=1.0",
    "typer>=0.12",
    "rich>=13.0",
    "pydantic-settings>=2.0",
    "pyyaml>=6.0",
]

[dependency-groups]
dev = [
    "pytest>=8.0",
    "pytest-cov>=5.0",
]

[tool.pytest.ini_options]
pythonpath = ["."]
markers = [
    "integration: requires a running docker-compose Neo4j instance",
]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src"]
```

- [ ] **Step 4: Create docker-compose.yml**

```yaml
services:
  neo4j:
    image: neo4j:5-community
    ports:
      - "7474:7474"
      - "7687:7687"
    environment:
      NEO4J_AUTH: neo4j/localtest123
      NEO4J_PLUGINS: '["graph-data-science"]'
      NEO4J_dbms_security_procedures_unrestricted: gds.*
    volumes:
      - neo4j_data:/data

volumes:
  neo4j_data:
```

- [ ] **Step 5: Create .env.example**

```bash
NEO4J_URI=bolt://localhost:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=localtest123
OLLAMA_HOST=http://localhost:11434
OLLAMA_MODEL=llama3.1
SALIENCE_S0=1.0
SALIENCE_LAMBDA=0.05
DLQ_PATH=failed_episodes_dlq.jsonl
QUEUE_MAXSIZE=10000
RETRY_MAX_ATTEMPTS=5
RETRY_BASE_DELAY=0.5
OKF_CACHE_DIR=~/.cache/memory-engine/okf-bundles
PAGERANK_RELATIONSHIP_TYPE=RELATED_TO
```

- [ ] **Step 6: Write src/config.py**

```python
# src/config.py
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "localtest123"

    ollama_host: str = "http://localhost:11434"
    ollama_model: str = "llama3.1"

    salience_s0: float = 1.0
    salience_lambda: float = 0.05

    dlq_path: str = "failed_episodes_dlq.jsonl"
    queue_maxsize: int = 10_000
    retry_max_attempts: int = 5
    retry_base_delay: float = 0.5

    okf_cache_dir: str = "~/.cache/memory-engine/okf-bundles"

    pagerank_relationship_type: str = "RELATED_TO"
```

- [ ] **Step 7: Run test to verify it passes**

Run: `uv sync && uv run pytest tests/test_config.py -v`
Expected: PASS (2 tests)

- [ ] **Step 8: Commit**

```bash
git add pyproject.toml docker-compose.yml .env.example src/config.py tests/test_config.py
git commit -m "feat: add project scaffolding, docker-compose, and Settings config"
```

---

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

## Task 4: retrieve_context (hybrid Cypher query)

**Files:**
- Modify: `src/memory_agent.py`
- Test: `tests/test_memory_agent.py`

**Interfaces:**
- Produces: `Neo4jMemoryAgent.retrieve_context(query: str, top_k: int = 5) -> list[dict[str, Any]]`, each dict has keys `id`, `content`, `timestamp`, `score`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_memory_agent.py (append)
def test_retrieve_context_runs_hybrid_query_and_parses_results(fake_driver):
    fake_driver.session_obj._run_results = [
        {"id": "ep-1", "content": "matched episode", "timestamp": "2026-08-16T00:00:00+00:00", "score": 1.23}
    ]
    settings = Settings(_env_file=None)
    agent = Neo4jMemoryAgent(settings, queue.Queue(), driver=fake_driver)

    results = agent.retrieve_context("matched", top_k=5)

    assert results == [
        {"id": "ep-1", "content": "matched episode", "timestamp": "2026-08-16T00:00:00+00:00", "score": 1.23}
    ]
    query_text, params = fake_driver.session_obj.queries[-1]
    assert "db.index.fulltext.queryNodes" in query_text
    assert "coalesce" in query_text
    assert params["search_query"] == "matched"
    assert params["top_k"] == 5
    assert params["decay_lambda"] == settings.salience_lambda
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_memory_agent.py -k retrieve_context -v`
Expected: FAIL with `AttributeError: 'Neo4jMemoryAgent' object has no attribute 'retrieve_context'`

- [ ] **Step 3: Implement retrieve_context**

```python
# src/memory_agent.py (add method to Neo4jMemoryAgent)
    def retrieve_context(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        cypher = """
        CALL db.index.fulltext.queryNodes('episode_content', $search_query) YIELD node AS e
        OPTIONAL MATCH (e)-[:RELATES_TO]->(c:Concept)
        WITH e, coalesce(max(c.globalRelevance), 0.0) AS relevance
        WITH e, relevance,
             e.s0 * exp(-$decay_lambda * ((datetime().epochSeconds - datetime(e.timestamp).epochSeconds) / 3600.0)) AS salience
        RETURN e.id AS id, e.content AS content, e.timestamp AS timestamp,
               salience + relevance AS score
        ORDER BY score DESC
        LIMIT $top_k
        """
        with self._driver.session() as session:
            result = session.run(
                cypher, search_query=query, decay_lambda=self.settings.salience_lambda, top_k=top_k
            )
            return [dict(record) for record in result]
```

**Ruling note (added after implementation):** the original snippet above passed `query=query` as a bound Cypher parameter into `session.run(cypher, query=query, ...)` — but `cypher` already binds positionally to `run`'s first parameter, which both the real `neo4j` driver and this plan's `FakeSession` name `query`. Passing a second `query=` keyword collides with that positional binding and raises `TypeError: got multiple values for argument 'query'` — a real bug in this reference code, not a fixture problem. Fixed by renaming the bound parameter to `search_query` throughout (Cypher placeholder, the `session.run` kwarg, and the test's `params[...]` assertion) — `tests/conftest.py` needs no change at all.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_memory_agent.py -k retrieve_context -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/memory_agent.py tests/test_memory_agent.py
git commit -m "feat: add hybrid retrieve_context (salience + PageRank)"
```

---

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

## Task 7: GDS PageRank refresh after successful batch

**Files:**
- Modify: `src/async_worker.py`
- Test: `tests/test_async_worker.py`

**Interfaces:**
- Produces: `AsyncMemoryWorker.refresh_pagerank() -> None`. `_process_batch` calls it only after a successful `execute_batch_with_backoff`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_async_worker.py (append)
def test_refresh_pagerank_projects_writes_and_drops_graph(fake_driver):
    settings = Settings(_env_file=None)
    worker = AsyncMemoryWorker(settings, queue.Queue(), driver=fake_driver)

    worker.refresh_pagerank()

    queries = [q for q, _ in fake_driver.session_obj.queries]
    assert any("gds.graph.drop" in q for q in queries)
    assert any("gds.graph.project" in q for q in queries)
    assert any("gds.pageRank.write" in q for q in queries)


def test_process_batch_refreshes_pagerank_only_on_success(fake_driver, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)
    settings = Settings(_env_file=None)
    worker = AsyncMemoryWorker(settings, queue.Queue(), driver=fake_driver)
    calls = []
    worker.refresh_pagerank = lambda: calls.append("refreshed")

    worker._process_batch([make_episode(1)])

    assert calls == ["refreshed"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_async_worker.py -k pagerank -v`
Expected: FAIL with `AttributeError: 'AsyncMemoryWorker' object has no attribute 'refresh_pagerank'`

- [ ] **Step 3: Implement refresh_pagerank**

```python
# src/async_worker.py (add method to AsyncMemoryWorker)
    def refresh_pagerank(self) -> None:
        rel_type = self.settings.pagerank_relationship_type
        with self._driver.session() as session:
            session.run("CALL gds.graph.drop('concept-graph', false)")
            session.run(
                "CALL gds.graph.project('concept-graph', 'Concept', $rel_type)",
                rel_type=rel_type,
            )
            session.run(
                "CALL gds.pageRank.write('concept-graph', {writeProperty: 'globalRelevance'})"
            )
            session.run("CALL gds.graph.drop('concept-graph')")
```

```python
# src/async_worker.py (replace _process_batch body)
    def _process_batch(self, batch: list[Episode]) -> None:
        if self.execute_batch_with_backoff(batch):
            self.refresh_pagerank()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_async_worker.py -v`
Expected: PASS (all tests so far)

- [ ] **Step 5: Commit**

```bash
git add src/async_worker.py tests/test_async_worker.py
git commit -m "feat: refresh GDS PageRank after each successful batch commit"
```

---

## Task 8: consolidate() via Ollama (force_consolidation)

**Files:**
- Modify: `src/memory_agent.py`
- Test: `tests/test_memory_agent.py`

**Interfaces:**
- Produces: `Neo4jMemoryAgent.consolidate(episode_ids: list[str] | None = None) -> dict[str, int]` (returns `{"concepts_created": N}`). Consumed by Task 10's `force_consolidation` MCP tool.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_memory_agent.py (append)
def test_consolidate_creates_concepts_from_ollama_response(fake_driver, monkeypatch):
    settings = Settings(_env_file=None)
    fake_driver.session_obj._run_results = [
        {"id": "ep-1", "content": "the sky is blue", "timestamp": "2026-08-16T00:00:00+00:00"}
    ]
    agent = Neo4jMemoryAgent(settings, queue.Queue(), driver=fake_driver)

    class FakeOllamaClient:
        def __init__(self, host):
            self.host = host

        def chat(self, model, messages):
            return {
                "message": {
                    "content": '[{"name": "sky-color", "description": "The sky appears blue."}]'
                }
            }

    monkeypatch.setattr("src.memory_agent.Client", FakeOllamaClient)

    summary = agent.consolidate()

    assert summary == {"concepts_created": 1}
    merge_queries = [q for q, p in fake_driver.session_obj.queries if "MERGE (c:Concept" in q]
    assert merge_queries


def test_consolidate_returns_zero_when_no_episodes(fake_driver):
    settings = Settings(_env_file=None)
    fake_driver.session_obj._run_results = []
    agent = Neo4jMemoryAgent(settings, queue.Queue(), driver=fake_driver)

    summary = agent.consolidate()

    assert summary == {"concepts_created": 0}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_memory_agent.py -k consolidate -v`
Expected: FAIL with `AttributeError: 'Neo4jMemoryAgent' object has no attribute 'consolidate'`

- [ ] **Step 3: Implement consolidate**

```python
# src/memory_agent.py (add import at top)
import json

from ollama import Client
```

```python
# src/memory_agent.py (add methods to Neo4jMemoryAgent)
    def consolidate(self, episode_ids: list[str] | None = None) -> dict[str, int]:
        episodes = self._fetch_episodes(episode_ids)
        if not episodes:
            return {"concepts_created": 0}
        concepts = self._ollama_abstract(episodes)
        self._write_concepts(concepts)
        return {"concepts_created": len(concepts)}

    def _fetch_episodes(self, episode_ids: list[str] | None) -> list[dict[str, Any]]:
        if episode_ids:
            cypher = "MATCH (e:Episode) WHERE e.id IN $ids RETURN e.id AS id, e.content AS content, e.timestamp AS timestamp"
            params = {"ids": episode_ids}
        else:
            cypher = "MATCH (e:Episode) RETURN e.id AS id, e.content AS content, e.timestamp AS timestamp ORDER BY e.timestamp DESC LIMIT 50"
            params = {}
        with self._driver.session() as session:
            result = session.run(cypher, **params)
            return [dict(record) for record in result]

    def _ollama_abstract(self, episodes: list[dict[str, Any]]) -> list[dict[str, str]]:
        client = Client(host=self.settings.ollama_host)
        episode_lines = "\n".join(f"- {ep['content']}" for ep in episodes)
        prompt = (
            "Abstract the following episodic events into a JSON array of semantic "
            "concepts. Each item must be an object with exactly the keys "
            '"name" and "description". Respond with ONLY the JSON array, no prose.\n\n'
            f"Events:\n{episode_lines}"
        )
        response = client.chat(
            model=self.settings.ollama_model,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = response["message"]["content"]
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return []
        if not isinstance(parsed, list):
            return []
        return [item for item in parsed if isinstance(item, dict) and item.get("name")]

    def _write_concepts(self, concepts: list[dict[str, str]]) -> None:
        with self._driver.session() as session:
            for concept in concepts:
                session.run(
                    """
                    MERGE (c:Concept {id: $id})
                    SET c.name = $name, c.description = $description
                    """,
                    id=concept["name"],
                    name=concept["name"],
                    description=concept.get("description", ""),
                )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_memory_agent.py -v`
Expected: PASS (all tests so far)

- [ ] **Step 5: Commit**

```bash
git add src/memory_agent.py tests/test_memory_agent.py
git commit -m "feat: add consolidate() episodic-to-semantic abstraction via Ollama"
```

---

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

## Task 10: MCP server — tools + memory://health resource

**Files:**
- Create: `src/mcp_server.py`
- Test: `tests/test_mcp_server.py`

**Interfaces:**
- Consumes: `Neo4jMemoryAgent` (Tasks 2-4, 8), `AsyncMemoryWorker` (Tasks 5-9).
- Produces: `build_server(agent, worker) -> FastMCP` and standalone handler functions `add_memory(agent, content, concepts=None) -> dict`, `retrieve_context_tool(agent, query, top_k=5) -> dict`, `force_consolidation_tool(agent, episode_ids=None) -> dict`, `build_health_report(agent, worker) -> dict`, tested directly (not through the stdio transport). Task 15 adds `ingest_okf_bundle_tool`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_mcp_server.py
import queue

from src.async_worker import AsyncMemoryWorker
from src.config import Settings
from src.mcp_server import (
    add_memory,
    build_health_report,
    force_consolidation_tool,
    retrieve_context_tool,
)
from src.memory_agent import Neo4jMemoryAgent


def make_agent_and_worker(fake_driver):
    settings = Settings(_env_file=None)
    q = queue.Queue()
    agent = Neo4jMemoryAgent(settings, q, driver=fake_driver)
    worker = AsyncMemoryWorker(settings, q, driver=fake_driver)
    return agent, worker


def test_add_memory_returns_queued_status(fake_driver):
    agent, _ = make_agent_and_worker(fake_driver)

    result = add_memory(agent, "hello world")

    assert result["status"] == "queued"
    assert "episode_id" in result


def test_add_memory_returns_error_status_on_bad_input(fake_driver):
    agent, _ = make_agent_and_worker(fake_driver)

    result = add_memory(agent, "   ")

    assert result["status"] == "error"
    assert "message" in result


def test_retrieve_context_tool_wraps_agent_results(fake_driver):
    fake_driver.session_obj._run_results = [
        {"id": "ep-1", "content": "hi", "timestamp": "2026-08-16T00:00:00+00:00", "score": 1.0}
    ]
    agent, _ = make_agent_and_worker(fake_driver)

    result = retrieve_context_tool(agent, "hi", top_k=3)

    assert result["status"] == "ok"
    assert result["results"][0]["id"] == "ep-1"


def test_force_consolidation_tool_returns_summary(fake_driver):
    fake_driver.session_obj._run_results = []
    agent, _ = make_agent_and_worker(fake_driver)

    result = force_consolidation_tool(agent)

    assert result == {"status": "ok", "summary": {"concepts_created": 0}}


def test_build_health_report_reports_neo4j_and_queue_state(fake_driver):
    agent, worker = make_agent_and_worker(fake_driver)
    worker.read_queue.put("placeholder")

    report = build_health_report(agent, worker)

    assert report["neo4j_connected"] is True
    assert report["queue_depth"] == 1
    assert report["dlq_count"] == 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_mcp_server.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.mcp_server'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/mcp_server.py
from __future__ import annotations

import sys
from pathlib import Path

# Allow `from src.X import Y` to resolve both when this file is run
# directly (`python src/mcp_server.py`, per the PRD's literal command —
# a direct script run only puts this file's own directory on sys.path,
# not the repo root) and when imported normally as `src.mcp_server`
# under pytest (where the repo root is already on sys.path via
# pyproject.toml's `pythonpath = ["."]`, making this a harmless no-op).
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from typing import Any

from mcp.server.fastmcp import FastMCP

from src.async_worker import AsyncMemoryWorker
from src.memory_agent import Neo4jMemoryAgent


def add_memory(agent: Neo4jMemoryAgent, content: str, concepts: list[str] | None = None) -> dict[str, Any]:
    try:
        episode_id = agent.add_episode_async(content, concepts)
        return {"status": "queued", "episode_id": episode_id}
    except Exception as exc:
        return {"status": "error", "message": str(exc)}


def retrieve_context_tool(agent: Neo4jMemoryAgent, query: str, top_k: int = 5) -> dict[str, Any]:
    try:
        results = agent.retrieve_context(query, top_k)
        return {"status": "ok", "results": results}
    except Exception as exc:
        return {"status": "error", "message": str(exc)}


def force_consolidation_tool(agent: Neo4jMemoryAgent, episode_ids: list[str] | None = None) -> dict[str, Any]:
    try:
        summary = agent.consolidate(episode_ids)
        return {"status": "ok", "summary": summary}
    except Exception as exc:
        return {"status": "error", "message": str(exc)}


def build_health_report(agent: Neo4jMemoryAgent, worker: AsyncMemoryWorker) -> dict[str, Any]:
    try:
        with agent._driver.session() as session:
            session.run("RETURN 1")
        neo4j_connected = True
    except Exception:
        neo4j_connected = False
    dlq_count = 0
    if worker.dlq_path.exists():
        dlq_count = sum(1 for line in worker.dlq_path.read_text(encoding="utf-8").splitlines() if line.strip())
    return {
        "neo4j_connected": neo4j_connected,
        "queue_depth": worker.read_queue.qsize(),
        "dlq_count": dlq_count,
    }


def build_server(agent: Neo4jMemoryAgent, worker: AsyncMemoryWorker) -> FastMCP:
    mcp = FastMCP("memory-engine")

    @mcp.tool()
    def add_memory_tool(content: str, concepts: list[str] | None = None) -> dict[str, Any]:
        return add_memory(agent, content, concepts)

    @mcp.tool()
    def retrieve_context(query: str, top_k: int = 5) -> dict[str, Any]:
        return retrieve_context_tool(agent, query, top_k)

    @mcp.tool()
    def force_consolidation(episode_ids: list[str] | None = None) -> dict[str, Any]:
        return force_consolidation_tool(agent, episode_ids)

    @mcp.resource("memory://health")
    def health() -> dict[str, Any]:
        return build_health_report(agent, worker)

    return mcp


if __name__ == "__main__":
    from src.config import Settings
    import queue as _queue

    settings = Settings()
    shared_queue: "_queue.Queue" = _queue.Queue(maxsize=settings.queue_maxsize)
    agent = Neo4jMemoryAgent(settings, shared_queue)
    agent.ensure_schema()
    worker = AsyncMemoryWorker(settings, shared_queue)
    worker.start()
    server = build_server(agent, worker)
    server.run()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_mcp_server.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/mcp_server.py tests/test_mcp_server.py
git commit -m "feat: add FastMCP server with add_memory, retrieve_context, force_consolidation, memory://health"
```

---

## Task 11: CLI — add, search, health, replay-dlq

**Files:**
- Create: `src/cli.py`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: `Neo4jMemoryAgent`, `AsyncMemoryWorker`, `build_health_report` from Tasks 2-10.
- Produces: Typer `app` in `src/cli.py`, with commands `add`, `search`, `health`, `replay-dlq`. Task 15 adds `ingest-okf`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_cli.py
import queue

from typer.testing import CliRunner

import src.cli as cli_module
from src.async_worker import AsyncMemoryWorker
from src.config import Settings
from src.memory_agent import Neo4jMemoryAgent

runner = CliRunner()


def build_context(fake_driver):
    settings = Settings(_env_file=None)
    q = queue.Queue()
    agent = Neo4jMemoryAgent(settings, q, driver=fake_driver)
    worker = AsyncMemoryWorker(settings, q, driver=fake_driver)
    return agent, worker


def test_add_command_prints_episode_id(fake_driver, monkeypatch):
    agent, worker = build_context(fake_driver)
    monkeypatch.setattr(cli_module, "get_agent_and_worker", lambda: (agent, worker))

    result = runner.invoke(cli_module.app, ["add", "remember this"])

    assert result.exit_code == 0
    assert "ep-" in result.stdout


def test_search_command_prints_table(fake_driver, monkeypatch):
    fake_driver.session_obj._run_results = [
        {"id": "ep-1", "content": "match", "timestamp": "2026-08-16T00:00:00+00:00", "score": 1.0}
    ]
    agent, worker = build_context(fake_driver)
    monkeypatch.setattr(cli_module, "get_agent_and_worker", lambda: (agent, worker))

    result = runner.invoke(cli_module.app, ["search", "match"])

    assert result.exit_code == 0
    assert "ep-1" in result.stdout


def test_health_command_prints_status(fake_driver, monkeypatch):
    agent, worker = build_context(fake_driver)
    monkeypatch.setattr(cli_module, "get_agent_and_worker", lambda: (agent, worker))

    result = runner.invoke(cli_module.app, ["health"])

    assert result.exit_code == 0
    assert "neo4j_connected" in result.stdout


def test_replay_dlq_command_prints_summary(tmp_path, fake_driver, monkeypatch):
    agent, worker = build_context(fake_driver)
    worker.dlq_path = tmp_path / "missing.jsonl"
    monkeypatch.setattr(cli_module, "get_agent_and_worker", lambda: (agent, worker))

    result = runner.invoke(cli_module.app, ["replay-dlq"])

    assert result.exit_code == 0
    assert "replayed" in result.stdout


def test_search_command_reports_neo4j_outage_without_raising(fake_driver, monkeypatch):
    agent, worker = build_context(fake_driver)

    def boom(*args, **kwargs):
        raise RuntimeError("neo4j down")

    monkeypatch.setattr(agent, "retrieve_context", boom)
    monkeypatch.setattr(cli_module, "get_agent_and_worker", lambda: (agent, worker))

    result = runner.invoke(cli_module.app, ["search", "anything"])

    assert result.exit_code == 1
    # click's CliRunner always sets result.exception to the SystemExit for
    # any non-zero exit code -- even a deliberate, handled typer.Exit(1).
    # "no raised exception through the CLI" means no UNHANDLED exception:
    # verify it's the controlled SystemExit from typer.Exit(), not some
    # other exception class leaking past the try/except in the command.
    assert isinstance(result.exception, SystemExit)
    assert "search unavailable" in result.stdout
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_cli.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.cli'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/cli.py
from __future__ import annotations

import sys
from pathlib import Path

# See src/mcp_server.py for why this is here: makes `from src.X import Y`
# resolve when this file is run directly as `python src/cli.py` (the
# PRD's literal command), not only when imported as `src.cli` under pytest.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import queue

import typer
from rich.console import Console
from rich.table import Table

from src.async_worker import AsyncMemoryWorker
from src.config import Settings
from src.memory_agent import Neo4jMemoryAgent
from src.mcp_server import build_health_report

app = typer.Typer(help="memory-engine administrative CLI")
console = Console()


def get_agent_and_worker() -> tuple[Neo4jMemoryAgent, AsyncMemoryWorker]:
    settings = Settings()
    shared_queue: "queue.Queue" = queue.Queue(maxsize=settings.queue_maxsize)
    agent = Neo4jMemoryAgent(settings, shared_queue)
    worker = AsyncMemoryWorker(settings, shared_queue)
    return agent, worker


@app.command()
def add(content: str, concept: list[str] = typer.Option(None, "--concept", "-c")) -> None:
    agent, _ = get_agent_and_worker()
    episode_id = agent.add_episode_async(content, concepts=concept or None)
    console.print(f"Queued episode [bold green]{episode_id}[/bold green]")


@app.command()
def search(query: str, top_k: int = typer.Option(5, "--top-k")) -> None:
    agent, _ = get_agent_and_worker()
    try:
        results = agent.retrieve_context(query, top_k)
    except Exception as exc:
        console.print(f"[bold red]search unavailable:[/bold red] {exc}")
        raise typer.Exit(code=1)
    table = Table(title="retrieve_context results")
    table.add_column("id")
    table.add_column("content")
    table.add_column("score")
    for row in results:
        table.add_row(row["id"], row["content"], f"{row['score']:.4f}")
    console.print(table)


@app.command()
def health() -> None:
    agent, worker = get_agent_and_worker()
    report = build_health_report(agent, worker)
    table = Table(title="memory-engine health")
    table.add_column("field")
    table.add_column("value")
    for key, value in report.items():
        table.add_row(key, str(value))
    console.print(table)


@app.command(name="replay-dlq")
def replay_dlq() -> None:
    _, worker = get_agent_and_worker()
    summary = worker.replay_dlq()
    console.print(f"replayed={summary['replayed']} remaining={summary['remaining']}")


if __name__ == "__main__":
    app()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_cli.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/cli.py tests/test_cli.py
git commit -m "feat: add Typer/Rich CLI (add, search, health, replay-dlq)"
```

---

## Task 12: OKF ingestion — frontmatter/body parsing + bundle traversal

**Files:**
- Create: `src/okf_ingest.py`
- Test: `tests/test_okf_ingest.py`

**Interfaces:**
- Produces: `RESERVED_FILENAMES: set[str]`, `OkfConcept` dataclass (`concept_id: str`, `frontmatter: dict`, `body: str`, `file_path: Path`), `walk_bundle(bundle_path: Path) -> list[Path]`, `parse_concept_file(path: Path, bundle_root: Path) -> OkfConcept | None`, `derive_trust_tier(frontmatter: dict) -> str`. Consumed by Task 13.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_okf_ingest.py
from pathlib import Path

from src.okf_ingest import derive_trust_tier, parse_concept_file, walk_bundle


def write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_walk_bundle_skips_reserved_filenames(tmp_path):
    write(tmp_path / "index.md", "no frontmatter here")
    write(tmp_path / "log.md", "# log")
    write(tmp_path / "concepts" / "a.md", "---\ntype: Metric\n---\nbody")

    files = walk_bundle(tmp_path)

    assert files == [tmp_path / "concepts" / "a.md"]


def test_parse_concept_file_extracts_frontmatter_and_body(tmp_path):
    path = tmp_path / "tables" / "orders.md"
    write(
        path,
        "---\n"
        "type: BigQuery Table\n"
        "title: Customer Orders\n"
        "description: One row per order.\n"
        "---\n\n"
        "# Schema\nSome body text.\n",
    )

    concept = parse_concept_file(path, tmp_path)

    assert concept is not None
    assert concept.concept_id == "tables/orders"
    assert concept.frontmatter["type"] == "BigQuery Table"
    assert concept.frontmatter["title"] == "Customer Orders"
    assert "Some body text." in concept.body


def test_parse_concept_file_rejects_missing_type(tmp_path):
    path = tmp_path / "bad.md"
    write(path, "---\ntitle: No type here\n---\nbody")

    assert parse_concept_file(path, tmp_path) is None


def test_parse_concept_file_rejects_no_frontmatter(tmp_path):
    path = tmp_path / "plain.md"
    write(path, "just a plain markdown file, no frontmatter")

    assert parse_concept_file(path, tmp_path) is None


def test_derive_trust_tier_unverified_by_default():
    assert derive_trust_tier({}) == "unverified"


def test_derive_trust_tier_machine_confirmed_for_process_actor():
    fm = {"verified": {"by": "process:finance-nightly", "at": "2026-06-26T02:00:00Z"}}
    assert derive_trust_tier(fm) == "machine-confirmed"


def test_derive_trust_tier_human_reviewed_when_any_human_verifier():
    fm = {
        "verified": [
            {"by": "process:finance-nightly", "at": "2026-06-26T02:00:00Z"},
            {"by": "human:ahormati", "at": "2026-06-25T09:00:00Z"},
        ]
    }
    assert derive_trust_tier(fm) == "human-reviewed"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_okf_ingest.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.okf_ingest'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/okf_ingest.py
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

RESERVED_FILENAMES = {"index.md", "log.md"}


@dataclass
class OkfConcept:
    concept_id: str
    frontmatter: dict
    body: str
    file_path: Path


def walk_bundle(bundle_path: Path) -> list[Path]:
    return sorted(
        p for p in bundle_path.rglob("*.md") if p.name not in RESERVED_FILENAMES
    )


def parse_concept_file(path: Path, bundle_root: Path) -> OkfConcept | None:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return None
    parts = text.split("---", 2)
    if len(parts) < 3:
        return None
    _, raw_frontmatter, body = parts
    frontmatter = yaml.safe_load(raw_frontmatter) or {}
    if not isinstance(frontmatter, dict) or not frontmatter.get("type"):
        return None
    concept_id = str(path.relative_to(bundle_root).with_suffix("")).replace("\\", "/")
    return OkfConcept(concept_id=concept_id, frontmatter=frontmatter, body=body.strip(), file_path=path)


def derive_trust_tier(frontmatter: dict) -> str:
    verified = frontmatter.get("verified")
    if not verified:
        return "unverified"
    entries = verified if isinstance(verified, list) else [verified]
    for entry in entries:
        by = entry.get("by", "") if isinstance(entry, dict) else ""
        if by.startswith("human:"):
            return "human-reviewed"
    return "machine-confirmed"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_okf_ingest.py -v`
Expected: PASS. Note: add `pyyaml` was already declared in `pyproject.toml` (Task 1) — run `uv sync` if the import fails locally.

- [ ] **Step 5: Commit**

```bash
git add src/okf_ingest.py tests/test_okf_ingest.py
git commit -m "feat: add OKF v0.2 frontmatter parsing and bundle traversal"
```

---

## Task 13: OKF ingestion — link extraction + Neo4j MERGE

**Files:**
- Modify: `src/okf_ingest.py`
- Test: `tests/test_okf_ingest.py`

**Interfaces:**
- Produces: `extract_links(concept: OkfConcept, bundle_root: Path) -> list[str]`, `concept_to_properties(concept: OkfConcept) -> dict`, `ingest_bundle(bundle_path: Path, driver) -> dict` (returns `{"concepts_ingested": N, "edges_created": M, "skipped": K}`).

- [ ] **Step 1: Write the failing test**

```python
# tests/test_okf_ingest.py (append)
from src.okf_ingest import concept_to_properties, extract_links, ingest_bundle


def test_extract_links_resolves_absolute_and_relative_forms(tmp_path):
    write(tmp_path / "tables" / "orders.md", "---\ntype: BigQuery Table\n---\nSee [customers](/tables/customers.md) and [x](./siblings.md).")
    concept = parse_concept_file(tmp_path / "tables" / "orders.md", tmp_path)

    links = extract_links(concept, tmp_path)

    assert links == ["tables/customers", "tables/siblings"]


def test_extract_links_ignores_external_urls(tmp_path):
    write(tmp_path / "a.md", "---\ntype: Playbook\n---\nSee [external](https://example.com/doc).")
    concept = parse_concept_file(tmp_path / "a.md", tmp_path)

    assert extract_links(concept, tmp_path) == []


def test_concept_to_properties_derives_okf_fields(tmp_path):
    write(
        tmp_path / "m.md",
        "---\n"
        "type: Metric\n"
        "title: Revenue\n"
        "description: Recognized revenue.\n"
        "status: stable\n"
        "stale_after: 2026-09-23\n"
        "generated: { by: reference_agent/gemini-2.5-pro, at: 2026-06-20T22:53:05Z }\n"
        "verified: { by: human:ahormati, at: 2026-06-25T09:00:00Z }\n"
        "---\nbody",
    )
    concept = parse_concept_file(tmp_path / "m.md", tmp_path)

    props = concept_to_properties(concept)

    assert props["id"] == "m"
    assert props["name"] == "Revenue"
    assert props["okf_type"] == "Metric"
    assert props["okf_status"] == "stable"
    assert props["generated_by"] == "reference_agent/gemini-2.5-pro"
    assert props["verified_tier"] == "human-reviewed"
    assert props["stale_after"] == "2026-09-23"
    assert props["source"] == "okf"


def test_ingest_bundle_merges_concepts_and_creates_edges_for_existing_targets(tmp_path, fake_driver):
    write(tmp_path / "a.md", "---\ntype: Metric\ntitle: A\n---\nSee [b](/b.md).")
    write(tmp_path / "b.md", "---\ntype: Metric\ntitle: B\n---\nno links")

    def side_effect(query, params):
        from unittest.mock import MagicMock

        result = MagicMock()
        if "RETURN count" in query:
            result.single.return_value = {"created": 1}
        return result

    fake_driver.session_obj._run_side_effect = side_effect

    summary = ingest_bundle(tmp_path, fake_driver)

    assert summary["concepts_ingested"] == 2
    assert summary["edges_created"] == 1
    assert summary["skipped"] == 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_okf_ingest.py -k "extract_links or concept_to_properties or ingest_bundle" -v`
Expected: FAIL with `ImportError: cannot import name 'extract_links'`

- [ ] **Step 3: Update tests/conftest.py FakeSession to support side_effect returning a MagicMock with `.single()`**

The `FakeSession.run` already supports a callable `run_side_effect` per Task 2's `conftest.py` — no change needed there. Confirm `fake_driver` fixture accepts overriding `_run_side_effect` directly on the fixture instance (it does, since `FakeSession.__init__` stores it as an instance attribute).

- [ ] **Step 4: Implement link extraction, property mapping, and ingest_bundle**

```python
# src/okf_ingest.py (add imports at top)
import re
```

```python
# src/okf_ingest.py (add module-level constant near RESERVED_FILENAMES)
LINK_PATTERN = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
```

```python
# src/okf_ingest.py (add functions)
def extract_links(concept: OkfConcept, bundle_root: Path) -> list[str]:
    targets: list[str] = []
    for match in LINK_PATTERN.finditer(concept.body):
        target = match.group(1)
        if target.startswith(("http://", "https://")):
            continue
        if target.startswith("/"):
            resolved = target.lstrip("/")
        else:
            resolved_path = (concept.file_path.parent / target).resolve()
            resolved = str(resolved_path.relative_to(bundle_root.resolve())).replace("\\", "/")
        if resolved.endswith(".md"):
            resolved = resolved[: -len(".md")]
        targets.append(resolved)
    return targets


def concept_to_properties(concept: OkfConcept) -> dict:
    fm = concept.frontmatter
    generated = fm.get("generated") or {}
    return {
        "id": concept.concept_id,
        "name": fm.get("title", concept.concept_id),
        "description": fm.get("description", ""),
        "okf_type": fm.get("type"),
        "okf_status": fm.get("status", "stable"),
        "generated_by": generated.get("by"),
        "generated_at": generated.get("at"),
        "verified_tier": derive_trust_tier(fm),
        "stale_after": fm.get("stale_after"),
        "source": "okf",
    }


def ingest_bundle(bundle_path: Path, driver) -> dict:
    bundle_root = bundle_path.resolve()
    concept_files = walk_bundle(bundle_root)
    concepts: dict[str, OkfConcept] = {}
    skipped = 0
    for file_path in concept_files:
        concept = parse_concept_file(file_path, bundle_root)
        if concept is None:
            skipped += 1
            continue
        concepts[concept.concept_id] = concept

    edges_created = 0
    with driver.session() as session:
        for concept in concepts.values():
            session.run(
                """
                MERGE (c:Concept {id: $id})
                SET c.name = $name, c.description = $description,
                    c.okf_type = $okf_type, c.okf_status = $okf_status,
                    c.generated_by = $generated_by, c.generated_at = $generated_at,
                    c.verified_tier = $verified_tier, c.stale_after = $stale_after,
                    c.source = $source
                """,
                **concept_to_properties(concept),
            )
        for concept in concepts.values():
            for target_id in extract_links(concept, bundle_root):
                result = session.run(
                    """
                    MATCH (a:Concept {id: $source_id}), (b:Concept {id: $target_id})
                    MERGE (a)-[:RELATED_TO]->(b)
                    RETURN count(*) AS created
                    """,
                    source_id=concept.concept_id,
                    target_id=target_id,
                )
                row = result.single()
                if row and row["created"] > 0:
                    edges_created += 1

    return {
        "concepts_ingested": len(concepts),
        "edges_created": edges_created,
        "skipped": skipped,
    }
```

- [ ] **Step 5: Run test to verify it passes**

Run: `uv run pytest tests/test_okf_ingest.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add src/okf_ingest.py tests/test_okf_ingest.py
git commit -m "feat: ingest OKF concepts and links into the memory graph"
```

---

## Task 14: OKF ingestion — git URL support

**Files:**
- Modify: `src/okf_ingest.py`
- Test: `tests/test_okf_ingest.py`

**Interfaces:**
- Produces: `is_git_url(source: str) -> bool`, `resolve_bundle_path(source: str, cache_dir: Path, ref: str | None = None) -> Path`. Consumed by Task 15's `ingest_okf_bundle`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_okf_ingest.py (append)
from unittest.mock import call

from src.okf_ingest import is_git_url, resolve_bundle_path


def test_is_git_url_detects_https_and_git_suffix():
    assert is_git_url("https://github.com/acme/bundle.git") is True
    assert is_git_url("git@github.com:acme/bundle.git") is True
    assert is_git_url("/local/path/to/bundle") is False


def test_resolve_bundle_path_returns_local_path_unchanged(tmp_path):
    local = tmp_path / "bundle"
    local.mkdir()

    resolved = resolve_bundle_path(str(local), tmp_path / "cache")

    assert resolved == local


def test_resolve_bundle_path_clones_git_url(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "src.okf_ingest.subprocess.run",
        lambda args, **kwargs: calls.append(args),
    )
    cache_dir = tmp_path / "cache"

    resolved = resolve_bundle_path("https://github.com/acme/bundle.git", cache_dir, ref="v1.0")

    assert resolved == cache_dir / "bundle"
    assert calls[0][:2] == ["git", "clone"]
    assert calls[-1] == ["git", "-C", str(resolved), "checkout", "v1.0"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_okf_ingest.py -k "git_url or resolve_bundle_path" -v`
Expected: FAIL with `ImportError: cannot import name 'is_git_url'`

- [ ] **Step 3: Implement git URL resolution**

```python
# src/okf_ingest.py (add imports at top)
import subprocess
from urllib.parse import urlparse
```

```python
# src/okf_ingest.py (add functions)
def is_git_url(source: str) -> bool:
    if source.endswith(".git"):
        return True
    parsed = urlparse(source)
    return parsed.scheme in ("http", "https", "git", "ssh")


def resolve_bundle_path(source: str, cache_dir: Path, ref: str | None = None) -> Path:
    if not is_git_url(source):
        return Path(source)
    repo_name = Path(urlparse(source).path).stem or "bundle"
    if not repo_name or repo_name == ".":
        repo_name = source.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")
    target = cache_dir / repo_name
    cache_dir.mkdir(parents=True, exist_ok=True)
    if target.exists():
        subprocess.run(["git", "-C", str(target), "fetch", "--all"], check=True)
    else:
        subprocess.run(["git", "clone", source, str(target)], check=True)
    if ref:
        subprocess.run(["git", "-C", str(target), "checkout", ref], check=True)
    return target
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_okf_ingest.py -v`
Expected: PASS (all tests so far)

- [ ] **Step 5: Commit**

```bash
git add src/okf_ingest.py tests/test_okf_ingest.py
git commit -m "feat: support git URLs as OKF bundle sources"
```

---

## Task 15: Wire ingest_okf_bundle into MCP tool + CLI command

**Files:**
- Modify: `src/okf_ingest.py`
- Modify: `src/mcp_server.py`
- Modify: `src/cli.py`
- Test: `tests/test_okf_ingest.py`, `tests/test_mcp_server.py`, `tests/test_cli.py`

**Interfaces:**
- Produces: `ingest_okf_bundle(source: str, settings: Settings, driver, ref: str | None = None) -> dict` in `src/okf_ingest.py`; MCP tool `ingest_okf_bundle`; CLI command `ingest-okf`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_okf_ingest.py (append)
from src.config import Settings
from src.okf_ingest import ingest_okf_bundle


def test_ingest_okf_bundle_uses_local_path_directly(tmp_path, fake_driver):
    write(tmp_path / "a.md", "---\ntype: Metric\ntitle: A\n---\nno links")
    settings = Settings(_env_file=None, okf_cache_dir=str(tmp_path / "cache"))

    summary = ingest_okf_bundle(str(tmp_path), settings, fake_driver)

    assert summary["concepts_ingested"] == 1
```

```python
# tests/test_mcp_server.py (append)
from src.okf_ingest import ingest_okf_bundle_tool


def test_ingest_okf_bundle_tool_wraps_ingest_bundle(tmp_path, fake_driver, monkeypatch):
    from src.config import Settings

    settings = Settings(_env_file=None, okf_cache_dir=str(tmp_path / "cache"))
    monkeypatch.setattr(
        "src.okf_ingest.ingest_bundle",
        lambda bundle_path, driver: {"concepts_ingested": 1, "edges_created": 0, "skipped": 0},
    )

    result = ingest_okf_bundle_tool(settings, fake_driver, str(tmp_path))

    assert result["status"] == "ok"
    assert result["summary"]["concepts_ingested"] == 1
```

```python
# tests/test_cli.py (append)
def test_ingest_okf_command_prints_summary(tmp_path, fake_driver, monkeypatch):
    agent, worker = build_context(fake_driver)
    monkeypatch.setattr(cli_module, "get_agent_and_worker", lambda: (agent, worker))
    monkeypatch.setattr(
        "src.cli.ingest_okf_bundle",
        lambda source, settings, driver, ref=None: {"concepts_ingested": 3, "edges_created": 1, "skipped": 0},
    )

    result = runner.invoke(cli_module.app, ["ingest-okf", str(tmp_path)])

    assert result.exit_code == 0
    assert "concepts_ingested" in result.stdout


def test_ingest_okf_command_reports_failure_without_raising(tmp_path, fake_driver, monkeypatch):
    agent, worker = build_context(fake_driver)
    monkeypatch.setattr(cli_module, "get_agent_and_worker", lambda: (agent, worker))

    def boom(source, settings, driver, ref=None):
        raise RuntimeError("bundle not found")

    monkeypatch.setattr("src.cli.ingest_okf_bundle", boom)

    result = runner.invoke(cli_module.app, ["ingest-okf", str(tmp_path)])

    assert result.exit_code == 1
    # See Task 11's identical note: click's CliRunner always sets
    # result.exception to the SystemExit for any non-zero exit code, even
    # a deliberate typer.Exit(1) -- assert it's that controlled SystemExit,
    # not an unhandled exception leaking past the try/except.
    assert isinstance(result.exception, SystemExit)
    assert "ingest-okf failed" in result.stdout
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_okf_ingest.py tests/test_mcp_server.py tests/test_cli.py -k "ingest_okf" -v`
Expected: FAIL — `ingest_okf_bundle`, `ingest_okf_bundle_tool`, and the CLI `ingest-okf` command don't exist yet.

- [ ] **Step 3: Implement ingest_okf_bundle in src/okf_ingest.py**

```python
# src/okf_ingest.py (add at bottom, after ingest_bundle)
def ingest_okf_bundle(source: str, settings, driver, ref: str | None = None) -> dict:
    cache_dir = Path(settings.okf_cache_dir).expanduser()
    bundle_path = resolve_bundle_path(source, cache_dir, ref)
    return ingest_bundle(bundle_path, driver)


def ingest_okf_bundle_tool(settings, driver, source: str, ref: str | None = None) -> dict:
    try:
        summary = ingest_okf_bundle(source, settings, driver, ref)
        return {"status": "ok", "summary": summary}
    except Exception as exc:
        return {"status": "error", "message": str(exc)}
```

- [ ] **Step 4: Wire the MCP tool in src/mcp_server.py**

```python
# src/mcp_server.py (add import at top)
from src.okf_ingest import ingest_okf_bundle_tool
```

```python
# src/mcp_server.py (add inside build_server, alongside the other @mcp.tool() functions)
    @mcp.tool()
    def ingest_okf_bundle(source: str, ref: str | None = None) -> dict[str, Any]:
        return ingest_okf_bundle_tool(agent.settings, agent._driver, source, ref)
```

- [ ] **Step 5: Wire the CLI command in src/cli.py**

```python
# src/cli.py (add import at top)
from src.okf_ingest import ingest_okf_bundle
```

```python
# src/cli.py (add command)
@app.command(name="ingest-okf")
def ingest_okf(source: str, ref: str = typer.Option(None, "--ref")) -> None:
    agent, _ = get_agent_and_worker()
    try:
        summary = ingest_okf_bundle(source, agent.settings, agent._driver, ref)
    except Exception as exc:
        console.print(f"[bold red]ingest-okf failed:[/bold red] {exc}")
        raise typer.Exit(code=1)
    table = Table(title="OKF ingestion summary")
    table.add_column("field")
    table.add_column("value")
    for key, value in summary.items():
        table.add_row(key, str(value))
    console.print(table)
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `uv run pytest tests/ -v`
Expected: PASS (full suite so far)

- [ ] **Step 7: Commit**

```bash
git add src/okf_ingest.py src/mcp_server.py src/cli.py tests/test_okf_ingest.py tests/test_mcp_server.py tests/test_cli.py
git commit -m "feat: expose OKF ingestion via MCP tool and ingest-okf CLI command"
```

---

## Task 16: Integration tests behind docker-compose (CR-01/02/03 + OKF end-to-end)

**Files:**
- Create: `tests/test_integration.py`

**Interfaces:**
- Consumes: everything from Tasks 1-15, run against a real `docker-compose` Neo4j instance (no mocked driver).

- [ ] **Step 1: Write the integration test file**

```python
# tests/test_integration.py
import queue
import time
from pathlib import Path

import pytest
from neo4j import GraphDatabase

from src.async_worker import AsyncMemoryWorker
from src.config import Settings
from src.memory_agent import Episode, Neo4jMemoryAgent
from src.okf_ingest import ingest_okf_bundle

pytestmark = pytest.mark.integration


@pytest.fixture
def live_settings(tmp_path):
    return Settings(
        _env_file=None,
        dlq_path=str(tmp_path / "dlq.jsonl"),
        okf_cache_dir=str(tmp_path / "okf-cache"),
        retry_base_delay=0.1,
    )


@pytest.fixture
def live_driver(live_settings):
    driver = GraphDatabase.driver(
        live_settings.neo4j_uri, auth=(live_settings.neo4j_user, live_settings.neo4j_password)
    )
    with driver.session() as session:
        session.run("MATCH (n) DETACH DELETE n")
    yield driver
    with driver.session() as session:
        session.run("MATCH (n) DETACH DELETE n")
    driver.close()


def test_cr01_add_episode_async_under_1ms(live_settings, live_driver):
    agent = Neo4jMemoryAgent(live_settings, queue.Queue(), driver=live_driver)
    agent.ensure_schema()

    start = time.perf_counter()
    agent.add_episode_async("integration latency check")
    elapsed_ms = (time.perf_counter() - start) * 1000

    assert elapsed_ms < 1.0


def test_cr02_neo4j_outage_writes_go_to_dlq_without_raising(live_settings, tmp_path):
    bad_settings = Settings(
        _env_file=None,
        neo4j_uri="bolt://localhost:1",
        dlq_path=str(tmp_path / "dlq.jsonl"),
        retry_base_delay=0.05,
    )
    q = queue.Queue()
    worker = AsyncMemoryWorker(bad_settings, q, batch_timeout=0.1)
    agent = Neo4jMemoryAgent(bad_settings, q, driver=worker._driver)

    agent.add_episode_async("should end up in the DLQ")
    batch = worker._drain_batch()
    result = worker.execute_batch_with_backoff(batch)

    assert result is False
    dlq_path = Path(bad_settings.dlq_path)
    assert dlq_path.exists()
    assert "should end up in the DLQ" in dlq_path.read_text(encoding="utf-8")


def test_cr03_replay_dlq_inserts_and_cleans_file(live_settings, live_driver, tmp_path):
    dlq_path = tmp_path / "dlq.jsonl"
    live_settings = live_settings.model_copy(update={"dlq_path": str(dlq_path)})
    worker = AsyncMemoryWorker(live_settings, queue.Queue(), driver=live_driver)
    worker._write_to_dlq(
        [
            Episode(
                id="ep-replay-1", content="replay me", timestamp="2026-08-16T00:00:00+00:00", s0=1.0, concepts=[]
            )
        ]
    )

    summary = worker.replay_dlq()

    assert summary == {"replayed": 1, "remaining": 0}
    assert not dlq_path.exists()
    with live_driver.session() as session:
        record = session.run("MATCH (e:Episode {id: 'ep-replay-1'}) RETURN e.content AS content").single()
    assert record["content"] == "replay me"


def test_okf_ingestion_end_to_end(live_settings, live_driver, tmp_path):
    bundle = tmp_path / "fixture-bundle"
    (bundle / "a.md").parent.mkdir(parents=True, exist_ok=True)
    (bundle / "a.md").write_text("---\ntype: Metric\ntitle: A\n---\nSee [b](/b.md).", encoding="utf-8")
    (bundle / "b.md").write_text("---\ntype: Metric\ntitle: B\n---\nno links", encoding="utf-8")

    summary = ingest_okf_bundle(str(bundle), live_settings, live_driver)

    assert summary["concepts_ingested"] == 2
    assert summary["edges_created"] == 1
    with live_driver.session() as session:
        record = session.run("MATCH (c:Concept {id: 'a'}) RETURN c.okf_type AS okf_type").single()
    assert record["okf_type"] == "Metric"
```

- [ ] **Step 2: Run the integration suite against docker-compose**

Run:
```bash
docker compose up -d
# wait for Neo4j to report healthy, then:
uv run pytest tests/test_integration.py -v -m integration
docker compose down
```
Expected: PASS (4 tests). These are excluded from the default `pytest` run (Task 1's `pythonpath`/`markers` config registers `integration` as a marker but does not auto-select it) — run `pytest tests/ -v --cov=src` for the fast default suite, and this command for the full CR-01/02/03 + OKF verification.

- [ ] **Step 3: Commit**

```bash
git add tests/test_integration.py
git commit -m "test: add docker-compose-backed integration tests for CR-01/02/03 and OKF ingestion"
```

---

## Task 17: README / onboarding docs

**Files:**
- Create: `README.md`

**Interfaces:** None — documentation only.

- [ ] **Step 1: Write README.md**

```markdown
# memory-engine

Decoupled, asynchronous, Neo4j-backed episodic-semantic memory engine, exposed
via an MCP (stdio) server and an administrative CLI. See
`requirements/PRD.md` and `docs/superpowers/specs/2026-08-16-memory-engine-design.md`
for the full design.

## Setup

1. Install dependencies: `uv sync`
2. Copy `.env.example` to `.env` and adjust if needed.
3. Start Neo4j (with the GDS plugin): `docker compose up -d`
4. Ensure Ollama is running locally with the default model pulled:
   `ollama pull llama3.1`

## CLI usage

```bash
python src/cli.py add "remember this fact" --concept fact
python src/cli.py search "remembered fact" --top-k 5
python src/cli.py health
python src/cli.py replay-dlq
python src/cli.py ingest-okf ./path/to/okf-bundle
python src/cli.py ingest-okf https://github.com/some-org/okf-bundle.git --ref main
```

## MCP server

```bash
python src/mcp_server.py
```

Validate the MCP protocol surface manually with the inspector (requires Node.js):

```bash
npx @modelcontextprotocol/inspector python src/mcp_server.py
```

## Testing

```bash
pytest tests/ -v --cov=src              # fast unit tests, no Docker required
docker compose up -d
pytest tests/test_integration.py -v -m integration   # CR-01/02/03 + OKF end-to-end
docker compose down
```
```

- [ ] **Step 2: Commit**

```bash
git add README.md
git commit -m "docs: add README with setup, CLI usage, and testing instructions"
```
