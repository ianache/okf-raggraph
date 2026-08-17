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
from src.okf_ingest import ingest_okf_bundle_tool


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
    episode_count = 0
    try:
        with agent._driver.session() as session:
            res = session.run("OPTIONAL MATCH (e:Episode) RETURN count(e) AS cnt")
            record = res.single()
            if record is not None:
                episode_count = record["cnt"]
        neo4j_connected = True
    except Exception:
        neo4j_connected = False

    ollama_available = False
    try:
        import urllib.request
        url = f"{agent.settings.ollama_host.rstrip('/')}/api/tags"
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=2) as resp:
            if resp.status == 200:
                ollama_available = True
    except Exception:
        ollama_available = False

    try:
        dlq_count = 0
        if worker.dlq_path.exists():
            dlq_count = sum(1 for line in worker.dlq_path.read_text(encoding="utf-8").splitlines() if line.strip())
    except Exception:
        # DLQ file is actively written/rewritten by the background worker
        # (including mid-rewrite during replay_dlq()), so a read here can
        # race with that thread or hit a transient permissions error.
        # Degrade gracefully rather than let this take down the health check.
        dlq_count = None

    return {
        "neo4j_connected": neo4j_connected,
        "episode_count": episode_count,
        "ollama_available": ollama_available,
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

    @mcp.tool()
    def ingest_okf_bundle(source: str, ref: str | None = None) -> dict[str, Any]:
        return ingest_okf_bundle_tool(agent.settings, agent._driver, source, ref)

    @mcp.resource("memory://health")
    def health() -> dict[str, Any]:
        try:
            return build_health_report(agent, worker)
        except Exception as exc:
            return {"status": "error", "message": str(exc)}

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
