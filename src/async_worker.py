from __future__ import annotations

import json
import queue
import random
import threading
import time
from pathlib import Path
from typing import Any

from neo4j import GraphDatabase

from src.config import Settings
from src.memory_agent import Episode


class AsyncMemoryWorker:
    def __init__(
        self,
        settings: Settings,
        read_queue: "queue.Queue[Episode]",
        driver: Any = None,
        batch_size: int = 50,
        batch_timeout: float = 0.5,
    ) -> None:
        self.settings = settings
        self.read_queue = read_queue
        self._driver = driver or GraphDatabase.driver(
            settings.neo4j_uri, auth=(settings.neo4j_user, settings.neo4j_password)
        )
        self.batch_size = batch_size
        self.batch_timeout = batch_timeout
        self.dlq_path = Path(settings.dlq_path)
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _run(self) -> None:
        while not self._stop_event.is_set():
            batch = self._drain_batch()
            if batch:
                self._process_batch(batch)

    def _drain_batch(self) -> list[Episode]:
        batch: list[Episode] = []
        deadline = time.monotonic() + self.batch_timeout
        while len(batch) < self.batch_size:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                batch.append(self.read_queue.get(timeout=remaining))
            except queue.Empty:
                break
        return batch

    def _process_batch(self, batch: list[Episode]) -> None:
        if self.execute_batch_with_backoff(batch):
            self.refresh_pagerank()

    def _write_batch(self, batch: list[Episode]) -> None:
        records = [
            {
                "id": ep.id,
                "content": ep.content,
                "timestamp": ep.timestamp,
                "s0": ep.s0,
                "concepts": ep.concepts,
            }
            for ep in batch
        ]
        cypher = """
        UNWIND $records AS rec
        MERGE (e:Episode {id: rec.id})
        SET e.content = rec.content, e.timestamp = rec.timestamp, e.s0 = rec.s0
        WITH e, rec
        UNWIND rec.concepts AS concept_name
        MERGE (c:Concept {id: concept_name})
        MERGE (e)-[:RELATES_TO]->(c)
        """
        with self._driver.session() as session:
            session.run(cypher, records=records)

    def execute_batch_with_backoff(self, batch: list[Episode]) -> bool:
        if self._retry_write(batch):
            return True
        self._write_to_dlq(batch)
        return False

    def _retry_write(self, batch: list[Episode]) -> bool:
        max_attempts = self.settings.retry_max_attempts
        base_delay = self.settings.retry_base_delay
        for attempt in range(1, max_attempts + 1):
            try:
                self._write_batch(batch)
                return True
            except Exception:
                if attempt == max_attempts:
                    return False
                delay = base_delay * (2 ** (attempt - 1)) + random.uniform(0, base_delay)
                time.sleep(delay)
        return False

    def _write_to_dlq(self, batch: list[Episode]) -> None:
        with self.dlq_path.open("a", encoding="utf-8") as f:
            for ep in batch:
                f.write(
                    json.dumps(
                        {
                            "id": ep.id,
                            "content": ep.content,
                            "timestamp": ep.timestamp,
                            "s0": ep.s0,
                            "concepts": ep.concepts,
                        }
                    )
                    + "\n"
                )

    def refresh_pagerank(self) -> None:
        rel_type = self.settings.pagerank_relationship_type
        try:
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
        except Exception:
            pass

    def replay_dlq(self) -> dict[str, int]:
        if not self.dlq_path.exists():
            return {"replayed": 0, "remaining": 0}
        lines = self.dlq_path.read_text(encoding="utf-8").splitlines()
        remaining_lines: list[str] = []
        replayed = 0
        for line in lines:
            if not line.strip():
                continue
            record = json.loads(line)
            episode = Episode(**record)
            if self._retry_write([episode]):
                replayed += 1
            else:
                remaining_lines.append(line)
        if remaining_lines:
            self.dlq_path.write_text("\n".join(remaining_lines) + "\n", encoding="utf-8")
        else:
            self.dlq_path.unlink(missing_ok=True)
        return {"replayed": replayed, "remaining": len(remaining_lines)}
