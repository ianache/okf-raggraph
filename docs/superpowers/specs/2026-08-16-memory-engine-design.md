# Design: Motor de Memoria Dinámica y Razonamiento Continuo (Memory Engine)

**Date:** 2026-08-16
**Status:** Approved for planning
**Source requirements:** `requirements/PRD.md`

## 1. Overview

A decoupled, asynchronous, Neo4j-backed episodic-semantic memory engine,
exposed to AI agents via an MCP (stdio) server and to operators via a CLI.
Local inference runs through Ollama. A second capability — ingesting
[OKF v0.2](https://github.com/GoogleCloudPlatform/knowledge-catalog/blob/main/okf/SPEC.md)
knowledge bundles — feeds pre-existing, provenance-tagged knowledge into the
same graph so it's retrievable through the same hybrid search used for
agent-generated memories.

Performance targets (from PRD): `add_episode_async()` returns in <1ms
(non-blocking); hybrid retrieval <50ms.

## 2. Project layout & tooling

```
.
├── pyproject.toml            # uv-managed deps
├── uv.lock
├── docker-compose.yml        # neo4j:5-community + GDS plugin
├── .env.example
├── src/
│   ├── memory_agent.py       # Neo4jMemoryAgent (EP-01)
│   ├── async_worker.py       # AsyncMemoryWorker (EP-02)
│   ├── mcp_server.py         # FastMCP server (EP-03)
│   ├── cli.py                # Typer/Rich CLI (EP-03)
│   ├── okf_ingest.py         # OKF v0.2 bundle ingestion
│   └── config.py             # pydantic-settings
├── tests/
│   ├── conftest.py           # fake Neo4j driver / Ollama client fixtures
│   ├── test_memory_agent.py
│   ├── test_async_worker.py
│   ├── test_mcp_server.py
│   ├── test_cli.py
│   └── test_okf_ingest.py
├── requirements/
│   └── PRD.md
└── docs/superpowers/specs/
    └── 2026-08-16-memory-engine-design.md
```

File paths under `src/`/`tests/` match the PRD's literal acceptance-criteria
commands (`pytest tests/ -v --cov=src`, `python src/cli.py health`) exactly —
no `src/<package>/` nesting. `uv` manages dependencies on top of this flat
layout; a console-script entry point may additionally be added as a
convenience without changing the literal commands.

CLI name: `memory-engine` (invoked as `python src/cli.py <command>`).

## 3. Data model (Neo4j)

- `(:Episode {id, content, timestamp, s0})` — raw episodic events.
- `(:Concept {id, name, description, globalRelevance})` — abstracted
  knowledge (from consolidation) **and** ingested OKF concepts, sharing one
  label so both participate in the same retrieval and PageRank pass.
- `(:Episode)-[:RELATES_TO]->(:Concept)` — episode-to-concept links.
- `(:Concept)-[:RELATED_TO]->(:Concept)` — concept-to-concept links (used
  both for LLM-inferred relationships and for OKF markdown cross-links).
  This is the relationship type the GDS PageRank projection runs over.

OKF-specific properties stored on `:Concept` nodes ingested from a bundle:
`okf_type` (the OKF `type` field), `okf_status`, `generated_by`,
`generated_at`, `verified_tier` (`unverified` / `machine-confirmed` /
`human-reviewed`, derived per OKF §5.3), `stale_after`, `source` (literal
string `"okf"` to distinguish from consolidation-produced concepts).

## 4. Core Engine — `Neo4jMemoryAgent` (EP-01)

- `add_episode_async(content, concepts=None)`: validates input synchronously
  (fast, in-process), then `queue.put()`s the write — no network I/O on this
  path, satisfying the <1ms bound (CR-01).
- `retrieve_context(query, top_k)`: one hybrid Cypher query. Temporal
  salience `S(t) = S_0 * e^{-λΔt}` is computed per episode; concept side
  uses `coalesce(c.globalRelevance, 0.0)`. Results ranked by the combined
  score, limited to `top_k`.
- `consolidate(episode_ids=None)`: calls Ollama to abstract a batch of
  episodes into `:Concept` nodes/rules. Triggered only by the
  `force_consolidation` MCP tool / CLI-equivalent — no background scheduler
  in v1.

## 5. Async Worker & DLQ (EP-02)

- Daemon thread draining `queue.Queue`, batching writes via Cypher `UNWIND`.
- `execute_batch_with_backoff(batch)`: 5 retries, exponential backoff +
  jitter. Exhausted retries → batch appended as JSON lines to
  `failed_episodes_dlq.jsonl`; the worker keeps running — no exception ever
  reaches the caller (CR-02).
- After each successful batch commit, triggers a GDS PageRank refresh
  (recomputing `:Concept.globalRelevance` over the `RELATED_TO` graph
  projection) — this is the diagram's "GDS PageRank Refresh" box, distinct
  from consolidation.
- `replay-dlq` reuses this worker's batch-write path: reads the JSONL file,
  re-attempts each line, removes only the lines that succeeded (CR-03).

## 6. MCP Server & CLI (EP-03)

FastMCP stdio server, tools:
- `add_memory(content, concepts=None)`
- `retrieve_context(query, top_k=5)`
- `force_consolidation(episode_ids=None)`
- `ingest_okf_bundle(source, ref=None)` — `source` is a local path or git URL

Resource:
- `memory://health` — Neo4j connectivity, queue depth, DLQ line count, last
  PageRank refresh timestamp.

Typer/Rich CLI, thin wrapper over the same agent/worker:
- `add`, `search`, `health`, `replay-dlq`, `ingest-okf <path-or-git-url>`

Every exception from Neo4j/Ollama is caught at the MCP-tool / CLI-command
boundary and turned into a clean error response — writes degrade to the
DLQ, reads degrade to a clear "unavailable" message. This satisfies CR-02
for both interfaces uniformly.

## 7. OKF v0.2 Ingestion

New module, `src/okf_ingest.py`. Ingests an
[OKF v0.2](https://github.com/GoogleCloudPlatform/knowledge-catalog/blob/main/okf/SPEC.md)
knowledge bundle so it feeds the memory graph (per decision: **OKF feeds the
memory engine**, not the reverse).

- **Source**: a local directory path, or a git URL — a git URL is cloned
  into a local cache dir (`~/.cache/memory-engine/okf-bundles/<repo>`)
  before ingesting. `ref` optionally selects a branch/tag/commit.
- **Traversal**: walks the bundle tree; every `.md` file except reserved
  filenames (`index.md`, `log.md`, per OKF §3.1) is a concept document.
- **Parsing**: split YAML frontmatter from the markdown body. `type` is the
  only field OKF requires — ingestion MUST NOT reject a concept for missing
  optional fields, unknown `type` values, or unknown extra keys (OKF §11
  conformance).
- **Mapping to the graph**: `MERGE (:Concept {id: <bundle-relative path
  minus .md>})`, so re-running ingestion updates rather than duplicates.
  Sets `name`/`description` from `title`/`description`, and the OKF-specific
  properties listed in §3 above. Trust tier is derived from `verified`
  per OKF §5.3 and stored as metadata only — it does **not** change the
  hybrid retrieval formula in v1 (explicit decision; may be revisited).
- **Links**: markdown links between concept files (OKF §6.1, both
  bundle-relative `/path.md` and relative `./path.md` forms) become
  `(:Concept)-[:RELATED_TO]->(:Concept)` edges, resolved by concept ID. If
  the target ID doesn't exist as a `:Concept` node — whether from this
  bundle, a prior ingestion, or consolidation — the edge is simply not
  created (OKF §6.1 requires consumers tolerate broken links; no stub nodes
  are created).
- **Attested Computation concepts** (`type: Attested Computation`): ingested
  like any other concept (their `runtime`/`parameters`/`executor`/`attester`
  fields are captured as properties for visibility), but no executor/attester
  runtime is implemented — OKF itself describes that as informative,
  runtime-only, and out of scope for v0.2 (§10.5, §12 "Considered and
  deferred"). Building it would be speculative for this project.

## 8. Error handling summary

| Failure | Behavior |
|---|---|
| Neo4j unreachable during `add_episode_async` | Item stays queued; batch write retries with backoff; DLQ on exhaustion. Caller never sees an exception. |
| Neo4j unreachable during `retrieve_context` / `health` / `ingest-okf` | Caught at CLI/MCP boundary, surfaced as a clear error message — never a raw traceback or unhandled exception. |
| Ollama unreachable during `consolidate` | `force_consolidation` returns a clear error; does not affect the write path. |
| Malformed OKF frontmatter | Skipped with a warning in the ingestion summary; does not abort the whole bundle ingest. |

## 9. Testing

- Unit tests mock the Neo4j driver and Ollama client — fast, no Docker
  required for the default `pytest` run.
- `@pytest.mark.integration` tests run against the real `docker-compose`
  stack, covering CR-01 (latency), CR-02 (DLQ on outage), CR-03 (DLQ
  replay), and OKF ingestion end-to-end against a small fixture bundle.
- MCP protocol surface validated manually via
  `npx @modelcontextprotocol/inspector python src/mcp_server.py` (PRD §5),
  documented as a manual verification step rather than an automated test
  (requires Node.js).

## 10. Infra

`docker-compose.yml`: `neo4j:5-community` with the GDS plugin enabled via
`NEO4J_PLUGINS`, default local-dev credentials in `.env.example` (not real
secrets). Ollama assumed already running locally (`http://localhost:11434`)
with `llama3.1` as the default model, configurable via env var.

## 11. Decisions log

| Decision | Choice | Rationale |
|---|---|---|
| Neo4j provisioning | Docker Compose | Reproducible local dev, no manual GDS install. |
| Ollama | Already installed locally | User confirmed; no bundled setup scripts needed. |
| Packaging | uv + pyproject.toml | Modern, fast, single lockfile; PRD's literal file paths preserved. |
| Consolidation trigger | On-demand (`force_consolidation`) only | Matches PRD explicitly; no background scheduler in v1. |
| OKF bundle source | Local path + git URL | Convenience of direct git ingestion accepted despite added surface area. |
| OKF trust in ranking | Metadata only, not scored | Keeps v1 scope to what the PRD specifies; revisit later if needed. |
