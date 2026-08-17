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
    merge_queries = [(q, p) for q, p in fake_driver.session_obj.queries if "MERGE (c:Concept" in q]
    assert merge_queries
    _, params = merge_queries[0]
    assert params["name"] == "sky-color"
    assert params["description"] == "The sky appears blue."
    assert params["id"] == "sky-color"


def test_consolidate_returns_zero_when_no_episodes(fake_driver):
    settings = Settings(_env_file=None)
    fake_driver.session_obj._run_results = []
    agent = Neo4jMemoryAgent(settings, queue.Queue(), driver=fake_driver)

    summary = agent.consolidate()

    assert summary == {"concepts_created": 0}


def test_consolidate_with_specific_episode_ids_uses_targeted_query(fake_driver, monkeypatch):
    settings = Settings(_env_file=None)
    fake_driver.session_obj._run_results = [
        {"id": "ep-1", "content": "specific episode content", "timestamp": "2026-08-16T00:00:00+00:00"}
    ]
    agent = Neo4jMemoryAgent(settings, queue.Queue(), driver=fake_driver)

    class FakeOllamaClient:
        def __init__(self, host):
            self.host = host

        def chat(self, model, messages):
            return {
                "message": {
                    "content": '[{"name": "specific-concept", "description": "A targeted concept."}]'
                }
            }

    monkeypatch.setattr("src.memory_agent.Client", FakeOllamaClient)

    summary = agent.consolidate(episode_ids=["ep-1", "ep-2"])

    assert summary == {"concepts_created": 1}
    # Verify the fetch query used the WHERE clause with the provided IDs
    fetch_queries = [(q, p) for q, p in fake_driver.session_obj.queries if "WHERE e.id IN $ids" in q]
    assert fetch_queries
    _, params = fetch_queries[0]
    assert params["ids"] == ["ep-1", "ep-2"]
