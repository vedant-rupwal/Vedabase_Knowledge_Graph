"""Reconcile and freeze the extracted Vedabase source layers.

This module deliberately stops at source consolidation.  It does not run
semantic extraction, entity resolution, relationship extraction, or graph
compilation.  The SQLite source store is the operational authority, the
source archive is the immutable replay/evidence layer, and passages.jsonl is
the versioned streaming compatibility export.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import time
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import source_archive
import source_store
import storage_catalog
import storage_manager


ROOT = Path(__file__).resolve().parent
CORPUS_PATH = ROOT / "corpus" / "passages.jsonl"
ARCHIVE_INDEX_PATH = ROOT / "data" / "source_archive" / "index.jsonl"
ARCHIVE_MANIFEST_PATH = ROOT / "data" / "source_archive" / "manifest.json"
SOURCE_DB_PATH = ROOT / "data" / "source_store" / "source_store.sqlite3"
QUEUE_PATH = ROOT / "discovery_queue.json"
INVENTORY_PATH = ROOT / "inventory.json"
HIERARCHY_PATH = ROOT / "hierarchy.jsonl"
CHECKPOINT_PATH = ROOT / "corpus" / "source_checkpoint.json"
REPORTS = ROOT / "reports"


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def json_default(value: Any) -> Any:
    if isinstance(value, set):
        return sorted(value)
    raise TypeError(type(value).__name__)


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=json_default) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True, default=json_default) + "\n")
    temporary.replace(path)


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def iter_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    if not path.exists():
        return
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSONL at {path}:{line_number}: {exc}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"non-object JSONL row at {path}:{line_number}")
            yield row


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalized_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", str(text or "")).casefold()
    return re.sub(r"\s+", " ", text).strip()


def text_hash(text: str) -> str:
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()


def _location(row: dict[str, Any]) -> dict[str, Any]:
    return {
        key: row.get(key)
        for key in ("id", "url", "page_url", "work_id", "canonical_ref", "reference", "section_type", "source_order")
        if row.get(key) is not None
    }


def _source_span_audit(span_rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not span_rows:
        return {
            "status": "not_applicable",
            "source_span_fields_present": False,
            "source_span_overlap_count": 0,
            "reason": "canonical passage records contain no source_id/start_offset/end_offset fields",
        }
    by_source: dict[str, list[tuple[int, int, str]]] = defaultdict(list)
    invalid = 0
    for row in span_rows:
        source_id = str(row.get("source_id"))
        try:
            start = int(row["start_offset"])
            end = int(row["end_offset"])
        except (KeyError, TypeError, ValueError):
            invalid += 1
            continue
        if end <= start:
            invalid += 1
            continue
        by_source[source_id].append((start, end, str(row.get("id", ""))))
    overlaps: list[dict[str, Any]] = []
    for source_id, intervals in by_source.items():
        intervals.sort()
        active: tuple[int, int, str] | None = None
        for start, end, passage_id in intervals:
            if active and start < active[1]:
                overlaps.append({"source_id": source_id, "a": active[2], "b": passage_id})
            if active is None or end > active[1]:
                active = (start, end, passage_id)
    return {
        "status": "checked",
        "source_span_fields_present": True,
        "source_span_records": len(span_rows),
        "invalid_source_spans": invalid,
        "source_span_overlap_count": len(overlaps),
        "overlaps": overlaps[:1000],
    }


def _collect_corpus() -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, Any]]], dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    normalized_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    span_rows: list[dict[str, Any]] = []
    duplicate_ids: list[str] = []
    content_hash_mismatches: list[dict[str, Any]] = []
    section_counts: Counter[str] = Counter()
    work_counts: Counter[str] = Counter()
    source_kind_counts: Counter[str] = Counter()
    hierarchy_by_work: dict[str, set[str]] = defaultdict(set)
    canonical_refs_by_work: dict[str, set[str]] = defaultdict(set)
    verse_like_by_work: Counter[str] = Counter()
    total = 0
    for row in iter_jsonl(CORPUS_PATH):
        total += 1
        passage_id = str(row.get("id", ""))
        if passage_id in records:
            duplicate_ids.append(passage_id)
        content = str(row.get("content", ""))
        expected_hash = row.get("text_sha256")
        actual_hash = text_hash(content)
        if expected_hash and expected_hash != actual_hash:
            content_hash_mismatches.append({"id": passage_id, "expected": expected_hash, "actual": actual_hash})
        work_id = str(row.get("work_id") or "(missing)")
        section_type = str(row.get("section_type") or "(missing)")
        section_counts[section_type] += 1
        work_counts[work_id] += 1
        source_kind_counts[str(row.get("source_kind") or "(missing)")] += 1
        for item in row.get("hierarchy") or []:
            hierarchy_by_work[work_id].add(str(item))
        reference = row.get("canonical_ref") or row.get("reference")
        if reference:
            reference_text = str(reference)
            canonical_refs_by_work[work_id].add(reference_text)
            if re.search(r"(?:^|[^0-9])\d+[:/.]\d+(?:[^0-9]|$)", reference_text) or re.search(r"\b(?:verse|text)\s+\d+", reference_text, re.I):
                verse_like_by_work[work_id] += 1
        location = _location(row)
        normalized_groups[hashlib.sha256(normalized_text(content).encode("utf-8")).hexdigest()].append(location)
        if all(key in row for key in ("source_id", "start_offset", "end_offset")):
            span_rows.append(row)
        records[passage_id] = {
            "text_sha256": expected_hash or actual_hash,
            "url": row.get("url"),
            "work_id": row.get("work_id"),
            "edition_id": row.get("edition_id"),
            "canonical_ref": row.get("canonical_ref"),
            "reference": row.get("reference"),
            "section_type": row.get("section_type"),
            "source_order": row.get("source_order"),
            "anchor": row.get("anchor"),
            "language": row.get("language"),
            "raw_sha256": row.get("raw_sha256"),
        }
    exact_groups = [
        {"normalized_text_sha256": digest, "count": len(locations), "locations": locations}
        for digest, locations in normalized_groups.items()
        if len(locations) > 1
    ]
    exact_groups.sort(key=lambda row: (-row["count"], row["normalized_text_sha256"]))
    duplicate_profile = {
        "groups": len(exact_groups),
        "records_in_groups": sum(row["count"] for row in exact_groups),
        "duplicate_records_beyond_first": sum(row["count"] - 1 for row in exact_groups),
        "max_group_size": max((row["count"] for row in exact_groups), default=0),
        "groups_spanning_multiple_urls": sum(len({item.get("url") for item in row["locations"]}) > 1 for row in exact_groups),
        "groups_spanning_multiple_work_ids": sum(len({item.get("work_id") for item in row["locations"]}) > 1 for row in exact_groups),
    }
    summary = {
        "passage_count": total,
        "unique_passage_ids": len(records),
        "duplicate_passage_id_count": len(duplicate_ids),
        "duplicate_passage_ids": duplicate_ids[:1000],
        "content_hash_mismatch_count": len(content_hash_mismatches),
        "content_hash_mismatches": content_hash_mismatches[:1000],
        "section_counts": dict(sorted(section_counts.items())),
        "work_counts": dict(sorted(work_counts.items())),
        "source_kind_counts": dict(sorted(source_kind_counts.items())),
        "hierarchy_counts_by_work": {k: len(v) for k, v in sorted(hierarchy_by_work.items())},
        "canonical_reference_counts_by_work": {k: len(v) for k, v in sorted(canonical_refs_by_work.items())},
        "verse_like_reference_counts_by_work": dict(sorted(verse_like_by_work.items())),
        "exact_normalized_text_duplicate_groups": len(exact_groups),
        "exact_normalized_text_duplicate_records": sum(row["count"] - 1 for row in exact_groups),
        "exact_normalized_text_duplicate_profile": duplicate_profile,
        "exact_normalized_text_duplicate_groups_detail": exact_groups[:5000],
        "source_span_audit": _source_span_audit(span_rows),
    }
    return records, normalized_groups, summary


def _sqlite_reconciliation(corpus: dict[str, dict[str, Any]]) -> dict[str, Any]:
    connection = sqlite3.connect(str(SOURCE_DB_PATH))
    connection.row_factory = sqlite3.Row
    db_ids: set[str] = set()
    missing_in_corpus: list[str] = []
    hash_mismatches: list[dict[str, Any]] = []
    metadata_mismatches: Counter[str] = Counter()
    db_section_counts: Counter[str] = Counter()
    db_work_counts: Counter[str] = Counter()
    for row in connection.execute(
        "SELECT id,page_url,text_hash,work_id,edition_id,canonical_reference,section_type,source_order,anchor,language,raw_sha256 FROM passages"
    ):
        passage_id = str(row["id"])
        db_ids.add(passage_id)
        db_section_counts[str(row["section_type"] or "(missing)")] += 1
        db_work_counts[str(row["work_id"] or "(missing)")] += 1
        source = corpus.get(passage_id)
        if source is None:
            missing_in_corpus.append(passage_id)
            continue
        for field, db_value, source_value in (
            ("text_hash", row["text_hash"], source.get("text_sha256")),
            ("page_url", row["page_url"], source.get("url")),
            ("work_id", row["work_id"], source.get("work_id")),
            ("edition_id", row["edition_id"], source.get("edition_id")),
            ("canonical_reference", row["canonical_reference"], source.get("canonical_ref") or source.get("reference")),
            ("section_type", row["section_type"], source.get("section_type")),
            ("source_order", row["source_order"], source.get("source_order")),
            ("anchor", row["anchor"], source.get("anchor")),
            ("language", row["language"], source.get("language")),
            ("raw_sha256", row["raw_sha256"], source.get("raw_sha256")),
        ):
            if db_value != source_value:
                metadata_mismatches[field] += 1
                if field == "text_hash" and len(hash_mismatches) < 1000:
                    hash_mismatches.append({"id": passage_id, "sqlite": db_value, "corpus": source_value})
    connection.close()
    corpus_ids = set(corpus)
    return {
        "sqlite_passage_count": len(db_ids),
        "corpus_passage_count": len(corpus_ids),
        "corpus_only_passage_count": len(corpus_ids - db_ids),
        "sqlite_only_passage_count": len(db_ids - corpus_ids),
        "corpus_only_passage_ids": sorted(corpus_ids - db_ids)[:1000],
        "sqlite_only_passage_ids": sorted(db_ids - corpus_ids)[:1000],
        "passage_hash_mismatch_count": metadata_mismatches.get("text_hash", 0),
        "passage_hash_mismatches": hash_mismatches,
        "metadata_mismatch_counts": dict(sorted(metadata_mismatches.items())),
        "sqlite_section_counts": dict(sorted(db_section_counts.items())),
        "sqlite_work_counts": dict(sorted(db_work_counts.items())),
    }


def _page_reconciliation() -> dict[str, Any]:
    archive_by_url: dict[str, dict[str, Any]] = {}
    duplicate_archive_urls: list[str] = []
    for row in iter_jsonl(ARCHIVE_INDEX_PATH):
        url = str(row.get("url", ""))
        if url in archive_by_url:
            duplicate_archive_urls.append(url)
        archive_by_url[url] = row
    connection = sqlite3.connect(str(SOURCE_DB_PATH))
    connection.row_factory = sqlite3.Row
    store_by_url: dict[str, dict[str, Any]] = {}
    for row in connection.execute("SELECT url,archive_key,raw_sha256,section_count,block_count,source_kind,status FROM pages"):
        store_by_url[str(row["url"])] = dict(row)
    connection.close()
    archive_only = sorted(set(archive_by_url) - set(store_by_url))
    store_only = sorted(set(store_by_url) - set(archive_by_url))
    observed_mismatches: list[dict[str, Any]] = []
    unexpected_mismatches: list[dict[str, Any]] = []
    expected_section_subset_count = 0
    expected_catalog_kind_count = 0
    for url in sorted(set(archive_by_url) & set(store_by_url)):
        archive = archive_by_url[url]
        store = store_by_url[url]
        fields = {
            "archive_key": (archive.get("archive_key"), store.get("archive_key")),
            "raw_sha256": (archive.get("raw_sha256"), store.get("raw_sha256")),
            "section_count": (archive.get("section_count"), store.get("section_count")),
            "block_count": (archive.get("block_count"), store.get("block_count")),
            "source_kind": (archive.get("source_kind"), store.get("source_kind")),
        }
        differences = {key: {"archive": a, "sqlite": b} for key, (a, b) in fields.items() if a != b}
        if differences:
            expected = False
            if set(differences) == {"section_count"}:
                archive_count = int(archive.get("section_count") or 0)
                sqlite_count = int(store.get("section_count") or 0)
                expected = archive_count <= sqlite_count
                if expected:
                    expected_section_subset_count += 1
            elif set(differences) == {"source_kind"}:
                expected = (
                    archive.get("source_kind") == "navigation_or_catalog"
                    and int(archive.get("section_count") or 0) == int(store.get("section_count") or 0)
                )
                if expected:
                    expected_catalog_kind_count += 1
            row_out = {"url": url, "differences": differences, "classification": "expected_archive_subset" if expected else "unexpected"}
            if len(observed_mismatches) < 2000:
                observed_mismatches.append(row_out)
            if not expected and len(unexpected_mismatches) < 1000:
                unexpected_mismatches.append(row_out)
    queue = read_json(QUEUE_PATH, {}) or {}
    queue_items = queue.get("items") or []
    queue_by_url = {str(row.get("url")): row for row in queue_items if row.get("url")}
    archive_extra_queue = sorted(set(archive_by_url) - set(queue_by_url))
    store_extra_queue = sorted(set(store_by_url) - set(queue_by_url))
    extra_details = []
    for url in archive_extra_queue:
        row = archive_by_url[url]
        extra_details.append({
            "url": url,
            "archive_source_kind": row.get("source_kind"),
            "archive_section_count": row.get("section_count"),
            "classification": "catalog_or_navigation_page" if row.get("source_kind") == "navigation_or_catalog" else "unclassified_extra",
        })
    queue_ok = not set(queue_by_url) - set(archive_by_url) and not set(queue_by_url) - set(store_by_url)
    queue_ok = queue_ok and all(item["classification"] == "catalog_or_navigation_page" for item in extra_details)
    return {
        "archive_page_count": len(archive_by_url),
        "sqlite_page_count": len(store_by_url),
        "archive_unique_url_count": len(archive_by_url),
        "sqlite_unique_url_count": len(store_by_url),
        "duplicate_archive_url_count": len(duplicate_archive_urls),
        "duplicate_archive_urls": duplicate_archive_urls[:1000],
        "archive_only_url_count": len(archive_only),
        "sqlite_only_url_count": len(store_only),
        "archive_only_urls": archive_only[:1000],
        "sqlite_only_urls": store_only[:1000],
        "archive_sqlite_observed_difference_count": expected_section_subset_count + expected_catalog_kind_count + len(unexpected_mismatches),
        "archive_sqlite_expected_section_subset_count": expected_section_subset_count,
        "archive_sqlite_expected_catalog_kind_count": expected_catalog_kind_count,
        "archive_sqlite_unexpected_mismatch_count": len(unexpected_mismatches),
        "archive_sqlite_field_mismatches": observed_mismatches,
        "queue_item_count": len(queue_items),
        "queue_completed_source_pages": (queue.get("stats") or {}).get("completed_source_pages"),
        "queue_archive_extra_count": len(archive_extra_queue),
        "queue_store_extra_count": len(store_extra_queue),
        "queue_extra_page_details": extra_details,
        "queue_reconciliation_status": "passed" if queue_ok else "failed",
        "queue_reconciliation_note": (
            "The archive/store include the catalog root page that is not a discovery-queue item; it has no extracted sections."
            if queue_ok and archive_extra_queue else "Queue and source page identities require review."
        ),
    }


def baseline() -> dict[str, Any]:
    started = time.perf_counter()
    audit = storage_manager.audit(include_git=False, hash_duplicates=False)
    audit["phase"] = "source_consolidation"
    audit["authority_decision"] = {
        "operational_source": "data/source_store/source_store.sqlite3",
        "immutable_replay_evidence": "data/source_archive/",
        "versioned_streaming_export": "corpus/passages.jsonl",
        "raw_html": "not retained; extracted archive is sufficient for replay under current policy",
        "deletion_policy": "no canonical source representation deleted during Phase 4",
    }
    audit["elapsed_seconds"] = round(time.perf_counter() - started, 3)
    write_json(REPORTS / "source_storage_audit.json", audit)
    return audit


def reconcile() -> dict[str, Any]:
    started = time.perf_counter()
    corpus, normalized_groups, corpus_summary = _collect_corpus()
    duplicate_path = REPORTS / "source_exact_duplicate_groups.jsonl"
    write_jsonl(
        duplicate_path,
        ({"normalized_text_sha256": digest, "count": len(locations), "locations": locations}
         for digest, locations in sorted(normalized_groups.items()) if len(locations) > 1),
    )
    corpus_summary["exact_normalized_text_duplicate_groups_path"] = "reports/source_exact_duplicate_groups.jsonl"
    sqlite_summary = _sqlite_reconciliation(corpus)
    page_summary = _page_reconciliation()
    archive_verification = source_archive.verify_archive()
    store_verification = source_store.verify(path=SOURCE_DB_PATH)
    manifest = read_json(ARCHIVE_MANIFEST_PATH, {}) or {}
    source_audit = read_json(REPORTS / "source_storage_audit.json", {}) or {}
    source_cache = source_audit.get("source_cache", {})
    parity_passed = (
        sqlite_summary["corpus_only_passage_count"] == 0
        and sqlite_summary["sqlite_only_passage_count"] == 0
        and sqlite_summary["passage_hash_mismatch_count"] == 0
        and page_summary["archive_only_url_count"] == 0
        and page_summary["sqlite_only_url_count"] == 0
        and page_summary["archive_sqlite_unexpected_mismatch_count"] == 0
        and not page_summary["duplicate_archive_urls"]
        and archive_verification.get("status") == "passed"
        and store_verification.get("status") == "passed"
        and page_summary["queue_reconciliation_status"] == "passed"
    )
    result = {
        "schema_version": "source-representation-reconciliation-v1",
        "generated_at": now(),
        "status": "passed" if parity_passed else "failed",
        "authority": {
            "operational": "data/source_store/source_store.sqlite3",
            "evidence_replay": "data/source_archive/",
            "compatibility_export": "corpus/passages.jsonl",
        },
        "corpus": corpus_summary,
        "sqlite_vs_corpus": sqlite_summary,
        "archive_vs_sqlite_pages": page_summary,
        "archive_manifest": {
            "archived_pages": manifest.get("archived_pages"),
            "total_sections": manifest.get("total_sections"),
            "missing_payloads": manifest.get("missing_payloads"),
            "index_sha256": manifest.get("index_sha256"),
        },
        "source_cache_summary": source_cache,
        "archive_verification": archive_verification,
        "source_store_verification": store_verification,
        "reconciliation_notes": [
            "Exact normalized-text duplicates are retained as distinct provenance records; no deduplication was performed.",
            "The complete exact-duplicate group inventory is persisted in reports/source_exact_duplicate_groups.jsonl with source locations.",
            "Raw HTML is not required for extracted replay under source-archive-v1 and was not recreated.",
            "Missing source-cache payload metadata is not treated as lost evidence when the corresponding archive record verifies.",
        ],
        "runtime_seconds": round(time.perf_counter() - started, 3),
    }
    write_json(REPORTS / "source_representation_reconciliation.json", result)
    return result


def coverage() -> dict[str, Any]:
    started = time.perf_counter()
    corpus, _, corpus_summary = _collect_corpus()
    connection = sqlite3.connect(str(SOURCE_DB_PATH))
    connection.row_factory = sqlite3.Row
    pages_by_work: Counter[str] = Counter()
    for row in connection.execute("SELECT work_id FROM pages"):
        pages_by_work[str(row["work_id"] or "(navigation/catalog)")] += 1
    passages_by_work: Counter[str] = Counter()
    sections_by_work: dict[str, Counter[str]] = defaultdict(Counter)
    for row in connection.execute("SELECT work_id,section_type FROM passages"):
        work = str(row["work_id"] or "(missing)")
        passages_by_work[work] += 1
        sections_by_work[work][str(row["section_type"] or "(missing)")] += 1
    connection.close()
    inventory = read_json(INVENTORY_PATH, {}) or {}
    inventory_works = []
    for work in inventory.get("works", []):
        work_id = str(work.get("id"))
        inventory_works.append({
            "work_id": work_id,
            "title": work.get("title"),
            "slug": work.get("slug"),
            "inventory_status": work.get("status"),
            "coverage_status": work.get("coverage_status"),
            "acquired_pages": pages_by_work.get(work_id, 0),
            "acquired_passages": passages_by_work.get(work_id, 0),
            "sections": dict(sorted(sections_by_work.get(work_id, {}).items())),
        })
    acquired_work_ids = set(passages_by_work)
    for work_id in sorted(acquired_work_ids - {row["work_id"] for row in inventory_works}):
        inventory_works.append({
            "work_id": work_id,
            "title": None,
            "slug": None,
            "inventory_status": "not_in_inventory",
            "coverage_status": "acquired",
            "acquired_pages": pages_by_work.get(work_id, 0),
            "acquired_passages": passages_by_work.get(work_id, 0),
            "sections": dict(sorted(sections_by_work.get(work_id, {}).items())),
        })
    required_section_types = ["translation", "purport", "synonyms", "original", "transliteration"]
    section_presence = {
        section_type: {
            "present": corpus_summary["section_counts"].get(section_type, 0) > 0,
            "passage_count": corpus_summary["section_counts"].get(section_type, 0),
            "work_count": sum(section_type in sections for sections in sections_by_work.values()),
        }
        for section_type in required_section_types
    }
    report = {
        "schema_version": "source-coverage-v1",
        "generated_at": now(),
        "status": "complete",
        "coverage_scope": "acquired_sources",
        "warning": "Counts describe acquired local source records, not a claim that every catalog work is available or edition-verified.",
        "totals": {
            "pages": sum(pages_by_work.values()),
            "passages": sum(passages_by_work.values()),
            "works_with_passages": len(acquired_work_ids),
            "works_in_inventory": len(inventory.get("works", [])),
            "chapters_or_hierarchy_nodes": sum(corpus_summary["hierarchy_counts_by_work"].values()),
            "distinct_canonical_references": sum(corpus_summary["canonical_reference_counts_by_work"].values()),
            "verse_like_reference_records": sum(corpus_summary["verse_like_reference_counts_by_work"].values()),
        },
        "section_presence": section_presence,
        "section_counts": corpus_summary["section_counts"],
        "source_kind_counts": corpus_summary["source_kind_counts"],
        "works": sorted(inventory_works, key=lambda row: (row["work_id"] or "")),
        "runtime_seconds": round(time.perf_counter() - started, 3),
    }
    write_json(REPORTS / "source_coverage.json", report)
    return report


def _artifact(path: Path) -> dict[str, Any]:
    return {
        "path": str(path.relative_to(ROOT)).replace("\\", "/"),
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }


def freeze(reconciliation: dict[str, Any], coverage_report: dict[str, Any], catalog_report: dict[str, Any] | None = None) -> dict[str, Any]:
    if reconciliation.get("status") != "passed":
        raise RuntimeError("refusing to freeze a failed source reconciliation")
    artifacts = [
        CORPUS_PATH,
        HIERARCHY_PATH,
        INVENTORY_PATH,
        QUEUE_PATH,
        ARCHIVE_INDEX_PATH,
        ARCHIVE_MANIFEST_PATH,
        SOURCE_DB_PATH,
        REPORTS / "source_storage_audit.json",
        REPORTS / "source_representation_reconciliation.json",
        REPORTS / "source_coverage.json",
        REPORTS / "source_exact_duplicate_groups.jsonl",
        REPORTS / "source_store_rebuild.json",
    ]
    if (REPORTS / "storage_catalog.json").exists():
        artifacts.append(REPORTS / "storage_catalog.json")
    artifact_rows = [_artifact(path) for path in artifacts if path.exists()]
    manifest = {
        "schema_version": "source-freeze-manifest-v1",
        "generated_at": now(),
        "freeze_status": "frozen",
        "authority": {
            "operational_source": "data/source_store/source_store.sqlite3",
            "immutable_evidence": "data/source_archive/",
            "compatibility_export": "corpus/passages.jsonl",
        },
        "source_counts": {
            "pages": reconciliation["archive_vs_sqlite_pages"]["sqlite_page_count"],
            "passages": reconciliation["sqlite_vs_corpus"]["sqlite_passage_count"],
            "unique_passage_ids": reconciliation["corpus"]["unique_passage_ids"],
            "archive_sections": (reconciliation.get("archive_manifest") or {}).get("total_sections"),
        },
        "reconciliation_status": reconciliation.get("status"),
        "coverage_status": coverage_report.get("status"),
        "catalog": catalog_report,
        "artifacts": artifact_rows,
        "deletion_policy": "No canonical source representation was deleted during this freeze.",
        "semantic_processing": "not run",
    }
    freeze_path = REPORTS / "source_freeze_manifest.json"
    write_json(freeze_path, manifest)
    manifest_sha = sha256_file(freeze_path)
    checkpoint = read_json(CHECKPOINT_PATH, {}) or {}
    checkpoint.update({
        "freeze_status": "frozen",
        "freeze_manifest": "reports/source_freeze_manifest.json",
        "freeze_manifest_sha256": manifest_sha,
        "source_authority": "data/source_store/source_store.sqlite3",
        "source_evidence_layer": "data/source_archive/",
        "source_export": "corpus/passages.jsonl",
        "source_reconciliation_report": "reports/source_representation_reconciliation.json",
        "source_coverage_report": "reports/source_coverage.json",
        "acquired_source_page_count": reconciliation["archive_vs_sqlite_pages"].get("queue_item_count"),
        "archived_page_count": reconciliation["archive_vs_sqlite_pages"].get("archive_page_count"),
        "operational_page_count": reconciliation["archive_vs_sqlite_pages"].get("sqlite_page_count"),
        "catalog_navigation_page_count": reconciliation["archive_vs_sqlite_pages"].get("queue_archive_extra_count"),
        "frozen_at": now(),
    })
    write_json(CHECKPOINT_PATH, checkpoint)
    return {
        "schema_version": "source-freeze-result-v1",
        "status": "frozen",
        "manifest_path": "reports/source_freeze_manifest.json",
        "manifest_sha256": manifest_sha,
        "checkpoint_path": "corpus/source_checkpoint.json",
        "checkpoint_freeze_manifest_sha256": read_json(CHECKPOINT_PATH, {}).get("freeze_manifest_sha256"),
        "artifact_count": len(artifact_rows),
    }


def run_all(*, skip_catalog: bool = False) -> dict[str, Any]:
    baseline_report = baseline()
    reconciliation = reconcile()
    coverage_report = coverage()
    catalog_report = None
    catalog_verification = None
    if not skip_catalog:
        catalog_report = storage_catalog.build(hash_mode="authoritative")
        catalog_verification = storage_catalog.verify()
        if catalog_verification.get("status") != "passed":
            raise RuntimeError(f"storage catalog verification failed: {catalog_verification}")
    freeze_result = freeze(reconciliation, coverage_report, catalog_report)
    result = {
        "status": "complete",
        "baseline": {
            "bytes": (baseline_report.get("totals") or {}).get("bytes"),
            "files": (baseline_report.get("totals") or {}).get("files"),
            "source_cache": baseline_report.get("source_cache"),
        },
        "reconciliation_status": reconciliation.get("status"),
        "coverage_status": coverage_report.get("status"),
        "storage_catalog": {"build": catalog_report, "verification": catalog_verification},
        "freeze": freeze_result,
    }
    write_json(REPORTS / "source_consolidation_result.json", result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("baseline", "reconcile", "coverage", "freeze", "all"))
    parser.add_argument("--skip-catalog", action="store_true")
    args = parser.parse_args()
    if args.command == "baseline":
        result = baseline()
    elif args.command == "reconcile":
        result = reconcile()
    elif args.command == "coverage":
        result = coverage()
    elif args.command == "freeze":
        result = freeze(
            read_json(REPORTS / "source_representation_reconciliation.json", {}) or {},
            read_json(REPORTS / "source_coverage.json", {}) or {},
            read_json(REPORTS / "storage_catalog.json", None),
        )
    else:
        result = run_all(skip_catalog=args.skip_catalog)
    print(json.dumps({
        "status": result.get("status"),
        "reconciliation_status": result.get("reconciliation_status", result.get("status")),
        "passages": ((result.get("freeze") or {}).get("artifact_count") if args.command == "all" else None),
        "manifest": (result.get("freeze") or {}).get("manifest_path"),
    }, ensure_ascii=True))


if __name__ == "__main__":
    main()
