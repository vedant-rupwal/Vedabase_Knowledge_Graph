"""Phase 5 entry gate: verify the retained Phase 4 evidence.

The audit is read-only with respect to source and semantic artifacts.  It
creates only its own report.  In particular, the old normalized graph SQLite
candidate is not treated as current evidence when the database is absent or
its recorded source hashes predate the frozen source checkpoint.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sqlite3
import time
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

import chatgpt_lifecycle
import source_archive
import source_store
import storage_catalog
import storage_manager


ROOT = Path(__file__).resolve().parent
SOURCE_DB = ROOT / "data" / "source_store" / "source_store.sqlite3"
CORPUS = ROOT / "corpus" / "passages.jsonl"
FREEZE = ROOT / "reports" / "source_freeze_manifest.json"
CHECKPOINT = ROOT / "corpus" / "source_checkpoint.json"
REPORT = ROOT / "reports" / "phase5_phase4_acceptance.json"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def _iter_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    if not path.exists():
        return
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSON at {path}:{number}: {exc}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"non-object JSON at {path}:{number}")
            yield row


def _write_json(payload: dict[str, Any]) -> None:
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    temporary = REPORT.with_name(REPORT.name + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(REPORT)


def _source_hash_index() -> dict[str, str]:
    connection = sqlite3.connect(str(SOURCE_DB))
    try:
        return {str(row[0]): str(row[1]) for row in connection.execute("SELECT id,text_hash FROM passages")}
    finally:
        connection.close()


def _projection(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row.get("id"),
        "url": row.get("url") or row.get("page_url"),
        "content": row.get("content", ""),
        "text_sha256": row.get("text_sha256") or row.get("text_hash"),
        "work_id": row.get("work_id"),
        "edition_id": row.get("edition_id"),
        "reference": row.get("canonical_ref") or row.get("reference") or row.get("canonical_reference"),
        "section_type": row.get("section_type"),
        "source_order": row.get("source_order"),
        "anchor": row.get("anchor"),
        "language": row.get("language"),
        "raw_sha256": row.get("raw_sha256"),
    }


def _ordered_rows_digest(rows: Iterable[dict[str, Any]]) -> tuple[int, str, str | None, str | None]:
    digest = hashlib.sha256()
    count = 0
    first = last = None
    for row in rows:
        projection = _projection(row)
        if first is None:
            first = str(projection.get("id"))
        last = str(projection.get("id"))
        digest.update(_canonical(projection))
        count += 1
    return count, digest.hexdigest(), first, last


def ordered_row_reconstruction() -> dict[str, Any]:
    """Compare ordered canonical source projections with SQLite reconstruction."""
    canonical_rows = sorted((_projection(row) for row in _iter_jsonl(CORPUS)), key=lambda row: str(row.get("id")))
    canonical_count, canonical_digest, canonical_first, canonical_last = _ordered_rows_digest(canonical_rows)
    connection = sqlite3.connect(str(SOURCE_DB))
    connection.row_factory = sqlite3.Row
    reconstructed = []
    for row in connection.execute(
        """SELECT p.id,p.page_url,p.text_hash,p.work_id,p.edition_id,p.canonical_reference,
                  p.section_type,p.source_order,p.anchor,p.language,p.raw_sha256,t.content
             FROM passages p JOIN texts t ON t.text_hash=p.text_hash ORDER BY p.id"""
    ):
        reconstructed.append(dict(row))
    connection.close()
    sqlite_count, sqlite_digest, sqlite_first, sqlite_last = _ordered_rows_digest(reconstructed)
    return {
        "status": "passed" if (canonical_count, canonical_digest, canonical_first, canonical_last) ==
        (sqlite_count, sqlite_digest, sqlite_first, sqlite_last) else "failed",
        "order": "id_ascending",
        "canonical": {"count": canonical_count, "digest": canonical_digest, "first_id": canonical_first, "last_id": canonical_last},
        "sqlite_reconstructed": {"count": sqlite_count, "digest": sqlite_digest, "first_id": sqlite_first, "last_id": sqlite_last},
    }


def cache_metadata_audit() -> dict[str, Any]:
    source_audit_path = ROOT / "reports" / "source_storage_audit.json"
    source_audit = json.loads(source_audit_path.read_text(encoding="utf-8")) if source_audit_path.exists() else {}
    summary = source_audit.get("source_cache", {})
    archive_manifest_path = ROOT / "data" / "source_archive" / "manifest.json"
    archive_manifest = json.loads(archive_manifest_path.read_text(encoding="utf-8")) if archive_manifest_path.exists() else {}
    entries = source_audit.get("source_cache_entries", [])
    missing = [row for row in entries if row.get("storage_format") == "missing"]
    archive_backed = 0
    missing_archive_paths = []
    for row in missing:
        archive_path = row.get("archive_path")
        if archive_path and (ROOT / archive_path).exists():
            archive_backed += 1
        else:
            missing_archive_paths.append({"url": row.get("url"), "archive_path": archive_path})
    status = "passed" if not missing_archive_paths and not archive_manifest.get("missing_payloads") else "failed"
    return {
        "status": status,
        "metadata_files": summary.get("metadata_files"),
        "metadata_missing_payload_count": summary.get("missing_payloads", len(missing)),
        "missing_metadata_entries_with_archive_replay": archive_backed,
        "missing_metadata_entries_without_archive_replay": len(missing_archive_paths),
        "archive_manifest_missing_payloads": archive_manifest.get("missing_payloads", []),
        "archive_hash_matches": summary.get("archive_hash_matches"),
        "archive_pages": summary.get("archive_pages"),
        "raw_html_bytes": summary.get("raw_html_bytes"),
        "unmatched_metadata_pages": summary.get("unmatched_metadata_pages"),
        "exceptions": missing_archive_paths[:100],
        "interpretation": "Missing raw-cache payload metadata is accepted only when extracted archive replay exists; no source text is lost under source-archive-v1.",
    }


def _manifest_hash_checks() -> dict[str, Any]:
    manifest = json.loads((ROOT / "graph" / "manifest.json").read_text(encoding="utf-8")) if (ROOT / "graph" / "manifest.json").exists() else {}
    mapping = {
        "passages_sha256": ROOT / "corpus" / "passages.jsonl",
        "inventory_sha256": ROOT / "inventory.json",
        "accepted_registry_sha256": ROOT / "registry" / "accepted.jsonl",
        "accepted_relationships_sha256": ROOT / "graph" / "review" / "accepted_relationships.jsonl",
        "disambiguation_sha256": ROOT / "graph" / "review" / "disambiguated_mentions.jsonl",
        "extraction_cache_sha256": ROOT / "cache" / "extraction" / "entity_mentions.jsonl",
        "relationship_review_sha256": ROOT / "graph" / "review" / "relationship_review_decisions.jsonl",
        "semantic_relationships_sha256": ROOT / "graph" / "candidates" / "semantic_relationships.jsonl",
        "semantic_production_entities_sha256": ROOT / "graph" / "candidates" / "semantic_production_entities.jsonl",
        "semantic_production_relationships_sha256": ROOT / "graph" / "candidates" / "semantic_production_relationships.jsonl",
        "in_agent_entities_sha256": ROOT / "graph" / "candidates" / "in_agent_semantic_entities.jsonl",
        "in_agent_relationships_sha256": ROOT / "graph" / "candidates" / "in_agent_semantic_relationships.jsonl",
        "in_agent_events_sha256": ROOT / "graph" / "candidates" / "in_agent_semantic_events.jsonl",
        "open_world_entities_sha256": ROOT / "graph" / "candidates" / "open_world_entities.jsonl",
        "open_world_relationships_sha256": ROOT / "graph" / "candidates" / "open_world_relationships.jsonl",
        "groq_model_relationships_sha256": ROOT / "graph" / "candidates" / "groq_semantic_relationships.jsonl",
        "groq_model_entities_sha256": ROOT / "graph" / "candidates" / "groq_semantic_entities.jsonl",
        "groq_model_events_sha256": ROOT / "graph" / "candidates" / "groq_semantic_events.jsonl",
    }
    rows = []
    for key, path in mapping.items():
        expected = manifest.get(key)
        actual = _sha256(path) if path.exists() else None
        if expected is None and actual is None:
            state = "not_applicable"
        elif expected == actual:
            state = "match"
        elif key == "passages_sha256":
            state = "stale_published_graph_source_snapshot"
        else:
            state = "mismatch"
        rows.append({"manifest_key": key, "path": str(path.relative_to(ROOT)).replace("\\", "/"), "expected": expected, "actual": actual, "status": state})
    mismatches = [row for row in rows if row["status"] == "mismatch"]
    stale = [row for row in rows if row["status"] == "stale_published_graph_source_snapshot"]
    return {
        "status": "passed" if not mismatches else "failed",
        "graph_manifest_present": bool(manifest),
        "checks": rows,
        "mismatch_count": len(mismatches),
        "stale_source_snapshot_count": len(stale),
        "stale_source_snapshot": stale,
        "note": "The published graph manifest predates the frozen source expansion; Phase 5 does not rebuild that graph. Non-source semantic artifact hashes must still match.",
    }


def _jsonl_integrity(paths: list[Path], source_hashes: dict[str, str]) -> dict[str, Any]:
    rows_checked = 0
    malformed = []
    duplicate_ids = 0
    candidate_violations = 0
    evidence_checked = 0
    evidence_missing = 0
    evidence_hash_mismatch = 0
    seen: set[str] = set()
    for path in paths:
        if not path.exists():
            continue
        opener = gzip.open if path.suffix == ".gz" else open
        try:
            with opener(path, "rt", encoding="utf-8") as handle:
                for number, line in enumerate(handle, 1):
                    if not line.strip():
                        continue
                    try:
                        row = json.loads(line)
                    except json.JSONDecodeError as exc:
                        malformed.append({"path": str(path.relative_to(ROOT)), "line": number, "error": str(exc)})
                        continue
                    rows_checked += 1
                    if row.get("id"):
                        key = f"{path}:{row['id']}"
                        if key in seen:
                            duplicate_ids += 1
                        seen.add(key)
                    if row.get("candidate_only") is False or row.get("promotion_authorized") is True:
                        candidate_violations += 1
                    evidence_items = []
                    if isinstance(row.get("evidence"), dict):
                        evidence_items.append(row["evidence"])
                    for field in ("entities", "relationships", "events"):
                        for item in row.get(field, []) if isinstance(row.get(field), list) else []:
                            if isinstance(item, dict) and isinstance(item.get("evidence"), dict):
                                evidence_items.append(item["evidence"])
                            elif isinstance(item, dict) and (item.get("evidence_span") is not None or item.get("evidence_quote") is not None):
                                evidence_items.append({"passage_id": row.get("passage_id") or row.get("source_passage_id"), "text_sha256": row.get("source_hash"), "span": item.get("evidence_span"), "quote": item.get("evidence_quote")})
                    for evidence in evidence_items:
                        evidence_checked += 1
                        passage_id = evidence.get("passage_id")
                        span = evidence.get("span")
                        quote = evidence.get("quote")
                        if not passage_id or not isinstance(span, list) or len(span) != 2 or not isinstance(quote, str):
                            evidence_missing += 1
                        expected = evidence.get("text_sha256")
                        if expected and source_hashes.get(str(passage_id)) and expected != source_hashes.get(str(passage_id)):
                            evidence_hash_mismatch += 1
        except OSError as exc:
            malformed.append({"path": str(path.relative_to(ROOT)), "error": str(exc)})
    return {
        "status": "passed" if not malformed and candidate_violations == 0 and evidence_hash_mismatch == 0 else "failed",
        "files_checked": len(paths),
        "rows_checked": rows_checked,
        "malformed_count": len(malformed),
        "malformed": malformed[:100],
        "duplicate_id_count_within_file": duplicate_ids,
        "candidate_only_violations": candidate_violations,
        "evidence_records_checked": evidence_checked,
        "evidence_records_missing_locator": evidence_missing,
        "evidence_source_hash_mismatch": evidence_hash_mismatch,
    }


def _semantic_artifact_integrity(source_hashes: dict[str, str]) -> dict[str, Any]:
    candidate_paths = sorted((ROOT / "graph" / "candidates").glob("*.jsonl"))
    review_paths = [
        ROOT / "graph" / "review" / "accepted_relationships.jsonl",
        ROOT / "graph" / "review" / "relationship_review_decisions.jsonl",
        ROOT / "graph" / "review" / "unresolved_mentions.jsonl",
    ]
    task_paths = [ROOT / "cache" / "task_exchange" / "results.jsonl", ROOT / "cache" / "groq" / "task_ledger.jsonl"]
    paths = [path for path in candidate_paths + review_paths + task_paths if path.exists()]
    integrity = _jsonl_integrity(paths, source_hashes)
    lifecycle = json.loads((ROOT / "reports" / "chatgpt_lifecycle_receipts.json").read_text(encoding="utf-8")) if (ROOT / "reports" / "chatgpt_lifecycle_receipts.json").exists() else {}
    integrity["chatgpt_receipt_state_counts"] = lifecycle.get("state_counts", {})
    integrity["chatgpt_candidate_only_violations"] = lifecycle.get("candidate_only_violations")
    integrity["preserved_raw_artifacts"] = [str(path.relative_to(ROOT)).replace("\\", "/") for path in paths]
    return integrity


def _chatgpt_reconciliation(source_hashes: dict[str, str]) -> dict[str, Any]:
    pairs = chatgpt_lifecycle._batch_pairs(include_archived=True)
    batches = []
    total = 0
    task_ids: set[str] = set()
    duplicate_task_ids = 0
    missing_passages = 0
    hash_mismatches = 0
    candidate_violations = 0
    status_counts: Counter[str] = Counter()
    for pair in pairs:
        manifest_rows = list(chatgpt_lifecycle._rows(Path(pair["manifest"])))
        reading_rows = list(chatgpt_lifecycle._rows(Path(pair["readings"])))
        manifest_ids = {row.get("task_id") or row.get("id") for row in manifest_rows}
        reading_ids = {row.get("task_id") or row.get("id") for row in reading_rows}
        manifest_hashes = {row.get("task_id") or row.get("id"): row.get("source_hash") for row in manifest_rows}
        batch_mismatch = 0
        batch_missing = 0
        for row in reading_rows:
            total += 1
            task_id = row.get("task_id") or row.get("id")
            if task_id in task_ids:
                duplicate_task_ids += 1
            if task_id:
                task_ids.add(task_id)
            passage_id = str(row.get("passage_id") or "")
            source_hash = row.get("source_hash")
            status_counts[str(row.get("execution_status") or "missing")] += 1
            if passage_id not in source_hashes:
                missing_passages += 1
                batch_missing += 1
            elif source_hash != source_hashes[passage_id]:
                hash_mismatches += 1
                batch_mismatch += 1
            if row.get("candidate_only") is False or row.get("promotion_authorized") is True:
                candidate_violations += 1
        batches.append({
            "batch": pair.get("batch"),
            "manifest_rows": len(manifest_rows),
            "reading_rows": len(reading_rows),
            "identity_complete": manifest_ids == reading_ids,
            "source_hash_mismatches": batch_mismatch,
            "missing_passages": batch_missing,
            "archived": bool(pair.get("archived")),
        })
    status = "passed" if len(batches) == 38 and total == 18777 and not missing_passages and not hash_mismatches and not duplicate_task_ids and not candidate_violations and all(row["identity_complete"] for row in batches) else "failed"
    return {
        "status": status,
        "batch_count": len(batches),
        "expected_batch_range": [6, 43],
        "reading_rows": total,
        "distinct_task_ids": len(task_ids),
        "duplicate_task_id_count": duplicate_task_ids,
        "missing_passage_count": missing_passages,
        "source_hash_mismatch_count": hash_mismatches,
        "candidate_only_violations": candidate_violations,
        "execution_status_counts": dict(status_counts),
        "batches": batches,
    }


def _other_provider_summary(source_hashes: dict[str, str]) -> dict[str, Any]:
    paths = {
        "task_exchange_results": ROOT / "cache" / "task_exchange" / "results.jsonl",
        "groq_extractions": ROOT / "graph" / "candidates" / "groq_semantic_extractions.jsonl",
        "in_agent_entities": ROOT / "graph" / "candidates" / "in_agent_semantic_entities.jsonl",
        "in_agent_relationships": ROOT / "graph" / "candidates" / "in_agent_semantic_relationships.jsonl",
        "in_agent_events": ROOT / "graph" / "candidates" / "in_agent_semantic_events.jsonl",
    }
    summary = {}
    for name, path in paths.items():
        rows = 0
        missing = 0
        mismatches = 0
        statuses: Counter[str] = Counter()
        for row in _iter_jsonl(path):
            rows += 1
            statuses[str(row.get("execution_status") or row.get("status") or "missing")] += 1
            passage_id = str(row.get("passage_id") or row.get("source_passage_id") or "")
            source_hash = row.get("source_hash") or row.get("source_text_sha256")
            if passage_id and passage_id not in source_hashes:
                missing += 1
            if passage_id and source_hash and passage_id in source_hashes and source_hash != source_hashes[passage_id]:
                mismatches += 1
        summary[name] = {"rows": rows, "missing_passages": missing, "source_hash_mismatches": mismatches, "status_counts": dict(statuses)}
    return summary


def run() -> dict[str, Any]:
    started = time.perf_counter()
    freeze = json.loads(FREEZE.read_text(encoding="utf-8")) if FREEZE.exists() else {}
    checkpoint = json.loads(CHECKPOINT.read_text(encoding="utf-8")) if CHECKPOINT.exists() else {}
    freeze_hash = _sha256(FREEZE) if FREEZE.exists() else None
    source_artifact = next((row for row in freeze.get("artifacts", []) if row.get("path") == "data/source_store/source_store.sqlite3"), {})
    source_db_hash = _sha256(SOURCE_DB) if SOURCE_DB.exists() else None
    source_hashes = _source_hash_index()
    restoration = storage_manager.restoration_verification()
    ordered = ordered_row_reconstruction()
    cache = cache_metadata_audit()
    artifact_hashes = _manifest_hash_checks()
    semantic_integrity = _semantic_artifact_integrity(source_hashes)
    chatgpt = _chatgpt_reconciliation(source_hashes)
    other = _other_provider_summary(source_hashes)
    checks = {
        "frozen_checkpoint": bool(freeze.get("freeze_status") == "frozen" and checkpoint.get("freeze_manifest_sha256") == freeze_hash),
        "source_store_hash_matches_freeze": bool(source_db_hash and source_db_hash == source_artifact.get("sha256")),
        "restoration_testing": restoration.get("status") == "passed",
        "ordered_row_reconstruction_parity": ordered.get("status") == "passed",
        "cache_metadata_exceptions": cache.get("status") == "passed",
        "semantic_artifact_integrity": semantic_integrity.get("status") == "passed",
        "chatgpt_batches_6_43_reconciliation": chatgpt.get("status") == "passed",
        "catalog_verification": storage_catalog.verify().get("status") == "passed",
    }
    result = {
        "schema_version": "phase5-phase4-acceptance-v1",
        "generated_at": time.time(),
        "status": "passed" if all(checks.values()) else "failed",
        "checks": checks,
        "frozen_checkpoint": {
            "manifest_sha256": freeze_hash,
            "checkpoint_ref": checkpoint.get("freeze_manifest_sha256"),
            "source_db_sha256": source_db_hash,
            "source_db_artifact_sha256": source_artifact.get("sha256"),
            "passages": freeze.get("source_counts", {}).get("passages"),
            "pages": freeze.get("source_counts", {}).get("pages"),
        },
        "restoration": restoration,
        "ordered_row_reconstruction": ordered,
        "cache_metadata": cache,
        "semantic_artifact_integrity": semantic_integrity,
        "chatgpt_batches_6_43": chatgpt,
        "other_provider_artifacts": other,
        "normalized_store_historical_status": {
            "status": "stale_or_absent",
            "report": "reports/normalized_store_verification.json",
            "reason": "The former normalized graph candidate was built against a pre-freeze corpus and its database is not present; current ordered source parity is independently verified against the authoritative source SQLite.",
        },
        "runtime_seconds": round(time.perf_counter() - started, 3),
    }
    _write_json(result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("audit",))
    args = parser.parse_args()
    result = run()
    print(json.dumps({"status": result["status"], "checks": result["checks"], "runtime_seconds": result["runtime_seconds"]}, ensure_ascii=True))


if __name__ == "__main__":
    main()
