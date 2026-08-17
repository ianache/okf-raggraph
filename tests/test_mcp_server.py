import asyncio
import queue

from src.async_worker import AsyncMemoryWorker
from src.config import Settings
from src.mcp_server import (
    add_memory,
    build_health_report,
    build_server,
    force_consolidation_tool,
    retrieve_context_tool,
)
from src.memory_agent import Neo4jMemoryAgent
from src.okf_ingest import ingest_okf_bundle_tool
from tests.conftest import FakeDriver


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
    assert "episode_count" in report
    assert "ollama_available" in report
    assert report["queue_depth"] == 1
    assert report["dlq_count"] == 0


def test_retrieve_context_tool_returns_error_status_on_backend_failure():
    failing_driver = FakeDriver(run_side_effect=RuntimeError("neo4j down"))
    agent, _ = make_agent_and_worker(failing_driver)

    result = retrieve_context_tool(agent, "hi", top_k=3)

    assert result["status"] == "error"
    assert "message" in result


def test_force_consolidation_tool_returns_error_status_on_backend_failure():
    failing_driver = FakeDriver(run_side_effect=RuntimeError("neo4j down"))
    agent, _ = make_agent_and_worker(failing_driver)

    result = force_consolidation_tool(agent)

    assert result["status"] == "error"
    assert "message" in result


def test_build_health_report_reports_neo4j_disconnected_on_backend_failure():
    failing_driver = FakeDriver(run_side_effect=RuntimeError("neo4j down"))
    agent, worker = make_agent_and_worker(failing_driver)

    report = build_health_report(agent, worker)

    assert report["neo4j_connected"] is False


def test_build_server_registers_all_tools_and_health_resource(fake_driver):
    agent, worker = make_agent_and_worker(fake_driver)

    server = build_server(agent, worker)

    tool_names = {t.name for t in asyncio.run(server.list_tools())}
    resource_uris = {str(r.uri) for r in asyncio.run(server.list_resources())}

    assert {"add_memory_tool", "retrieve_context", "force_consolidation"} <= tool_names
    assert "memory://health" in resource_uris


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
