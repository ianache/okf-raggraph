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

