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
    assert params["query"] == "matched"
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
        CALL db.index.fulltext.queryNodes('episode_content', $query) YIELD node AS e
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
                cypher, query=query, decay_lambda=self.settings.salience_lambda, top_k=top_k
            )
            return [dict(record) for record in result]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_memory_agent.py -k retrieve_context -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/memory_agent.py tests/test_memory_agent.py
git commit -m "feat: add hybrid retrieve_context (salience + PageRank)"
```

---

