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
    assert isinstance(result.exception, SystemExit)
    assert "search unavailable" in result.stdout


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
