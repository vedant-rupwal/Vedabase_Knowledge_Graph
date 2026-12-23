"""Build and verify a normalized SQLite view of the accepted graph.

The canonical JSONL files remain authoritative during migration.  This module
creates an atomic, relational SQLite candidate that stores source text once per
content hash while retaining every provenance-specific passage, entity,
assertion, evidence, provenance and mention row.  A parity check reconstructs
the source records from SQLite and compares canonical row digests before any
future authority cutover is considered.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "cache" / "normalized_graph.sqlite3"
REPORT_PATH = ROOT / "reports" / "normalized_store.json"
VERIFY_REPORT_PATH = ROOT / "reports" / "normalized_store_verification.json"
SCHEMA_VERSION = "normalized-graph-v1"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _jsonl(path: Path) -> Iterable[dict[str, Any]]:
    if not path.exists():
        return
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSON at {path}:{line_number}: {exc}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"non-object JSON row at {path}:{line_number}")
            yield row


def _row_digest(rows: Iterable[dict[str, Any]]) -> tuple[int, str]:
    digest = hashlib.sha256()
    count = 0
    for row in rows:
        digest.update(_canonical(row))
        count += 1
    return count, digest.hexdigest()


def _source_paths() -> dict[str, Path]:
    return {
        "passages": ROOT / "corpus" / "passages.jsonl",
        "entities": ROOT / "graph" / "entities.jsonl",
        "assertions": ROOT / "graph" / "assertions.jsonl",
        "provenance": ROOT / "graph" / "provenance.jsonl",
        "mentions": ROOT / "graph" / "mentions.jsonl",
    }


def _record_without(row: dict[str, Any], key: str) -> dict[str, Any]:
    value = dict(row)
    value.pop(key, None)
    return value


def _evidence_id(evidence: dict[str, Any]) -> str:
    return "evidence:" + _sha256_bytes(_canonical(evidence))


def _schema(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        PRAGMA foreign_keys=ON;
        CREATE TABLE metadata(
          key TEXT PRIMARY KEY,
          value TEXT NOT NULL
        );
        CREATE TABLE texts(
          text_sha256 TEXT PRIMARY KEY,
          content TEXT NOT NULL
        );
        CREATE TABLE passages(
          id TEXT PRIMARY KEY,
          sequence INTEGER NOT NULL UNIQUE,
          text_sha256 TEXT NOT NULL REFERENCES texts(text_sha256),
          record_json TEXT NOT NULL,
          raw_sha256 TEXT,
          url TEXT,
          section_type TEXT,
          work_id TEXT,
          source_kind TEXT
        );
        CREATE TABLE entities(
          id TEXT PRIMARY KEY,
          sequence INTEGER NOT NULL UNIQUE,
          record_json TEXT NOT NULL,
          label TEXT,
          type TEXT
        );
        CREATE TABLE evidence(
          id TEXT PRIMARY KEY,
          passage_id TEXT REFERENCES passages(id),
          text_sha256 TEXT,
          payload_json TEXT NOT NULL
        );
        CREATE TABLE assertions(
          id TEXT PRIMARY KEY,
          sequence INTEGER NOT NULL UNIQUE,
          subject_id TEXT NOT NULL REFERENCES entities(id),
          predicate TEXT NOT NULL,
          object_id TEXT NOT NULL REFERENCES entities(id),
          source_passage_id TEXT REFERENCES passages(id),
          evidence_id TEXT REFERENCES evidence(id),
          record_json TEXT NOT NULL
        );
        CREATE TABLE provenance(
          id TEXT PRIMARY KEY,
          sequence INTEGER NOT NULL UNIQUE,
          assertion_id TEXT REFERENCES assertions(id),
          passage_id TEXT REFERENCES passages(id),
          record_json TEXT NOT NULL
        );
        CREATE TABLE mentions(
          row_id TEXT PRIMARY KEY,
          sequence INTEGER NOT NULL UNIQUE,
          mention_id TEXT NOT NULL,
          entity_id TEXT REFERENCES entities(id),
          passage_id TEXT REFERENCES passages(id),
          record_json TEXT NOT NULL
        );
        CREATE INDEX passages_text_idx ON passages(text_sha256);
        CREATE INDEX passages_url_idx ON passages(url);
        CREATE INDEX entities_type_idx ON entities(type);
        CREATE INDEX assertions_subject_idx ON assertions(subject_id);
        CREATE INDEX assertions_object_idx ON assertions(object_id);
        CREATE INDEX assertions_predicate_idx ON assertions(predicate);
        CREATE INDEX assertions_passage_idx ON assertions(source_passage_id);
        CREATE INDEX evidence_passage_idx ON evidence(passage_id);
        CREATE INDEX mentions_entity_idx ON mentions(entity_id);
        CREATE INDEX mentions_passage_idx ON mentions(passage_id);
        CREATE INDEX mentions_id_idx ON mentions(mention_id);
        """
    )


def _load_passages(connection: sqlite3.Connection, path: Path) -> tuple[dict[str, str], dict[str, Any]]:
    passage_ids: set[str] = set()
    text_values: dict[str, str] = {}
    count = 0
    digest = hashlib.sha256()
    for sequence, row in enumerate(_jsonl(path) or ()):
        passage_id = str(row.get("id") or "")
        content = str(row.get("content") or "")
        text_sha = str(row.get("text_sha256") or _sha256_bytes(content.encode("utf-8")))
        if not passage_id or not content:
            raise ValueError(f"passage row {sequence} is missing id/content")
        if _sha256_bytes(content.encode("utf-8")) != text_sha:
            raise ValueError(f"passage text hash mismatch: {passage_id}")
        prior = text_values.get(text_sha)
        if prior is not None and prior != content:
            raise ValueError(f"text hash collision: {text_sha}")
        text_values[text_sha] = content
        if passage_id in passage_ids:
            raise ValueError(f"duplicate passage id: {passage_id}")
        passage_ids.add(passage_id)
        connection.execute("INSERT OR IGNORE INTO texts(text_sha256,content) VALUES (?,?)", (text_sha, content))
        record = _record_without(row, "content")
        connection.execute(
            "INSERT INTO passages VALUES (?,?,?,?,?,?,?,?,?)",
            (passage_id, sequence, text_sha, json.dumps(record, ensure_ascii=False, sort_keys=True),
             row.get("raw_sha256"), row.get("url"), row.get("section_type"), row.get("work_id"), row.get("source_kind")),
        )
        count += 1
        digest.update(_canonical(row))
    return {"ids": passage_ids, "texts": text_values}, {"count": count, "digest": digest.hexdigest(), "unique_texts": len(text_values)}


def _load_entities(connection: sqlite3.Connection, path: Path) -> tuple[set[str], dict[str, Any]]:
    ids: set[str] = set()
    count = 0
    digest = hashlib.sha256()
    for sequence, row in enumerate(_jsonl(path) or ()):
        entity_id = str(row.get("id") or "")
        if not entity_id or entity_id in ids:
            raise ValueError(f"duplicate/missing entity id: {entity_id}")
        ids.add(entity_id)
        connection.execute(
            "INSERT INTO entities VALUES (?,?,?,?,?)",
            (entity_id, sequence, json.dumps(row, ensure_ascii=False, sort_keys=True), row.get("label"), row.get("type")),
        )
        count += 1
        digest.update(_canonical(row))
    return ids, {"count": count, "digest": digest.hexdigest()}


def _load_assertions(connection: sqlite3.Connection, path: Path, passage_ids: set[str], entity_ids: set[str]) -> dict[str, Any]:
    ids: set[str] = set()
    evidence_payloads: dict[str, dict[str, Any]] = {}
    count = 0
    digest = hashlib.sha256()
    for sequence, row in enumerate(_jsonl(path) or ()):
        assertion_id = str(row.get("id") or "")
        subject = str(row.get("subject") or "")
        object_id = str(row.get("object") or "")
        source_passage = row.get("source_passage_id")
        if not assertion_id or assertion_id in ids:
            raise ValueError(f"duplicate/missing assertion id: {assertion_id}")
        if subject not in entity_ids or object_id not in entity_ids:
            raise ValueError(f"assertion endpoint missing from entities: {assertion_id}")
        if source_passage and source_passage not in passage_ids:
            raise ValueError(f"assertion source passage missing: {assertion_id}")
        evidence = row.get("evidence")
        evidence_id = None
        if isinstance(evidence, dict):
            evidence_id = _evidence_id(evidence)
            prior = evidence_payloads.get(evidence_id)
            if prior is not None and prior != evidence:
                raise ValueError(f"evidence hash collision: {evidence_id}")
            evidence_payloads[evidence_id] = evidence
            evidence_passage = evidence.get("passage_id")
            if evidence_passage and evidence_passage not in passage_ids:
                raise ValueError(f"evidence passage missing: {evidence_id}")
            connection.execute(
                "INSERT OR IGNORE INTO evidence VALUES (?,?,?,?)",
                (evidence_id, evidence_passage, evidence.get("text_sha256"),
                 json.dumps(evidence, ensure_ascii=False, sort_keys=True)),
            )
        ids.add(assertion_id)
        record = dict(row)
        if isinstance(evidence, dict):
            record.pop("evidence", None)
        connection.execute(
            "INSERT INTO assertions VALUES (?,?,?,?,?,?,?,?)",
            (assertion_id, sequence, subject, row.get("predicate"), object_id, source_passage, evidence_id,
             json.dumps(record, ensure_ascii=False, sort_keys=True)),
        )
        count += 1
        digest.update(_canonical(row))
    return {"count": count, "digest": digest.hexdigest(), "unique_evidence": len(evidence_payloads)}


def _load_provenance(connection: sqlite3.Connection, path: Path, passage_ids: set[str], assertion_ids: set[str]) -> dict[str, Any]:
    count = 0
    digest = hashlib.sha256()
    for sequence, row in enumerate(_jsonl(path) or ()):
        record_id = str(row.get("id") or "")
        if row.get("assertion_id") and row["assertion_id"] not in assertion_ids:
            raise ValueError(f"provenance assertion missing: {record_id}")
        if row.get("passage_id") and row["passage_id"] not in passage_ids:
            raise ValueError(f"provenance passage missing: {record_id}")
        connection.execute(
            "INSERT INTO provenance VALUES (?,?,?,?,?)",
            (record_id, sequence, row.get("assertion_id"), row.get("passage_id"), json.dumps(row, ensure_ascii=False, sort_keys=True)),
        )
        count += 1
        digest.update(_canonical(row))
    return {"count": count, "digest": digest.hexdigest()}


def _load_mentions(connection: sqlite3.Connection, path: Path, passage_ids: set[str], entity_ids: set[str]) -> dict[str, Any]:
    count = 0
    digest = hashlib.sha256()
    for sequence, row in enumerate(_jsonl(path) or ()):
        record_id = str(row.get("id") or "")
        if row.get("passage_id") and row["passage_id"] not in passage_ids:
            raise ValueError(f"mention passage missing: {record_id}")
        entity_id = row.get("entity_id")
        if entity_id and entity_id not in entity_ids:
            raise ValueError(f"mention entity missing: {record_id}")
        connection.execute(
            "INSERT INTO mentions VALUES (?,?,?,?,?,?)",
            (f"{record_id}#{sequence}", sequence, record_id, entity_id, row.get("passage_id"),
             json.dumps(row, ensure_ascii=False, sort_keys=True)),
        )
        count += 1
        digest.update(_canonical(row))
    return {"count": count, "digest": digest.hexdigest()}


def build(*, output: Path = DB_PATH) -> dict[str, Any]:
    started = time.perf_counter()
    paths = _source_paths()
    missing = [str(path) for path in paths.values() if not path.exists()]
    if missing:
        raise FileNotFoundError("missing normalized-store inputs: " + ", ".join(missing))
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".tmp")
    temporary.unlink(missing_ok=True)
    connection = sqlite3.connect(str(temporary))
    connection.execute("PRAGMA journal_mode=OFF")
    connection.execute("PRAGMA synchronous=OFF")
    connection.execute("PRAGMA foreign_keys=ON")
    _schema(connection)
    passage_state, passage_stats = _load_passages(connection, paths["passages"])
    entity_ids, entity_stats = _load_entities(connection, paths["entities"])
    assertion_stats = _load_assertions(connection, paths["assertions"], passage_state["ids"], entity_ids)
    assertion_ids = {row[0] for row in connection.execute("SELECT id FROM assertions")}
    provenance_stats = _load_provenance(connection, paths["provenance"], passage_state["ids"], assertion_ids)
    mention_stats = _load_mentions(connection, paths["mentions"], passage_state["ids"], entity_ids)
    source_hashes = {name: _sha256_file(path) for name, path in paths.items()}
    stats = {
        "passages": passage_stats,
        "entities": entity_stats,
        "assertions": assertion_stats,
        "provenance": provenance_stats,
        "mentions": mention_stats,
    }
    metadata = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": _now(),
        "authority_status": "migration_candidate_jsonl_remains_authoritative",
        "source_hashes": json.dumps(source_hashes, sort_keys=True),
        "stats": json.dumps(stats, sort_keys=True),
    }
    connection.executemany("INSERT INTO metadata(key,value) VALUES (?,?)", metadata.items())
    connection.commit()
    connection.execute("VACUUM")
    connection.close()
    os.replace(temporary, output)
    report = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": metadata["generated_at"],
        "authority_status": metadata["authority_status"],
        "database_path": str(output.relative_to(ROOT)).replace("\\", "/") if output.is_relative_to(ROOT) else str(output),
        "source_hashes": source_hashes,
        "stats": stats,
        "database_bytes": output.stat().st_size,
        "runtime_seconds": round(time.perf_counter() - started, 3),
    }
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


def _reconstruct_passage(row: sqlite3.Row) -> dict[str, Any]:
    record = json.loads(row["record_json"])
    record["content"] = row["content"]
    return record


def verify(*, database: Path = DB_PATH) -> dict[str, Any]:
    started = time.perf_counter()
    if not database.exists():
        return {"schema_version": SCHEMA_VERSION, "status": "missing", "database_path": str(database)}
    paths = _source_paths()
    connection = sqlite3.connect(str(database))
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    metadata = dict(connection.execute("SELECT key,value FROM metadata").fetchall())
    failures: list[dict[str, Any]] = []
    if metadata.get("schema_version") != SCHEMA_VERSION:
        failures.append({"error": "schema_version_mismatch", "actual": metadata.get("schema_version")})
    source_hashes = json.loads(metadata.get("source_hashes", "{}"))
    db_counts = {}
    for table in ("passages", "entities", "assertions", "provenance", "mentions", "texts", "evidence"):
        db_counts[table] = connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    source_stats = {}
    for name, path in paths.items():
        if not path.exists():
            failures.append({"error": "source_missing", "source": name})
            continue
        actual_hash = _sha256_file(path)
        if source_hashes.get(name) != actual_hash:
            failures.append({"error": "source_hash_changed", "source": name})
        count, digest = _row_digest(_jsonl(path) or ())
        source_stats[name] = {"count": count, "digest": digest}
    expected_counts = {
        "passages": source_stats.get("passages", {}).get("count"),
        "entities": source_stats.get("entities", {}).get("count"),
        "assertions": source_stats.get("assertions", {}).get("count"),
        "provenance": source_stats.get("provenance", {}).get("count"),
        "mentions": source_stats.get("mentions", {}).get("count"),
    }
    for table, expected in expected_counts.items():
        if expected is not None and db_counts.get(table) != expected:
            failures.append({"error": "row_count_mismatch", "table": table, "expected": expected, "actual": db_counts.get(table)})
    # Verify canonical row digests in insertion order. This proves that the
    # normalized metadata and content references reconstruct each source row.
    digest_specs = {
        "passages": ("SELECT p.record_json,p.text_sha256,t.content FROM passages p JOIN texts t ON t.text_sha256=p.text_sha256 ORDER BY p.sequence", _reconstruct_passage),
        "entities": ("SELECT record_json FROM entities ORDER BY sequence", lambda row: json.loads(row["record_json"])),
        "assertions": ("SELECT a.record_json,a.evidence_id,e.payload_json FROM assertions a LEFT JOIN evidence e ON e.id=a.evidence_id ORDER BY a.sequence", None),
        "provenance": ("SELECT record_json FROM provenance ORDER BY sequence", lambda row: json.loads(row["record_json"])),
        "mentions": ("SELECT record_json FROM mentions ORDER BY sequence", lambda row: json.loads(row["record_json"])),
    }
    for name, (query, reconstruct) in digest_specs.items():
        digest = hashlib.sha256()
        for row in connection.execute(query):
            if name == "assertions":
                value = json.loads(row["record_json"])
                if row["evidence_id"]:
                    if row["payload_json"] is None:
                        failures.append({"error": "evidence_reference_missing", "assertion": value.get("id")})
                    else:
                        value["evidence"] = json.loads(row["payload_json"])
                else:
                    value.pop("evidence", None)
            else:
                value = reconstruct(row)
            digest.update(_canonical(value))
        expected = source_stats.get(name, {}).get("digest")
        if expected and digest.hexdigest() != expected:
            failures.append({"error": "row_digest_mismatch", "table": name, "expected": expected, "actual": digest.hexdigest()})
    foreign_key_failures = connection.execute("PRAGMA foreign_key_check").fetchall()
    if foreign_key_failures:
        failures.append({"error": "foreign_key_check_failed", "rows": len(foreign_key_failures)})
    connection.close()
    result = {
        "schema_version": "normalized-store-verification-v1",
        "generated_at": _now(),
        "status": "passed" if not failures else "failed",
        "database_path": str(database.relative_to(ROOT)).replace("\\", "/") if database.is_relative_to(ROOT) else str(database),
        "database_bytes": database.stat().st_size,
        "source_stats": source_stats,
        "database_counts": db_counts,
        "failure_count": len(failures),
        "failures": failures[:1000],
        "runtime_seconds": round(time.perf_counter() - started, 3),
    }
    VERIFY_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    VERIFY_REPORT_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result


def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "verify"))
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()
    result = build(output=args.output or DB_PATH) if args.command == "build" else verify(database=args.output or DB_PATH)
    print(json.dumps({"status": result.get("status", "complete"), "database": result.get("database_path"),
                      "bytes": result.get("database_bytes"), "failures": result.get("failure_count", 0)}, ensure_ascii=False))


if __name__ == "__main__":
    _main()
