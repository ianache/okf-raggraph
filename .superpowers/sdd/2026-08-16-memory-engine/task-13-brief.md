## Task 13: OKF ingestion — link extraction + Neo4j MERGE

**Files:**
- Modify: `src/okf_ingest.py`
- Test: `tests/test_okf_ingest.py`

**Interfaces:**
- Produces: `extract_links(concept: OkfConcept, bundle_root: Path) -> list[str]`, `concept_to_properties(concept: OkfConcept) -> dict`, `ingest_bundle(bundle_path: Path, driver) -> dict` (returns `{"concepts_ingested": N, "edges_created": M, "skipped": K}`).

- [ ] **Step 1: Write the failing test**

```python
# tests/test_okf_ingest.py (append)
from src.okf_ingest import concept_to_properties, extract_links, ingest_bundle


def test_extract_links_resolves_absolute_and_relative_forms(tmp_path):
    write(tmp_path / "tables" / "orders.md", "---\ntype: BigQuery Table\n---\nSee [customers](/tables/customers.md) and [x](./siblings.md).")
    concept = parse_concept_file(tmp_path / "tables" / "orders.md", tmp_path)

    links = extract_links(concept, tmp_path)

    assert links == ["tables/customers", "tables/siblings"]


def test_extract_links_ignores_external_urls(tmp_path):
    write(tmp_path / "a.md", "---\ntype: Playbook\n---\nSee [external](https://example.com/doc).")
    concept = parse_concept_file(tmp_path / "a.md", tmp_path)

    assert extract_links(concept, tmp_path) == []


def test_concept_to_properties_derives_okf_fields(tmp_path):
    write(
        tmp_path / "m.md",
        "---\n"
        "type: Metric\n"
        "title: Revenue\n"
        "description: Recognized revenue.\n"
        "status: stable\n"
        "stale_after: 2026-09-23\n"
        "generated: { by: reference_agent/gemini-2.5-pro, at: 2026-06-20T22:53:05Z }\n"
        "verified: { by: human:ahormati, at: 2026-06-25T09:00:00Z }\n"
        "---\nbody",
    )
    concept = parse_concept_file(tmp_path / "m.md", tmp_path)

    props = concept_to_properties(concept)

    assert props["id"] == "m"
    assert props["name"] == "Revenue"
    assert props["okf_type"] == "Metric"
    assert props["okf_status"] == "stable"
    assert props["generated_by"] == "reference_agent/gemini-2.5-pro"
    assert props["verified_tier"] == "human-reviewed"
    assert props["stale_after"] == "2026-09-23"
    assert props["source"] == "okf"


def test_ingest_bundle_merges_concepts_and_creates_edges_for_existing_targets(tmp_path, fake_driver):
    write(tmp_path / "a.md", "---\ntype: Metric\ntitle: A\n---\nSee [b](/b.md).")
    write(tmp_path / "b.md", "---\ntype: Metric\ntitle: B\n---\nno links")

    def side_effect(query, params):
        from unittest.mock import MagicMock

        result = MagicMock()
        if "RETURN count" in query:
            result.single.return_value = {"created": 1}
        return result

    fake_driver.session_obj._run_side_effect = side_effect

    summary = ingest_bundle(tmp_path, fake_driver)

    assert summary["concepts_ingested"] == 2
    assert summary["edges_created"] == 1
    assert summary["skipped"] == 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_okf_ingest.py -k "extract_links or concept_to_properties or ingest_bundle" -v`
Expected: FAIL with `ImportError: cannot import name 'extract_links'`

- [ ] **Step 3: Update tests/conftest.py FakeSession to support side_effect returning a MagicMock with `.single()`**

The `FakeSession.run` already supports a callable `run_side_effect` per Task 2's `conftest.py` — no change needed there. Confirm `fake_driver` fixture accepts overriding `_run_side_effect` directly on the fixture instance (it does, since `FakeSession.__init__` stores it as an instance attribute).

- [ ] **Step 4: Implement link extraction, property mapping, and ingest_bundle**

```python
# src/okf_ingest.py (add imports at top)
import re
```

```python
# src/okf_ingest.py (add module-level constant near RESERVED_FILENAMES)
LINK_PATTERN = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
```

```python
# src/okf_ingest.py (add functions)
def extract_links(concept: OkfConcept, bundle_root: Path) -> list[str]:
    targets: list[str] = []
    for match in LINK_PATTERN.finditer(concept.body):
        target = match.group(1)
        if target.startswith(("http://", "https://")):
            continue
        if target.startswith("/"):
            resolved = target.lstrip("/")
        else:
            resolved_path = (concept.file_path.parent / target).resolve()
            resolved = str(resolved_path.relative_to(bundle_root.resolve())).replace("\\", "/")
        if resolved.endswith(".md"):
            resolved = resolved[: -len(".md")]
        targets.append(resolved)
    return targets


def concept_to_properties(concept: OkfConcept) -> dict:
    fm = concept.frontmatter
    generated = fm.get("generated") or {}
    return {
        "id": concept.concept_id,
        "name": fm.get("title", concept.concept_id),
        "description": fm.get("description", ""),
        "okf_type": fm.get("type"),
        "okf_status": fm.get("status", "stable"),
        "generated_by": generated.get("by"),
        "generated_at": generated.get("at"),
        "verified_tier": derive_trust_tier(fm),
        "stale_after": fm.get("stale_after"),
        "source": "okf",
    }


def ingest_bundle(bundle_path: Path, driver) -> dict:
    bundle_root = bundle_path.resolve()
    concept_files = walk_bundle(bundle_root)
    concepts: dict[str, OkfConcept] = {}
    skipped = 0
    for file_path in concept_files:
        concept = parse_concept_file(file_path, bundle_root)
        if concept is None:
            skipped += 1
            continue
        concepts[concept.concept_id] = concept

    edges_created = 0
    with driver.session() as session:
        for concept in concepts.values():
            session.run(
                """
                MERGE (c:Concept {id: $id})
                SET c.name = $name, c.description = $description,
                    c.okf_type = $okf_type, c.okf_status = $okf_status,
                    c.generated_by = $generated_by, c.generated_at = $generated_at,
                    c.verified_tier = $verified_tier, c.stale_after = $stale_after,
                    c.source = $source
                """,
                **concept_to_properties(concept),
            )
        for concept in concepts.values():
            for target_id in extract_links(concept, bundle_root):
                result = session.run(
                    """
                    MATCH (a:Concept {id: $source_id}), (b:Concept {id: $target_id})
                    MERGE (a)-[:RELATED_TO]->(b)
                    RETURN count(*) AS created
                    """,
                    source_id=concept.concept_id,
                    target_id=target_id,
                )
                row = result.single()
                if row and row["created"] > 0:
                    edges_created += 1

    return {
        "concepts_ingested": len(concepts),
        "edges_created": edges_created,
        "skipped": skipped,
    }
```

- [ ] **Step 5: Run test to verify it passes**

Run: `uv run pytest tests/test_okf_ingest.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add src/okf_ingest.py tests/test_okf_ingest.py
git commit -m "feat: ingest OKF concepts and links into the memory graph"
```

---

