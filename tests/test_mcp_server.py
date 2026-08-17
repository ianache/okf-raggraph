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
