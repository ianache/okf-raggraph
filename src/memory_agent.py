from __future__ import annotations

import json
import time
import queue
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from neo4j import GraphDatabase

from src.config import Settings

# Client will be imported lazily or replaced by monkeypatch in tests
Client = None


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
        CALL db.index.fulltext.queryNodes('episode_content', $search_query) YIELD node AS e
        OPTIONAL MATCH (e)-[:RELATES_TO]->(c:Concept)
        WITH e, coalesce(max(coalesce(c['globalRelevance'], 0.0)), 0.0) AS relevance
        WITH e, relevance,
             e.s0 * exp(-$decay_lambda * ((datetime().epochSeconds - datetime(e.timestamp).epochSeconds) / 3600.0)) AS salience
        RETURN e.id AS id, e.content AS content, e.timestamp AS timestamp,
               salience + relevance AS score
        ORDER BY score DESC
        LIMIT $top_k
        """
        with self._driver.session() as session:
            result = session.run(
                cypher, search_query=query, decay_lambda=self.settings.salience_lambda, top_k=top_k
            )
            return [dict(record) for record in result]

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
        # Get Client from module globals (allows monkeypatch to work)
        client_class = globals().get("Client")
        if client_class is None:
            from ollama import Client as OllamaClient
            client_class = OllamaClient

        client = client_class(host=self.settings.ollama_host)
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
