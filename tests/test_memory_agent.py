import queue
import time

import pytest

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
