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
    try:
        frontmatter = yaml.safe_load(raw_frontmatter) or {}
    except yaml.YAMLError:
        return None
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
