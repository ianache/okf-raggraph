## Task 7: GDS PageRank refresh after successful batch

**Files:**
- Modify: `src/async_worker.py`
- Test: `tests/test_async_worker.py`

**Interfaces:**
- Produces: `AsyncMemoryWorker.refresh_pagerank() -> None`. `_process_batch` calls it only after a successful `execute_batch_with_backoff`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_async_worker.py (append)
def test_refresh_pagerank_projects_writes_and_drops_graph(fake_driver):
    settings = Settings(_env_file=None)
    worker = AsyncMemoryWorker(settings, queue.Queue(), driver=fake_driver)

    worker.refresh_pagerank()

    queries = [q for q, _ in fake_driver.session_obj.queries]
    assert any("gds.graph.drop" in q for q in queries)
    assert any("gds.graph.project" in q for q in queries)
    assert any("gds.pageRank.write" in q for q in queries)


def test_process_batch_refreshes_pagerank_only_on_success(fake_driver, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)
    settings = Settings(_env_file=None)
    worker = AsyncMemoryWorker(settings, queue.Queue(), driver=fake_driver)
    calls = []
    worker.refresh_pagerank = lambda: calls.append("refreshed")

    worker._process_batch([make_episode(1)])

    assert calls == ["refreshed"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_async_worker.py -k pagerank -v`
Expected: FAIL with `AttributeError: 'AsyncMemoryWorker' object has no attribute 'refresh_pagerank'`

- [ ] **Step 3: Implement refresh_pagerank**

```python
# src/async_worker.py (add method to AsyncMemoryWorker)
    def refresh_pagerank(self) -> None:
        rel_type = self.settings.pagerank_relationship_type
        with self._driver.session() as session:
            session.run("CALL gds.graph.drop('concept-graph', false)")
            session.run(
                "CALL gds.graph.project('concept-graph', 'Concept', $rel_type)",
                rel_type=rel_type,
            )
            session.run(
                "CALL gds.pageRank.write('concept-graph', {writeProperty: 'globalRelevance'})"
            )
            session.run("CALL gds.graph.drop('concept-graph')")
```

```python
# src/async_worker.py (replace _process_batch body)
    def _process_batch(self, batch: list[Episode]) -> None:
        if self.execute_batch_with_backoff(batch):
            self.refresh_pagerank()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_async_worker.py -v`
Expected: PASS (all tests so far)

- [ ] **Step 5: Commit**

```bash
git add src/async_worker.py tests/test_async_worker.py
git commit -m "feat: refresh GDS PageRank after each successful batch commit"
```

---

