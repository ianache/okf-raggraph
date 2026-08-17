# Task 13 Report: OKF ingestion — link extraction + Neo4j MERGE

## What was implemented

Added to `src/okf_ingest.py`:
- `LINK_PATTERN` regex constant for matching markdown links.
- `extract_links(concept, bundle_root) -> list[str]`: resolves markdown links in a concept's body to concept IDs. Handles `/absolute` (bundle-root-relative) and `./relative` (concept-file-relative) forms, strips `.md` suffixes, and skips `http://`/`https://` external URLs.
- `concept_to_properties(concept) -> dict`: maps `OkfConcept` frontmatter to a flat dict of Neo4j node properties (`id`, `name`, `description`, `okf_type`, `okf_status`, `generated_by`, `generated_at`, `verified_tier` via Task 12's `derive_trust_tier`, `stale_after`, `source`).
- `ingest_bundle(bundle_path, driver) -> dict`: walks the bundle, parses every file, `MERGE`s each successfully-parsed concept as a `:Concept` node (files that fail to parse — e.g. malformed YAML or missing `type` — are counted in `skipped`, not treated as errors), then for every extracted link runs a `MATCH ... MERGE (a)-[:RELATED_TO]->(b)` query. Because the query uses `MATCH` on both endpoints, links to concepts that don't exist in the graph simply match nothing and the `MERGE` doesn't fire — no ghost nodes, no errors, consistent with OKF's tolerance for "not-yet-written knowledge". Returns `{"concepts_ingested", "edges_created", "skipped"}`.

A small helper `_stringify_date(value)` was added and used for `stale_after` and `generated_at`. See "Issues found and fixed" below for why.

Added to `tests/test_okf_ingest.py` (imports updated at top of file to include the four new names):
- `test_extract_links_resolves_absolute_and_relative_forms`
- `test_extract_links_ignores_external_urls`
- `test_concept_to_properties_derives_okf_fields`
- `test_ingest_bundle_merges_concepts_and_creates_edges_for_existing_targets`
- `test_ingest_bundle_sends_merge_queries_with_expected_params` (added beyond the brief — see below)
- `test_ingest_bundle_skips_broken_links_without_error` (added beyond the brief — see below)

All test bodies for the first four match the brief's exact code, verbatim (only the import statement was relocated to the top of the file for style consistency instead of being inlined mid-file as the raw "append" snippet showed).

## Issues found and fixed

**Bug: YAML auto-parses bare dates/timestamps into `datetime.date`/`datetime.datetime` objects.**

The brief's exact implementation had `"stale_after": fm.get("stale_after")`. Frontmatter like `stale_after: 2026-09-23` (no quotes) is parsed by `yaml.safe_load` into a `datetime.date` object, not a string. The brief's own test asserts `props["stale_after"] == "2026-09-23"` (a string), which fails against the raw date object.

Fix: added `_stringify_date(value)` which calls `.isoformat()` on anything that has it (covers both `date` and `datetime`), leaving other types untouched. Applied to both `stale_after` and `generated_at` (the latter has the same underlying issue with `generated: { at: 2026-06-20T22:53:05Z }`, though no test in the brief happens to assert on it — fixed for consistency since it's the same root cause in the same function).

This is confined to my new `concept_to_properties` function inside the in-scope file, so no escalation was needed.

## Extra test coverage added beyond the brief

The task instructions' self-review checklist explicitly asks: "do tests verify the actual Cypher MERGE queries and their params (not just return values)?" and "Does a test cover a broken link (target not in bundle) being skipped without error?" The brief's four prescribed tests don't cover either point directly (the edge-creation test only checks return-value counts, and no test omits an existing target). I added two supplementary tests to close this gap without altering the brief's prescribed tests:

- `test_ingest_bundle_sends_merge_queries_with_expected_params`: inspects `fake_driver.session_obj.queries` directly, confirming two `MERGE (c:Concept ...)` queries fire with correct per-concept params (id/name/okf_type/okf_status/source), and exactly one `RELATED_TO` query fires with `{"source_id": "a", "target_id": "b"}`, using the exact literal Cypher text for the match clause.
- `test_ingest_bundle_skips_broken_links_without_error`: a bundle with a single concept linking to `/nope.md` (never written). Uses the default `fake_driver` (no side-effect override), which returns a `MagicMock` whose `.single()` returns `None` — mirroring what a real driver would return when the `MATCH` finds no matching target node. Asserts `edges_created == 0`, `skipped == 0`, `concepts_ingested == 1`, with no exception raised.

## TDD evidence

**RED** — ran before implementing, to confirm the new tests fail for the expected reason (missing symbols):

```
$ uv run pytest tests/test_okf_ingest.py -k "extract_links or concept_to_properties or ingest_bundle" -v
ERROR collecting tests/test_okf_ingest.py
E   ImportError: cannot import name 'concept_to_properties' from 'src.okf_ingest'
Interrupted: 1 error during collection
```
Expected and correct: the functions didn't exist yet.

**Intermediate RED** (found during first GREEN attempt, before the date-string fix):

```
$ uv run pytest tests/test_okf_ingest.py -v
FAILED tests/test_okf_ingest.py::test_concept_to_properties_derives_okf_fields
AssertionError: assert datetime.date(2026, 9, 23) == '2026-09-23'
```
Root-caused to YAML auto-parsing bare dates (see above), fixed with `_stringify_date`.

**GREEN** — full module test run after implementation + fix:

```
$ uv run pytest tests/test_okf_ingest.py -v
collected 14 items
tests/test_okf_ingest.py::test_walk_bundle_skips_reserved_filenames PASSED
tests/test_okf_ingest.py::test_parse_concept_file_extracts_frontmatter_and_body PASSED
tests/test_okf_ingest.py::test_parse_concept_file_rejects_missing_type PASSED
tests/test_okf_ingest.py::test_parse_concept_file_rejects_no_frontmatter PASSED
tests/test_okf_ingest.py::test_parse_concept_file_rejects_malformed_yaml PASSED
tests/test_okf_ingest.py::test_derive_trust_tier_unverified_by_default PASSED
tests/test_okf_ingest.py::test_derive_trust_tier_machine_confirmed_for_process_actor PASSED
tests/test_okf_ingest.py::test_derive_trust_tier_human_reviewed_when_any_human_verifier PASSED
tests/test_okf_ingest.py::test_extract_links_resolves_absolute_and_relative_forms PASSED
tests/test_okf_ingest.py::test_extract_links_ignores_external_urls PASSED
tests/test_okf_ingest.py::test_concept_to_properties_derives_okf_fields PASSED
tests/test_okf_ingest.py::test_ingest_bundle_merges_concepts_and_creates_edges_for_existing_targets PASSED
tests/test_okf_ingest.py::test_ingest_bundle_sends_merge_queries_with_expected_params PASSED
tests/test_okf_ingest.py::test_ingest_bundle_skips_broken_links_without_error PASSED
14 passed in 0.19s
```

**Full suite** — run once before committing:

```
$ uv run pytest
tests\test_async_worker.py ..........   [ 20%]
tests\test_cli.py .....                 [ 31%]
tests\test_config.py ..                 [ 35%]
tests\test_mcp_server.py .........      [ 54%]
tests\test_memory_agent.py ........     [ 70%]
tests\test_okf_ingest.py ..............  [100%]
48 passed, 1 warning in 1.65s
```
(The one warning is a pre-existing, unrelated pydantic-settings `IncompleteFieldDefinitionWarning` in `test_mcp_server.py`, not touched by this task.)

## Files changed

- `D:\02-PERSONAL\01-PROJECTS\35-OKF-RAGGraph\src\okf_ingest.py` — added `re` import, `LINK_PATTERN`, `extract_links`, `_stringify_date`, `concept_to_properties`, `ingest_bundle`.
- `D:\02-PERSONAL\01-PROJECTS\35-OKF-RAGGraph\tests\test_okf_ingest.py` — expanded import list; appended 6 tests (4 from brief verbatim + 2 supplementary).

No changes to `tests/conftest.py` (confirmed `FakeSession`/`FakeDriver` already support everything needed, per Step 3 of the brief — `fake_driver.session_obj._run_side_effect` is directly assignable as a plain instance attribute).

## Self-review

- **Completeness:** Both absolute (`/path.md`) and relative (`./path.md`) link forms resolved correctly (verified by test). External URLs ignored (verified by test). Links to concepts not in the ingested set are skipped without creating ghost nodes or raising errors — this is delegated to Neo4j's `MATCH` semantics (no match → no `MERGE` execution) and independently verified against the fake driver's `None`-returning default.
- **Quality:** Follows existing module style (dataclass-free plain functions, `from __future__ import annotations` already present, type hints matching existing functions).
- **Discipline:** No git-URL support (Task 14) or MCP/CLI wiring (Task 15) was added. `_stringify_date` is the only addition beyond the brief's literal implementation code, and it's a minimal, necessary bug fix (without it, the brief's own prescribed test fails) — not new functionality.
- **Testing:** TDD followed (RED confirmed via ImportError, then a second RED discovered and fixed during GREEN verification, then full GREEN). Supplementary tests directly inspect captured Cypher query text and params, and explicitly cover the broken-link-skipped case. Test output is pristine (no warnings, no skips, no xfails).

## Concerns

None blocking. Worth flagging to whoever reviews the plan: the brief's literal implementation snippet for `concept_to_properties` has the same YAML-date-parsing defect that Task 12 already hit once for malformed YAML — frontmatter values that look like dates or timestamps come back as Python `date`/`datetime` objects from `yaml.safe_load`, not strings, unless quoted in the source YAML. This will likely resurface in any future task that reads other frontmatter fields resembling dates.

## Fix report: review finding — missing `skipped`-counting test

**Finding (Important, from reviewer):** `skipped` is part of `ingest_bundle`'s documented return contract, but no test exercised `ingest_bundle` against a malformed file to assert a nonzero `skipped` count. The `skipped`-counting branch itself was already correct (verified by inspection, mirrors the brief verbatim) — this was a coverage gap, not a functional defect.

**Fix applied:** Added `test_ingest_bundle_counts_skipped_for_malformed_files` to `tests/test_okf_ingest.py`, reusing Task 12's malformed-YAML fixture pattern (unterminated quote in frontmatter, the same pattern used in `test_parse_concept_file_rejects_malformed_yaml`):

```python
def test_ingest_bundle_counts_skipped_for_malformed_files(tmp_path, fake_driver):
    write(tmp_path / "good.md", "---\ntype: Metric\ntitle: Good\n---\nbody")
    write(tmp_path / "malformed.md", '---\ntitle: "unterminated quote\n---\nbody')

    summary = ingest_bundle(tmp_path, fake_driver)

    assert summary["concepts_ingested"] == 1
    assert summary["skipped"] == 1
    assert summary["edges_created"] == 0
```

This uses the default `fake_driver` (no side-effect override needed, since `good.md` has no links, so only the `MERGE (c:Concept ...)` query path is exercised).

**Test output (focused run):**

```
$ uv run pytest tests/test_okf_ingest.py -v
collected 15 items
...
tests/test_okf_ingest.py::test_ingest_bundle_counts_skipped_for_malformed_files PASSED [100%]
15 passed in 0.18s
```

**Full suite (run before commit):**

```
$ uv run pytest
collected 49 items
tests\test_async_worker.py ..........   [ 20%]
tests\test_cli.py .....                 [ 30%]
tests\test_config.py ..                 [ 34%]
tests\test_mcp_server.py .........      [ 53%]
tests\test_memory_agent.py ........     [ 69%]
tests\test_okf_ingest.py ...............  [100%]
49 passed, 1 warning in 1.79s
```
(Same pre-existing, unrelated pydantic-settings warning as before.)

**Commit:** `3d5aa27` — "test: verify ingest_bundle counts skipped malformed files"

**Minor note (informational, no action taken):** reviewer noted the date-stringification fix's `.isoformat()` reformats a `Z`-suffix UTC datetime (e.g. `2026-06-20T22:53:05Z`) to `+00:00` notation (semantically identical, not a literal string round-trip). No change made per reviewer's guidance that this isn't something to fix now — flagging here for awareness if a later task reads `generated_at` expecting the exact source string.
