from pathlib import Path

from src.okf_ingest import derive_trust_tier, parse_concept_file, walk_bundle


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
