"""SQLite-backed deduplication of the registry evidence ledger.

The raw ``registry/evidence.jsonl`` ledger is retained unchanged for audit.  A
canonical one-row-per-evidence-ID view is written for routine candidate and
promotion operations, with all extraction methods preserved on the merged row.
This module never reads the corpus and is safe to rerun for the same source
hashes.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import time
from pathlib import Path

from registry_expansion import REGISTRY_FILES, _file_fingerprint, _iter_jsonl, refresh_registry_manifest, write_json


ROOT = Path(__file__).resolve().parent
CACHE_DIR = ROOT / "cache"
DB_PATH = CACHE_DIR / "evidence_dedup.sqlite3"
CHECKPOINT_PATH = ROOT / "registry" / "evidence_dedup_checkpoint.json"
REPORT_PATH = ROOT / "reports" / "evidence_deduplication.json"
VERSION = "evidence-dedup-v1-sqlite"


def _write_jsonl_stream(path: Path, rows) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    import hashlib

    digest = hashlib.sha256()
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            line = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
            handle.write(line)
            digest.update(line.encode("utf-8"))
    os.replace(temporary, path)
    return digest.hexdigest()


def _canonical_without_method(row: dict) -> str:
    value = dict(row)
    value.pop("method", None)
    value.pop("extraction_methods", None)
    value.pop("evidence_dedup_version", None)
    value.pop("evidence_source_record_count", None)
    value.pop("raw_only", None)
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _full_signature(row: dict) -> str:
    return json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _connect_temp(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    connection = sqlite3.connect(str(path))
    connection.execute("PRAGMA journal_mode=OFF")
    connection.execute("PRAGMA synchronous=OFF")
    connection.execute("""
        CREATE TABLE evidence (
            evidence_id TEXT PRIMARY KEY,
            payload TEXT NOT NULL,
            candidate_id TEXT NOT NULL,
            first_method TEXT,
            methods_json TEXT NOT NULL,
            duplicate_rows INTEGER NOT NULL DEFAULT 0,
            exact_duplicate_rows INTEGER NOT NULL DEFAULT 0,
            method_variant_rows INTEGER NOT NULL DEFAULT 0,
            conflict_rows INTEGER NOT NULL DEFAULT 0,
            raw_only INTEGER NOT NULL,
            first_sequence INTEGER NOT NULL
        )
    """)
    connection.execute("""
        CREATE TABLE variants (
            evidence_id TEXT NOT NULL,
            sequence INTEGER NOT NULL,
            payload TEXT NOT NULL,
            method TEXT,
            PRIMARY KEY (evidence_id, sequence)
        )
    """)
    connection.commit()
    return connection


def _same_except_method(first: dict, current: dict) -> bool:
    a = dict(first)
    b = dict(current)
    a.pop("method", None)
    b.pop("method", None)
    return _full_signature(a) == _full_signature(b)


def _output_rows(connection: sqlite3.Connection):
    query = ("SELECT evidence_id,payload,candidate_id,first_method,methods_json,"
             "duplicate_rows,exact_duplicate_rows,method_variant_rows,conflict_rows,raw_only "
             "FROM evidence ORDER BY first_sequence")
    for row in connection.execute(query):
        (evidence_id, payload, candidate_id, first_method, methods_json,
         duplicate_rows, exact_duplicate_rows, method_variant_rows,
         conflict_rows, raw_only) = row
        value = json.loads(payload)
        methods = json.loads(methods_json)
        value["method"] = first_method
        value["extraction_methods"] = methods
        value["evidence_dedup_version"] = VERSION
        value["evidence_source_record_count"] = duplicate_rows + 1
        value["raw_only"] = bool(raw_only)
        if len(methods) > 1:
            value["method_provenance"] = methods
        if conflict_rows:
            value["dedup_conflict_status"] = "review_required"
            value["dedup_conflict_variant_count"] = conflict_rows
        yield value


def _checkpoint_matches(source_sha: str, candidate_sha: str) -> bool:
    if not CHECKPOINT_PATH.exists():
        return False
    try:
        checkpoint = json.loads(CHECKPOINT_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if checkpoint.get("source_evidence_sha256") != source_sha or checkpoint.get("candidate_registry_sha256") != candidate_sha:
        return False
    for key in ("evidence_deduplicated", "evidence_normalized", "evidence_raw_only", "evidence_conflicts"):
        path = REGISTRY_FILES[key]
        if not path.exists() or _file_fingerprint(path) != checkpoint.get("outputs", {}).get(key):
            return False
    return True


def deduplicate(force: bool = False) -> dict:
    started = time.perf_counter()
    source_path = REGISTRY_FILES["evidence"]
    source_sha = _file_fingerprint(source_path)
    candidate_sha = _file_fingerprint(REGISTRY_FILES["candidates"])
    if not source_path.exists():
        raise FileNotFoundError(source_path)
    if not force and source_sha and candidate_sha and _checkpoint_matches(source_sha, candidate_sha):
        report = json.loads(REPORT_PATH.read_text(encoding="utf-8")) if REPORT_PATH.exists() else {
            "status": "deduplication_reused"
        }
        report["status"] = "deduplication_reused"
        report["runtime_seconds"] = round(time.perf_counter() - started, 3)
        return report

    candidate_ids = {row.get("id") for row in _iter_jsonl(REGISTRY_FILES["candidates"])}
    candidate_ids.update(row.get("id") for row in _iter_jsonl(REGISTRY_FILES["accepted"]))
    temporary_db = DB_PATH.with_name(DB_PATH.name + ".tmp")
    connection = _connect_temp(temporary_db)
    input_rows = 0
    raw_only_rows = 0
    normalized_rows = 0
    exact_duplicate_rows = 0
    method_variant_rows = 0
    conflicting_rows = 0
    sequence = 0
    try:
        for row in _iter_jsonl(source_path):
            sequence += 1
            input_rows += 1
            evidence_id = row.get("id")
            if not evidence_id:
                raise ValueError(f"Evidence row {sequence} has no stable id")
            candidate_id = row.get("candidate_id") or ""
            raw_only = int(candidate_id not in candidate_ids)
            raw_only_rows += raw_only
            normalized_rows += 1 - raw_only
            method = row.get("method") or row.get("extraction_method") or "unknown"
            canonical = _canonical_without_method(row)
            full = _full_signature(row)
            existing = connection.execute(
                "SELECT payload,first_method,methods_json,duplicate_rows,exact_duplicate_rows,method_variant_rows,conflict_rows FROM evidence WHERE evidence_id=?",
                (evidence_id,)).fetchone()
            if existing is None:
                connection.execute(
                    "INSERT INTO evidence(evidence_id,payload,candidate_id,first_method,methods_json,raw_only,first_sequence) VALUES(?,?,?,?,?,?,?)",
                    (evidence_id, canonical, candidate_id, method, json.dumps([method], ensure_ascii=False), raw_only, sequence))
            else:
                payload, first_method, methods_json, duplicate_count, exact_count, variant_count, conflict_count = existing
                methods = json.loads(methods_json)
                if method not in methods:
                    methods.append(method)
                first_record = json.loads(payload)
                first_record["method"] = first_method
                exact = _full_signature(first_record) == full
                same_except = _same_except_method(json.loads(payload), row)
                if exact:
                    exact_count += 1
                    exact_duplicate_rows += 1
                elif same_except:
                    variant_count += 1
                    method_variant_rows += 1
                else:
                    conflict_count += 1
                    conflicting_rows += 1
                    connection.execute("INSERT OR REPLACE INTO variants(evidence_id,sequence,payload,method) VALUES(?,?,?,?)",
                                       (evidence_id, sequence, full, method))
                connection.execute(
                    "UPDATE evidence SET methods_json=?,duplicate_rows=?,exact_duplicate_rows=?,method_variant_rows=?,conflict_rows=? WHERE evidence_id=?",
                    (json.dumps(methods, ensure_ascii=False), duplicate_count + 1, exact_count, variant_count, conflict_count, evidence_id))
            if sequence % 5000 == 0:
                connection.commit()
        connection.commit()
        unique_ids = connection.execute("SELECT COUNT(*) FROM evidence").fetchone()[0]
        duplicate_rows = input_rows - unique_ids
        unique_normalized = connection.execute("SELECT COUNT(*) FROM evidence WHERE raw_only=0").fetchone()[0]
        unique_raw_only = connection.execute("SELECT COUNT(*) FROM evidence WHERE raw_only=1").fetchone()[0]
        dedup_sha = _write_jsonl_stream(REGISTRY_FILES["evidence_deduplicated"], _output_rows(connection))
        normalized_sha = _write_jsonl_stream(REGISTRY_FILES["evidence_normalized"],
                                             (row for row in _output_rows(connection) if not row.get("raw_only")))
        raw_only_sha = _write_jsonl_stream(REGISTRY_FILES["evidence_raw_only"],
                                           (row for row in _output_rows(connection) if row.get("raw_only")))
        conflict_records = []
        for evidence_id, sequence_no, payload, method in connection.execute(
                "SELECT evidence_id,sequence,payload,method FROM variants ORDER BY evidence_id,sequence"):
            conflict_records.append({"evidence_id": evidence_id, "sequence": sequence_no,
                                     "method": method, "record": json.loads(payload),
                                     "status": "review_required_distinct_duplicate_payload"})
        conflict_sha = _write_jsonl_stream(REGISTRY_FILES["evidence_conflicts"], iter(conflict_records))
    finally:
        connection.close()
        os.replace(temporary_db, DB_PATH)

    report = {
        "version": VERSION,
        "status": "evidence_deduplication_complete",
        "source_path": str(source_path.relative_to(ROOT)),
        "source_evidence_sha256": source_sha,
        "candidate_registry_sha256": candidate_sha,
        "input_records": input_rows,
        "unique_evidence_ids": unique_ids,
        "duplicate_records": duplicate_rows,
        "exact_duplicate_records": exact_duplicate_rows,
        "duplicate_id_records_differing_only_method": method_variant_rows,
        "conflicting_duplicate_records": conflicting_rows,
        "normalized_input_records": normalized_rows,
        "raw_only_input_records": raw_only_rows,
        "unique_normalized_evidence_ids": unique_normalized,
        "unique_raw_only_evidence_ids": unique_raw_only,
        "outputs": {
            "evidence_deduplicated": dedup_sha,
            "evidence_normalized": normalized_sha,
            "evidence_raw_only": raw_only_sha,
            "evidence_conflicts": conflict_sha,
        },
        "sqlite_path": str(DB_PATH.relative_to(ROOT)),
        "idempotent_unique_constraint": "sqlite evidence.evidence_id PRIMARY KEY",
        "distinct_evidence_span_loss": 0 if conflicting_rows == 0 else None,
        "runtime_seconds": round(time.perf_counter() - started, 3),
        "notes": [
            "The raw evidence ledger remains unchanged for audit.",
            "Routine promotion validation should read evidence_normalized.jsonl; raw-only evidence remains in evidence_raw_only.jsonl.",
            "Methods are merged into extraction_methods/method_provenance on one canonical row.",
        ],
    }
    write_json(REPORT_PATH, report)
    checkpoint = {
        "checkpoint_version": VERSION,
        "source_evidence_sha256": source_sha,
        "candidate_registry_sha256": candidate_sha,
        "outputs": report["outputs"],
        "counts": {key: report[key] for key in (
            "input_records", "unique_evidence_ids", "duplicate_records", "exact_duplicate_records",
            "duplicate_id_records_differing_only_method", "raw_only_input_records",
            "unique_raw_only_evidence_ids", "unique_normalized_evidence_ids")},
        "status": "complete_idempotent_sqlite_dedup",
    }
    write_json(CHECKPOINT_PATH, checkpoint)
    refresh_registry_manifest({"operation": "evidence_deduplicate", "result": report})
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    print(json.dumps(deduplicate(force=args.force), ensure_ascii=True))
