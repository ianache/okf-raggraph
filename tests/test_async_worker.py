import queue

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
