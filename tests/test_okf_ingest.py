from pathlib import Path

from src.config import Settings
from src.okf_ingest import (
    concept_to_properties,
    derive_trust_tier,
    extract_links,
    ingest_bundle,
    ingest_okf_bundle,
    is_git_url,
    parse_concept_file,
    resolve_bundle_path,
    walk_bundle,
)


def write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_walk_bundle_skips_reserved_filenames(tmp_path):
    write(tmp_path / "index.md", "no frontmatter here")
    write(tmp_path / "log.md", "# log")
    write(tmp_path / "concepts" / "a.md", "---\ntype: Metric\n---\nbody")

    files = walk_bundle(tmp_path)

    assert files == [tmp_path / "concepts" / "a.md"]


def test_parse_concept_file_extracts_frontmatter_and_body(tmp_path):
    path = tmp_path / "tables" / "orders.md"
    write(
        path,
        "---\n"
        "type: BigQuery Table\n"
        "title: Customer Orders\n"
        "description: One row per order.\n"
        "---\n\n"
        "# Schema\nSome body text.\n",
    )

    concept = parse_concept_file(path, tmp_path)

    assert concept is not None
    assert concept.concept_id == "tables/orders"
    assert concept.frontmatter["type"] == "BigQuery Table"
    assert concept.frontmatter["title"] == "Customer Orders"
    assert "Some body text." in concept.body


def test_parse_concept_file_rejects_missing_type(tmp_path):
    path = tmp_path / "bad.md"
    write(path, "---\ntitle: No type here\n---\nbody")

    assert parse_concept_file(path, tmp_path) is None


def test_parse_concept_file_rejects_no_frontmatter(tmp_path):
    path = tmp_path / "plain.md"
    write(path, "just a plain markdown file, no frontmatter")

    assert parse_concept_file(path, tmp_path) is None


def test_parse_concept_file_rejects_malformed_yaml(tmp_path):
    path = tmp_path / "malformed.md"
    write(path, '---\ntitle: "unterminated quote\n---\nbody')

    assert parse_concept_file(path, tmp_path) is None


def test_derive_trust_tier_unverified_by_default():
    assert derive_trust_tier({}) == "unverified"


def test_derive_trust_tier_machine_confirmed_for_process_actor():
    fm = {"verified": {"by": "process:finance-nightly", "at": "2026-06-26T02:00:00Z"}}
    assert derive_trust_tier(fm) == "machine-confirmed"


def test_derive_trust_tier_human_reviewed_when_any_human_verifier():
    fm = {
        "verified": [
            {"by": "process:finance-nightly", "at": "2026-06-26T02:00:00Z"},
            {"by": "human:ahormati", "at": "2026-06-25T09:00:00Z"},
        ]
    }
    assert derive_trust_tier(fm) == "human-reviewed"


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


def test_ingest_bundle_sends_merge_queries_with_expected_params(tmp_path, fake_driver):
    write(tmp_path / "a.md", "---\ntype: Metric\ntitle: A\n---\nSee [b](/b.md).")
    write(tmp_path / "b.md", "---\ntype: Metric\ntitle: B\n---\nno links")

    def side_effect(query, params):
        from unittest.mock import MagicMock

        result = MagicMock()
        if "RETURN count" in query:
            result.single.return_value = {"created": 1}
        return result

    fake_driver.session_obj._run_side_effect = side_effect

    ingest_bundle(tmp_path, fake_driver)

    queries = fake_driver.session_obj.queries
    concept_queries = [(q, p) for q, p in queries if "MERGE (c:Concept" in q]
    assert len(concept_queries) == 2

    a_params = next(p for q, p in concept_queries if p["id"] == "a")
    assert a_params["name"] == "A"
    assert a_params["okf_type"] == "Metric"
    assert a_params["okf_status"] == "stable"
    assert a_params["source"] == "okf"

    edge_queries = [(q, p) for q, p in queries if "RELATED_TO" in q]
    assert len(edge_queries) == 1
    edge_query, edge_params = edge_queries[0]
    assert "MATCH (a:Concept {id: $source_id}), (b:Concept {id: $target_id})" in edge_query
    assert edge_params == {"source_id": "a", "target_id": "b"}


def test_ingest_bundle_skips_broken_links_without_error(tmp_path, fake_driver):
    write(tmp_path / "a.md", "---\ntype: Metric\ntitle: A\n---\nSee [missing](/nope.md).")

    summary = ingest_bundle(tmp_path, fake_driver)

    assert summary["concepts_ingested"] == 1
    assert summary["edges_created"] == 0
    assert summary["skipped"] == 0


def test_ingest_bundle_counts_skipped_for_malformed_files(tmp_path, fake_driver):
    write(tmp_path / "good.md", "---\ntype: Metric\ntitle: Good\n---\nbody")
    write(tmp_path / "malformed.md", '---\ntitle: "unterminated quote\n---\nbody')

    summary = ingest_bundle(tmp_path, fake_driver)

    assert summary["concepts_ingested"] == 1
    assert summary["skipped"] == 1
    assert summary["edges_created"] == 0


def test_is_git_url_detects_https_and_git_suffix():
    assert is_git_url("https://github.com/acme/bundle.git") is True
    assert is_git_url("git@github.com:acme/bundle.git") is True
    assert is_git_url("/local/path/to/bundle") is False


def test_resolve_bundle_path_returns_local_path_unchanged(tmp_path):
    local = tmp_path / "bundle"
    local.mkdir()

    resolved = resolve_bundle_path(str(local), tmp_path / "cache")

    assert resolved == local


def test_resolve_bundle_path_clones_git_url(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "src.okf_ingest.subprocess.run",
        lambda args, **kwargs: calls.append(args),
    )
    cache_dir = tmp_path / "cache"

    resolved = resolve_bundle_path("https://github.com/acme/bundle.git", cache_dir, ref="v1.0")

    assert resolved == cache_dir / "bundle"
    assert calls[0] == ["git", "clone", "https://github.com/acme/bundle.git", str(cache_dir / "bundle")]
    assert calls[-1] == ["git", "-C", str(resolved), "checkout", "v1.0"]


def test_resolve_bundle_path_fetches_existing_clone_instead_of_cloning(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "src.okf_ingest.subprocess.run",
        lambda args, **kwargs: calls.append(args),
    )
    cache_dir = tmp_path / "cache"
    target = cache_dir / "bundle"
    target.mkdir(parents=True, exist_ok=True)

    resolved = resolve_bundle_path("https://github.com/acme/bundle.git", cache_dir)

    assert resolved == target
    assert ["git", "-C", str(target), "fetch", "--all"] in calls
    assert not any("clone" in str(call_args) for call_args in calls)


def test_ingest_okf_bundle_uses_local_path_directly(tmp_path, fake_driver):
    write(tmp_path / "a.md", "---\ntype: Metric\ntitle: A\n---\nno links")
    settings = Settings(_env_file=None, okf_cache_dir=str(tmp_path / "cache"))

    summary = ingest_okf_bundle(str(tmp_path), settings, fake_driver)

    assert summary["concepts_ingested"] == 1
