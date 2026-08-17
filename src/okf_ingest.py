from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import yaml

RESERVED_FILENAMES = {"index.md", "log.md"}
LINK_PATTERN = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")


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


def _stringify_date(value):
    """YAML auto-parses bare ISO dates/timestamps into date/datetime objects;
    normalize back to strings so downstream consumers get a consistent type."""
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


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
        "generated_at": _stringify_date(generated.get("at")),
        "verified_tier": derive_trust_tier(fm),
        "stale_after": _stringify_date(fm.get("stale_after")),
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


def is_git_url(source: str) -> bool:
    if source.endswith(".git"):
        return True
    parsed = urlparse(source)
    return parsed.scheme in ("http", "https", "git", "ssh")


def resolve_bundle_path(source: str, cache_dir: Path, ref: str | None = None) -> Path:
    if not is_git_url(source):
        return Path(source)
    repo_name = Path(urlparse(source).path).stem or "bundle"
    if not repo_name or repo_name == ".":
        repo_name = source.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")
    target = cache_dir / repo_name
    cache_dir.mkdir(parents=True, exist_ok=True)
    if target.exists():
        subprocess.run(["git", "-C", str(target), "fetch", "--all"], check=True)
    else:
        subprocess.run(["git", "clone", source, str(target)], check=True)
    if ref:
        subprocess.run(["git", "-C", str(target), "checkout", ref], check=True)
    return target


def ingest_okf_bundle(source: str, settings, driver, ref: str | None = None) -> dict:
    cache_dir = Path(settings.okf_cache_dir).expanduser()
    bundle_path = resolve_bundle_path(source, cache_dir, ref)
    return ingest_bundle(bundle_path, driver)


def ingest_okf_bundle_tool(settings, driver, source: str, ref: str | None = None) -> dict:
    try:
        summary = ingest_okf_bundle(source, settings, driver, ref)
        return {"status": "ok", "summary": summary}
    except Exception as exc:
        return {"status": "error", "message": str(exc)}
