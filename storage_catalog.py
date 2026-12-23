"""Persistent artifact/dependency catalog for incremental storage operations.

The JSONL corpus, registry and graph remain authoritative.  This SQLite file
is a derived index containing file identity, lifecycle role and explicit
dependency edges.  It lets cleanup, report refresh and publication code detect
changed inputs without loading or rewriting every artifact on each run.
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

import storage_manager


ROOT = Path(__file__).resolve().parent
CATALOG_PATH = ROOT / "cache" / "storage_catalog.sqlite3"
REPORT_PATH = ROOT / "reports" / "storage_catalog.json"
VERIFY_REPORT_PATH = ROOT / "reports" / "storage_catalog_verification.json"
SCHEMA_VERSION = "storage-catalog-v1"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _role(relative: Path) -> tuple[str, bool]:
    classification = storage_manager._classify(relative)
    authoritative = classification == "authoritative_extracted_knowledge"
    return classification, authoritative


def _dependency_edges() -> list[tuple[str, str, str]]:
    """Return stable high-value dependencies, not speculative text links."""
    edges = [
        ("graph/manifest.json", "corpus/passages.jsonl", "graph_input"),
        ("graph/manifest.json", "registry/accepted.jsonl", "graph_input"),
        ("graph/manifest.json", "registry/candidates.jsonl", "graph_input"),
        ("graph/manifest.json", "ontology.json", "graph_input"),
        ("graph/entities.jsonl", "registry/accepted.jsonl", "entity_input"),
        ("graph/entities.jsonl", "corpus/passages.jsonl", "entity_evidence"),
        ("graph/assertions.jsonl", "graph/entities.jsonl", "entity_domain_range"),
        ("graph/assertions.jsonl", "corpus/passages.jsonl", "evidence_input"),
        ("graph/assertions.jsonl", "ontology.json", "ontology_constraint"),
        ("data/source_archive/index.jsonl", "corpus/passages.jsonl", "extracted_source_input"),
        ("data/source_archive/manifest.json", "data/source_archive/index.jsonl", "archive_index"),
        ("data/source_store/source_store.sqlite3", "corpus/passages.jsonl", "indexed_source_input"),
        ("data/source_store/source_store.sqlite3", "data/source_archive/manifest.json", "indexed_archive_input"),
        ("reports/source_store_verification.json", "data/source_store/source_store.sqlite3", "source_store_verification"),
        ("reports/source_archive_verification.json", "data/source_archive/manifest.json", "verification_input"),
        ("reports/storage_audit.json", "data/source_archive/manifest.json", "storage_inventory"),
        ("reports/storage_verification.json", "graph/manifest.json", "graph_integrity"),
        ("reports/storage_verification.json", "data/source_archive/manifest.json", "source_integrity"),
        ("reports/normalized_store.json", "corpus/passages.jsonl", "normalized_store_input"),
        ("reports/normalized_store.json", "graph/entities.jsonl", "normalized_store_input"),
        ("reports/normalized_store.json", "graph/assertions.jsonl", "normalized_store_input"),
        ("reports/normalized_store.json", "graph/provenance.jsonl", "normalized_store_input"),
        ("reports/normalized_store.json", "graph/mentions.jsonl", "normalized_store_input"),
        ("reports/normalized_store_verification.json", "reports/normalized_store.json", "normalized_store_parity"),
        ("cache/validation/passages.sqlite3", "corpus/passages.jsonl", "indexed_validation_view"),
        ("cache/evidence_dedup.sqlite3", "registry/evidence.jsonl", "indexed_evidence_view"),
        ("registry/passage_aliases.jsonl", "corpus/passages.jsonl", "source_identity_alias_input"),
        ("registry/passage_aliases.jsonl", "reports/passage_overlap_audit.json", "overlap_policy_input"),
        ("reports/passage_deduplication.json", "registry/passage_aliases.jsonl", "source_identity_alias_report"),
        ("data/ChatGPT/archive/index.jsonl", "cache/task_exchange/chatgpt_lifecycle_receipts.jsonl", "chatgpt_archive_receipt"),
    ]
    return [(a, b, relation) for a, b, relation in edges if (ROOT / a).exists() and (ROOT / b).exists()]


def _sqlite_view_checks() -> list[dict]:
    """Verify known SQLite views against their authoritative JSONL hashes."""
    views = [
        ("cache/validation/passages.sqlite3", "corpus/passages.jsonl", "passages"),
    ]
    checks = []
    for relative, source_relative, table in views:
        path = ROOT / relative
        source = ROOT / source_relative
        row = {
            "path": relative,
            "source": source_relative,
            "exists": path.exists(),
            "source_exists": source.exists(),
        }
        try:
            connection = sqlite3.connect(str(path))
            metadata = dict(connection.execute("SELECT key,value FROM metadata").fetchall())
            count = connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            connection.close()
            expected = _sha256(source) if source.exists() else None
            row.update({
                "row_count": count,
                "indexed_source_sha256": metadata.get("source_sha256"),
                "authoritative_source_sha256": expected,
                "source_hash_match": bool(expected and metadata.get("source_sha256") == expected),
                # The validation view is intentionally derived.  A source-only
                # checkpoint may advance the corpus without rebuilding that
                # graph-validation index; report this as stale rather than
                # treating it as source corruption or forcing graph work.
                "status": ("passed" if expected and metadata.get("source_sha256") == expected
                            else "stale" if expected else "failed"),
            })
        except (OSError, sqlite3.Error) as exc:
            row.update({"status": "failed", "error": str(exc)})
        checks.append(row)
    return checks


def build(*, hash_mode: str = "authoritative") -> dict:
    """Build a catalog atomically, reusing hashes for unchanged files."""
    started = time.perf_counter()
    CATALOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    previous = None
    if CATALOG_PATH.exists():
        try:
            previous = sqlite3.connect(str(CATALOG_PATH))
        except sqlite3.Error:
            previous = None
    previous_rows = {}
    if previous is not None:
        try:
            previous_rows = {
                row[0]: row[1:]
                for row in previous.execute("SELECT path, size, mtime_ns, sha256 FROM artifacts")
            }
        except sqlite3.Error:
            previous_rows = {}
        finally:
            previous.close()
    temporary = CATALOG_PATH.with_name(CATALOG_PATH.name + ".tmp")
    temporary.unlink(missing_ok=True)
    connection = sqlite3.connect(str(temporary))
    connection.execute("PRAGMA journal_mode=OFF")
    connection.execute("PRAGMA synchronous=OFF")
    connection.executescript(
        """
        CREATE TABLE artifacts(
          path TEXT PRIMARY KEY,
          role TEXT NOT NULL,
          authoritative INTEGER NOT NULL,
          size INTEGER NOT NULL,
          mtime_ns INTEGER NOT NULL,
          sha256 TEXT,
          indexed_at TEXT NOT NULL
        );
        CREATE TABLE dependencies(
          artifact_path TEXT NOT NULL,
          dependency_path TEXT NOT NULL,
          relation TEXT NOT NULL,
          dependency_fingerprint TEXT,
          PRIMARY KEY (artifact_path, dependency_path, relation)
        );
        CREATE TABLE metadata(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE INDEX artifacts_role_idx ON artifacts(role);
        CREATE INDEX dependencies_dependency_idx ON dependencies(dependency_path);
        """
    )
    files = 0
    hashed = 0
    reused = 0
    now = _now()
    for path in storage_manager._iter_files(ROOT, include_git=False):
        relative = path.relative_to(ROOT)
        relative_text = str(relative).replace("\\", "/")
        if relative_text in {
            "cache/storage_catalog.sqlite3",
            "cache/storage_catalog.sqlite3.tmp",
            "reports/storage_catalog.json",
            "reports/storage_catalog_verification.json",
            "reports/storage_restoration_verification.json",
            "reports/source_freeze_manifest.json",
            "corpus/source_checkpoint.json",
        }:
            continue
        if "__pycache__" in relative.parts or ".pytest_cache" in relative.parts:
            continue
        stat = path.stat()
        role, authoritative = _role(relative)
        old = previous_rows.get(relative_text)
        digest = None
        if old and old[0] == stat.st_size and old[1] == stat.st_mtime_ns:
            digest = old[2]
            reused += 1
        elif hash_mode == "all" or (hash_mode == "authoritative" and authoritative):
            digest = _sha256(path)
            hashed += 1
        connection.execute(
            "INSERT INTO artifacts VALUES (?,?,?,?,?,?,?)",
            (relative_text, role, int(authoritative), stat.st_size, stat.st_mtime_ns, digest, now),
        )
        files += 1
    for artifact, dependency, relation in _dependency_edges():
        row = connection.execute("SELECT sha256, size, mtime_ns FROM artifacts WHERE path=?", (dependency,)).fetchone()
        fingerprint = None
        if row:
            fingerprint = json.dumps({"sha256": row[0], "size": row[1], "mtime_ns": row[2]}, sort_keys=True)
        connection.execute("INSERT INTO dependencies VALUES (?,?,?,?)", (artifact, dependency, relation, fingerprint))
    metadata = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": now,
        "hash_mode": hash_mode,
        "artifact_count": files,
        "hashed_count": hashed,
        "reused_hash_count": reused,
    }
    connection.executemany("INSERT INTO metadata VALUES (?,?)", metadata.items())
    connection.commit()
    connection.close()
    os.replace(temporary, CATALOG_PATH)
    report = {
        **metadata,
        "catalog_path": str(CATALOG_PATH.relative_to(ROOT)).replace("\\", "/"),
        "dependency_count": len(_dependency_edges()),
        "sqlite_views": _sqlite_view_checks(),
        "runtime_seconds": round(time.perf_counter() - started, 3),
    }
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


def verify() -> dict:
    """Check catalog stat identities and report changed/missing artifacts."""
    started = time.perf_counter()
    if not CATALOG_PATH.exists():
        return {"status": "missing", "catalog_path": str(CATALOG_PATH), "changed": [], "missing": []}
    connection = sqlite3.connect(str(CATALOG_PATH))
    rows = connection.execute("SELECT path,size,mtime_ns,sha256 FROM artifacts").fetchall()
    connection.close()
    changed = []
    missing = []
    hash_mismatches = []
    for relative, size, mtime_ns, digest in rows:
        path = ROOT / relative
        if not path.exists():
            missing.append(relative)
            continue
        stat = path.stat()
        if stat.st_size != size or stat.st_mtime_ns != mtime_ns:
            changed.append(relative)
            if digest:
                actual = _sha256(path)
                if actual != digest:
                    hash_mismatches.append(relative)
    result = {
        "schema_version": "storage-catalog-verification-v1",
        "generated_at": _now(),
        "status": "passed" if not changed and not missing else "changed",
        "artifact_count": len(rows),
        "changed_count": len(changed),
        "missing_count": len(missing),
        "hash_mismatch_count": len(hash_mismatches),
        "changed": changed[:1000],
        "missing": missing[:1000],
        "hash_mismatches": hash_mismatches[:1000],
        "sqlite_views": _sqlite_view_checks(),
        "runtime_seconds": round(time.perf_counter() - started, 3),
    }
    if any(row.get("status") == "failed" for row in result["sqlite_views"]):
        result["status"] = "changed"
    return result


def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "verify"))
    parser.add_argument("--hash-mode", choices=("none", "authoritative", "all"), default="authoritative")
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    result = build(hash_mode=args.hash_mode) if args.command == "build" else verify()
    output = Path(args.output) if args.output else (REPORT_PATH if args.command == "build" else VERIFY_REPORT_PATH)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"status": result.get("status", "complete"), "artifacts": result.get("artifact_count"),
                      "dependencies": result.get("dependency_count"), "changed": result.get("changed_count")}, ensure_ascii=True))


if __name__ == "__main__":
    _main()
