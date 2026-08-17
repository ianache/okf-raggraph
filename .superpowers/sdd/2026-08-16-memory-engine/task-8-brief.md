## Task 8: consolidate() via Ollama (force_consolidation)

**Files:**
- Modify: `src/memory_agent.py`
- Test: `tests/test_memory_agent.py`

**Interfaces:**
- Produces: `Neo4jMemoryAgent.consolidate(episode_ids: list[str] | None = None) -> dict[str, int]` (returns `{"concepts_created": N}`). Consumed by Task 10's `force_consolidation` MCP tool.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_memory_agent.py (append)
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
    merge_queries = [q for q, p in fake_driver.session_obj.queries if "MERGE (c:Concept" in q]
    assert merge_queries


def test_consolidate_returns_zero_when_no_episodes(fake_driver):
    settings = Settings(_env_file=None)
    fake_driver.session_obj._run_results = []
    agent = Neo4jMemoryAgent(settings, queue.Queue(), driver=fake_driver)

    summary = agent.consolidate()

    assert summary == {"concepts_created": 0}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_memory_agent.py -k consolidate -v`
Expected: FAIL with `AttributeError: 'Neo4jMemoryAgent' object has no attribute 'consolidate'`

- [ ] **Step 3: Implement consolidate**

```python
# src/memory_agent.py (add import at top)
import json

from ollama import Client
```

```python
# src/memory_agent.py (add methods to Neo4jMemoryAgent)
    def consolidate(self, episode_ids: list[str] | None = None) -> dict[str, int]:
        episodes = self._fetch_episodes(episode_ids)
        if not episodes:
            return {"concepts_created": 0}
        concepts = self._ollama_abstract(episodes)
        self._write_concepts(concepts)
        return {"concepts_created": len(concepts)}

    def _fetch_episodes(self, episode_ids: list[str] | None) -> list[dict[str, Any]]:
        if episode_ids:
            cypher = "MATCH (e:Episode) WHERE e.id IN $ids RETURN e.id AS id, e.content AS content, e.timestamp AS timestamp"
            params = {"ids": episode_ids}
        else:
            cypher = "MATCH (e:Episode) RETURN e.id AS id, e.content AS content, e.timestamp AS timestamp ORDER BY e.timestamp DESC LIMIT 50"
            params = {}
        with self._driver.session() as session:
            result = session.run(cypher, **params)
            return [dict(record) for record in result]

    def _ollama_abstract(self, episodes: list[dict[str, Any]]) -> list[dict[str, str]]:
        client = Client(host=self.settings.ollama_host)
        episode_lines = "\n".join(f"- {ep['content']}" for ep in episodes)
        prompt = (
            "Abstract the following episodic events into a JSON array of semantic "
            "concepts. Each item must be an object with exactly the keys "
            '"name" and "description". Respond with ONLY the JSON array, no prose.\n\n'
            f"Events:\n{episode_lines}"
        )
        response = client.chat(
            model=self.settings.ollama_model,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = response["message"]["content"]
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return []
        if not isinstance(parsed, list):
            return []
        return [item for item in parsed if isinstance(item, dict) and item.get("name")]

    def _write_concepts(self, concepts: list[dict[str, str]]) -> None:
        with self._driver.session() as session:
            for concept in concepts:
                session.run(
                    """
                    MERGE (c:Concept {id: $id})
                    SET c.name = $name, c.description = $description
                    """,
                    id=concept["name"],
                    name=concept["name"],
                    description=concept.get("description", ""),
                )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_memory_agent.py -v`
Expected: PASS (all tests so far)

- [ ] **Step 5: Commit**

```bash
git add src/memory_agent.py tests/test_memory_agent.py
git commit -m "feat: add consolidate() episodic-to-semantic abstraction via Ollama"
```

---

