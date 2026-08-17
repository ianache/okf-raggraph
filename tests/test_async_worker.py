import json
import queue

import pytest
from pathlib import Path

from src.async_worker import AsyncMemoryWorker
from src.config import Settings
from src.memory_agent import Episode


def make_episode(i: int) -> Episode:
    return Episode(id=f"ep-{i}", content=f"content {i}", timestamp="2026-08-16T00:00:00+00:00", s0=1.0, concepts=["c1"])


def test_drain_batch_respects_batch_size(fake_driver):
    settings = Settings(_env_file=None)
    q: "queue.Queue[Episode]" = queue.Queue()
    for i in range(5):
        q.put(make_episode(i))
    worker = AsyncMemoryWorker(settings, q, driver=fake_driver, batch_size=3, batch_timeout=0.2)

    batch = worker._drain_batch()

    assert len(batch) == 3
    assert q.qsize() == 2


def test_write_batch_sends_unwind_merge_query(fake_driver):
    settings = Settings(_env_file=None)
    worker = AsyncMemoryWorker(settings, queue.Queue(), driver=fake_driver)
    batch = [make_episode(1), make_episode(2)]

    worker._write_batch(batch)

    query_text, params = fake_driver.session_obj.queries[-1]
    assert "UNWIND $records AS rec" in query_text
    assert "MERGE (e:Episode {id: rec.id})" in query_text
    assert len(params["records"]) == 2
    assert params["records"][0]["id"] == "ep-1"


def test_execute_batch_with_backoff_succeeds_first_try(fake_driver, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)
    settings = Settings(_env_file=None)
    worker = AsyncMemoryWorker(settings, queue.Queue(), driver=fake_driver)

    result = worker.execute_batch_with_backoff([make_episode(1)])

    assert result is True
    assert len(fake_driver.session_obj.queries) == 1


def test_execute_batch_with_backoff_exhausts_retries_and_writes_dlq(tmp_path, monkeypatch):
    sleeps = []
    monkeypatch.setattr("time.sleep", lambda s: sleeps.append(s))
    settings = Settings(_env_file=None, dlq_path=str(tmp_path / "dlq.jsonl"), retry_base_delay=0.01)

    class AlwaysFailDriver:
        class _Session:
            def run(self, *a, **k):
                raise RuntimeError("neo4j down")

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def session(self):
            return self._Session()

    worker = AsyncMemoryWorker(settings, queue.Queue(), driver=AlwaysFailDriver())

    result = worker.execute_batch_with_backoff([make_episode(1)])

    assert result is False
    assert len(sleeps) == settings.retry_max_attempts - 1
    dlq_lines = Path(settings.dlq_path).read_text(encoding="utf-8").splitlines()
    assert len(dlq_lines) == 1
    assert json.loads(dlq_lines[0])["id"] == "ep-1"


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


def test_process_batch_does_not_refresh_pagerank_on_dlq_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)
    settings = Settings(_env_file=None, dlq_path=str(tmp_path / "dlq.jsonl"), retry_base_delay=0.01)

    class AlwaysFailDriver:
        class _Session:
            def run(self, *a, **k):
                raise RuntimeError("neo4j down")

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def session(self):
            return self._Session()

    worker = AsyncMemoryWorker(settings, queue.Queue(), driver=AlwaysFailDriver())
    calls = []
    worker.refresh_pagerank = lambda: calls.append("refreshed")

    worker._process_batch([make_episode(1)])

    assert calls == []


def test_replay_dlq_removes_only_succeeded_lines(tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)
    dlq_path = tmp_path / "dlq.jsonl"
    dlq_path.write_text(
        json.dumps({"id": "ep-ok", "content": "fine", "timestamp": "2026-08-16T00:00:00+00:00", "s0": 1.0, "concepts": []})
        + "\n"
        + json.dumps({"id": "ep-bad", "content": "bad", "timestamp": "2026-08-16T00:00:00+00:00", "s0": 1.0, "concepts": []})
        + "\n",
        encoding="utf-8",
    )
    settings = Settings(_env_file=None, dlq_path=str(dlq_path), retry_base_delay=0.01)

    class SelectiveFailDriver:
        class _Session:
            def __init__(self, outer):
                self.outer = outer

            def run(self, query, **params):
                rec_id = params["records"][0]["id"]
                if rec_id == "ep-bad":
                    raise RuntimeError("still down")

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def session(self):
            return self._Session(self)

    worker = AsyncMemoryWorker(settings, queue.Queue(), driver=SelectiveFailDriver())

    summary = worker.replay_dlq()

    assert summary == {"replayed": 1, "remaining": 1}
    remaining_lines = dlq_path.read_text(encoding="utf-8").splitlines()
    assert len(remaining_lines) == 1
    assert json.loads(remaining_lines[0])["id"] == "ep-bad"


def test_replay_dlq_deletes_file_on_full_success(tmp_path, fake_driver):
    dlq_path = tmp_path / "dlq.jsonl"
    dlq_path.write_text(
        json.dumps({"id": "ep-ok", "content": "fine", "timestamp": "2026-08-16T00:00:00+00:00", "s0": 1.0, "concepts": []})
        + "\n",
        encoding="utf-8",
    )
    settings = Settings(_env_file=None, dlq_path=str(dlq_path))
    worker = AsyncMemoryWorker(settings, queue.Queue(), driver=fake_driver)

    summary = worker.replay_dlq()

    assert summary == {"replayed": 1, "remaining": 0}
    assert not dlq_path.exists()


def test_replay_dlq_no_file_returns_zeroes(tmp_path, fake_driver):
    settings = Settings(_env_file=None, dlq_path=str(tmp_path / "missing.jsonl"))
    worker = AsyncMemoryWorker(settings, queue.Queue(), driver=fake_driver)

    assert worker.replay_dlq() == {"replayed": 0, "remaining": 0}
