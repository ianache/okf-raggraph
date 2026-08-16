from __future__ import annotations

import time
import queue
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from neo4j import GraphDatabase

from src.config import Settings


@dataclass
class Episode:
    id: str
    content: str
    timestamp: str
    s0: float
    concepts: list[str] = field(default_factory=list)


class Neo4jMemoryAgent:
    def __init__(
        self,
        settings: Settings,
        write_queue: "queue.Queue[Episode]",
        driver: Any = None,
    ) -> None:
        self.settings = settings
        self.write_queue = write_queue
        self._driver = driver or GraphDatabase.driver(
            settings.neo4j_uri, auth=(settings.neo4j_user, settings.neo4j_password)
        )

    def close(self) -> None:
        self._driver.close()

    def ensure_schema(self) -> None:
        with self._driver.session() as session:
            session.run(
                "CREATE CONSTRAINT episode_id IF NOT EXISTS "
                "FOR (e:Episode) REQUIRE e.id IS UNIQUE"
            )
            session.run(
                "CREATE CONSTRAINT concept_id IF NOT EXISTS "
                "FOR (c:Concept) REQUIRE c.id IS UNIQUE"
            )
            session.run(
                "CREATE FULLTEXT INDEX episode_content IF NOT EXISTS "
                "FOR (e:Episode) ON EACH [e.content]"
            )

    def add_episode_async(self, content: str, concepts: list[str] | None = None) -> str:
        if not content or not content.strip():
            raise ValueError("content must be a non-empty string")
        episode_id = f"ep-{time.time_ns()}"
        episode = Episode(
            id=episode_id,
            content=content,
            timestamp=datetime.now(timezone.utc).isoformat(),
            s0=self.settings.salience_s0,
            concepts=concepts or [],
        )
        self.write_queue.put_nowait(episode)
        return episode_id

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
                cypher, parameters={"query": query, "decay_lambda": self.settings.salience_lambda, "top_k": top_k}
            )
            return [dict(record) for record in result]
