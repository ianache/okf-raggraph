## Task 12: OKF ingestion — frontmatter/body parsing + bundle traversal

**Files:**
- Create: `src/okf_ingest.py`
- Test: `tests/test_okf_ingest.py`

**Interfaces:**
- Produces: `RESERVED_FILENAMES: set[str]`, `OkfConcept` dataclass (`concept_id: str`, `frontmatter: dict`, `body: str`, `file_path: Path`), `walk_bundle(bundle_path: Path) -> list[Path]`, `parse_concept_file(path: Path, bundle_root: Path) -> OkfConcept | None`, `derive_trust_tier(frontmatter: dict) -> str`. Consumed by Task 13.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_okf_ingest.py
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_okf_ingest.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.okf_ingest'`

- [ ] **Step 3: Write minimal implementation**

```python
# src/okf_ingest.py
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

RESERVED_FILENAMES = {"index.md", "log.md"}


@dataclass
class OkfConcept:
    concept_id: str
    frontmatter: dict
    body: str
    file_path: Path


def walk_bundle(bundle_path: Path) -> list[Path]:
    return sorted(
        p for p in bundle_path.rglob("*.md") if p.name not in RESERVED_FILENAMES
    )


def parse_concept_file(path: Path, bundle_root: Path) -> OkfConcept | None:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return None
    parts = text.split("---", 2)
    if len(parts) < 3:
        return None
    _, raw_frontmatter, body = parts
    frontmatter = yaml.safe_load(raw_frontmatter) or {}
    if not isinstance(frontmatter, dict) or not frontmatter.get("type"):
        return None
    concept_id = str(path.relative_to(bundle_root).with_suffix("")).replace("\\", "/")
    return OkfConcept(concept_id=concept_id, frontmatter=frontmatter, body=body.strip(), file_path=path)


def derive_trust_tier(frontmatter: dict) -> str:
    verified = frontmatter.get("verified")
    if not verified:
        return "unverified"
    entries = verified if isinstance(verified, list) else [verified]
    for entry in entries:
        by = entry.get("by", "") if isinstance(entry, dict) else ""
        if by.startswith("human:"):
            return "human-reviewed"
    return "machine-confirmed"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_okf_ingest.py -v`
Expected: PASS. Note: add `pyyaml` was already declared in `pyproject.toml` (Task 1) — run `uv sync` if the import fails locally.

- [ ] **Step 5: Commit**

```bash
git add src/okf_ingest.py tests/test_okf_ingest.py
git commit -m "feat: add OKF v0.2 frontmatter parsing and bundle traversal"
```

---

