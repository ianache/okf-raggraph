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
