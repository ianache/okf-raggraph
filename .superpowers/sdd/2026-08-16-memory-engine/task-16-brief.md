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

