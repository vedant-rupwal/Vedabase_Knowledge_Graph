"""Indexed authoritative store for extracted source content.

The source store is deliberately independent of semantic extraction and graph
publication.  It keeps canonical passage identities and provenance while
storing identical text once.  The existing JSONL corpus remains a compatible
streaming export; the SQLite file adds transactional page commits and indexed
lookup/full-text search for source-only workflows.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


ROOT = Path(__file__).resolve().parent
STORE_ROOT = ROOT / "data" / "source_store"
DB_PATH = STORE_ROOT / "source_store.sqlite3"
VERIFICATION_PATH = ROOT / "reports" / "source_store_verification.json"
STATS_PATH = ROOT / "reports" / "source_store_stats.json"
SCHEMA_VERSION = "source-store-v1"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _read_jsonl(path: Path) -> Iterable[dict]:
    if not path.exists():
        return ()
    def rows():
        with path.open(encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, 1):
                if not line.strip():
                    continue
                try:
                    value = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"invalid JSON at {path}:{line_number}: {exc}") from exc
                if isinstance(value, dict):
                    yield value
    return rows()


def _connect(path: Path = DB_PATH) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path), timeout=60.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=FULL")
    return connection


def _schema(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS metadata(
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS texts(
            text_hash TEXT PRIMARY KEY,
            content TEXT NOT NULL,
            content_length INTEGER NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS pages(
            url TEXT PRIMARY KEY,
            archive_key TEXT NOT NULL,
            work_id TEXT,
            title TEXT,
            page_type TEXT,
            raw_sha256 TEXT NOT NULL,
            retrieved_at TEXT,
            parser_version TEXT,
            source_kind TEXT,
            status TEXT NOT NULL,
            section_count INTEGER NOT NULL DEFAULT 0,
            block_count INTEGER NOT NULL DEFAULT 0,
            metadata_json TEXT NOT NULL,
            first_seen_at TEXT NOT NULL,
            completed_at TEXT
        );
        CREATE TABLE IF NOT EXISTS passages(
            id TEXT PRIMARY KEY,
            page_url TEXT NOT NULL REFERENCES pages(url) ON DELETE CASCADE,
            text_hash TEXT NOT NULL REFERENCES texts(text_hash),
            work_id TEXT,
            edition_id TEXT,
            canonical_reference TEXT,
            section_type TEXT,
            source_order INTEGER,
            anchor TEXT,
            language TEXT,
            raw_sha256 TEXT,
            parser_version TEXT,
            metadata_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS blocks(
            id TEXT PRIMARY KEY,
            page_url TEXT NOT NULL REFERENCES pages(url) ON DELETE CASCADE,
            text_hash TEXT NOT NULL REFERENCES texts(text_hash),
            source_order INTEGER,
            class_json TEXT NOT NULL,
            metadata_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS links(
            page_url TEXT NOT NULL REFERENCES pages(url) ON DELETE CASCADE,
            child_url TEXT NOT NULL,
            title TEXT,
            source_order INTEGER,
            PRIMARY KEY(page_url, child_url)
        );
        CREATE TABLE IF NOT EXISTS quarantine(
            url TEXT PRIMARY KEY,
            raw_sha256 TEXT,
            reason TEXT NOT NULL,
            attempts INTEGER NOT NULL,
            payload_path TEXT,
            recorded_at TEXT NOT NULL,
            details_json TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS pages_work_idx ON pages(work_id);
        CREATE INDEX IF NOT EXISTS pages_type_idx ON pages(page_type);
        CREATE INDEX IF NOT EXISTS pages_raw_idx ON pages(raw_sha256);
        CREATE INDEX IF NOT EXISTS passages_page_idx ON passages(page_url);
        CREATE INDEX IF NOT EXISTS passages_work_idx ON passages(work_id);
        CREATE INDEX IF NOT EXISTS passages_ref_idx ON passages(canonical_reference);
        CREATE INDEX IF NOT EXISTS passages_type_idx ON passages(section_type);
        CREATE INDEX IF NOT EXISTS passages_hash_idx ON passages(text_hash);
        CREATE INDEX IF NOT EXISTS blocks_page_idx ON blocks(page_url);
        CREATE VIRTUAL TABLE IF NOT EXISTS text_fts USING fts5(
            content,
            content='texts',
            content_rowid='rowid'
        );
        """
    )


def _metadata_without_content(row: dict) -> dict:
    return {key: value for key, value in row.items() if key not in {"content", "text_sha256"}}


def _insert_text(connection: sqlite3.Connection, content: str, expected_hash: str | None = None) -> tuple[str, bool]:
    digest = expected_hash or _sha256(content)
    if _sha256(content) != digest:
        raise ValueError("text hash does not match extracted content")
    existing = connection.execute("SELECT content FROM texts WHERE text_hash=?", (digest,)).fetchone()
    if existing is not None:
        if existing[0] != content:
            raise ValueError(f"text hash collision for {digest}")
        return digest, False
    cursor = connection.execute(
        "INSERT INTO texts(text_hash,content,content_length,created_at) VALUES(?,?,?,?)",
        (digest, content, len(content), _now()),
    )
    connection.execute("INSERT INTO text_fts(rowid,content) VALUES(?,?)", (cursor.lastrowid, content))
    return digest, True


def _upsert_page(connection: sqlite3.Connection, page: dict, section_count: int, block_count: int) -> None:
    url = str(page["url"])
    now = _now()
    metadata = {key: value for key, value in page.items() if key not in {"url", "title", "work_id", "page_type", "raw_sha256", "retrieved_at", "parser_version", "source_kind"}}
    connection.execute(
        """INSERT INTO pages(url,archive_key,work_id,title,page_type,raw_sha256,retrieved_at,
           parser_version,source_kind,status,section_count,block_count,metadata_json,first_seen_at,completed_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(url) DO UPDATE SET archive_key=excluded.archive_key,work_id=excluded.work_id,
           title=excluded.title,page_type=excluded.page_type,raw_sha256=excluded.raw_sha256,
           retrieved_at=excluded.retrieved_at,parser_version=excluded.parser_version,
           source_kind=excluded.source_kind,status=excluded.status,section_count=excluded.section_count,
           block_count=excluded.block_count,metadata_json=excluded.metadata_json,completed_at=excluded.completed_at""",
        (url, page.get("archive_key", ""), page.get("work_id"), page.get("title"), page.get("page_type"),
         page.get("raw_sha256", ""), page.get("retrieved_at"), page.get("parser_version"),
         page.get("source_kind", "direct_vedabase"), page.get("status", "completed"), section_count,
         block_count, _json(metadata), now, page.get("completed_at", now)),
    )


def _commit_page_connection(connection: sqlite3.Connection, page: dict, rows: list[dict],
                            links: list[dict] | None = None, blocks: list[dict] | None = None) -> dict:
    url = str(page["url"])
    blocks = blocks or []
    links = links or []
    existing = connection.execute(
        "SELECT id,metadata_json FROM passages WHERE page_url=?", (url,)
    ).fetchall()
    direct_ids = []
    for existing_row in existing:
        try:
            existing_metadata = json.loads(existing_row["metadata_json"])
        except (TypeError, json.JSONDecodeError):
            existing_metadata = {}
        if existing_metadata.get("source_kind") == "direct_vedabase":
            direct_ids.append(existing_row["id"])
    for passage_id in direct_ids:
        connection.execute("DELETE FROM passages WHERE id=?", (passage_id,))
    _upsert_page(connection, page, len(existing) - len(direct_ids) + len(rows), len(blocks))
    connection.execute("DELETE FROM blocks WHERE page_url=?", (url,))
    connection.execute("DELETE FROM links WHERE page_url=?", (url,))
    unique_added = 0
    duplicate_content = 0
    for row in rows:
        content = str(row.get("content", ""))
        if not content:
            raise ValueError(f"empty source content for {row.get('id')}")
        digest, added = _insert_text(connection, content, row.get("text_sha256"))
        unique_added += int(added)
        duplicate_content += int(not added)
        metadata = _metadata_without_content(row)
        connection.execute(
            """INSERT INTO passages(id,page_url,text_hash,work_id,edition_id,canonical_reference,
               section_type,source_order,anchor,language,raw_sha256,parser_version,metadata_json)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (row["id"], url, digest, row.get("work_id"), row.get("edition_id"),
             row.get("reference"), row.get("section_type"), row.get("source_order"), row.get("anchor"),
             row.get("language"), row.get("raw_sha256"), row.get("parser_version"), _json(metadata)),
        )
    for order, block in enumerate(blocks, 1):
        content = str(block.get("text", block.get("content", "")))
        if not content:
            continue
        digest, added = _insert_text(connection, content, block.get("text_sha256"))
        unique_added += int(added)
        duplicate_content += int(not added)
        block_id = str(block.get("id") or f"block-{order:04d}")
        connection.execute(
            "INSERT INTO blocks(id,page_url,text_hash,source_order,class_json,metadata_json) VALUES(?,?,?,?,?,?)",
            (f"{url}#{block_id}", url, digest, order, _json(block.get("class", [])),
             _json({key: value for key, value in block.items() if key not in {"text", "content"}})),
        )
    for order, link in enumerate(links, 1):
        child = link.get("url") or link.get("href")
        if not child:
            continue
        connection.execute(
            "INSERT OR REPLACE INTO links(page_url,child_url,title,source_order) VALUES(?,?,?,?)",
            (url, str(child), link.get("title", link.get("text")), link.get("source_order", order)),
        )
    return {"passages": len(rows), "blocks": len(blocks), "unique_content_added": unique_added,
            "duplicate_content_avoided": duplicate_content}


def commit_page(page: dict, rows: list[dict], links: list[dict] | None = None,
                blocks: list[dict] | None = None, *, path: Path = DB_PATH) -> dict:
    """Commit one page and all extracted records in one SQLite transaction."""
    connection = _connect(path)
    try:
        _schema(connection)
        connection.execute("BEGIN IMMEDIATE")
        result = _commit_page_connection(connection, page, rows, links, blocks)
        connection.execute("INSERT OR REPLACE INTO metadata(key,value) VALUES('schema_version',?)", (SCHEMA_VERSION,))
        connection.execute("INSERT OR REPLACE INTO metadata(key,value) VALUES('updated_at',?)", (_now(),))
        connection.commit()
        return result
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def record_quarantine(url: str, raw_sha256: str | None, reason: str, attempts: int,
                      payload_path: str | None, details: dict, *, path: Path = DB_PATH) -> None:
    connection = _connect(path)
    try:
        _schema(connection)
        connection.execute(
            """INSERT INTO quarantine(url,raw_sha256,reason,attempts,payload_path,recorded_at,details_json)
               VALUES(?,?,?,?,?,?,?) ON CONFLICT(url) DO UPDATE SET raw_sha256=excluded.raw_sha256,
               reason=excluded.reason,attempts=excluded.attempts,payload_path=excluded.payload_path,
               recorded_at=excluded.recorded_at,details_json=excluded.details_json""",
            (url, raw_sha256, reason, attempts, payload_path, _now(), _json(details)),
        )
        connection.commit()
    finally:
        connection.close()


def _row_to_passage(row: sqlite3.Row) -> dict:
    result = json.loads(row["metadata_json"])
    result.update({
        "id": row["id"], "url": row["page_url"], "content": row["content"],
        "text_sha256": row["text_hash"], "work_id": row["work_id"],
        "edition_id": row["edition_id"], "reference": row["canonical_reference"],
        "section_type": row["section_type"], "source_order": row["source_order"],
        "anchor": row["anchor"], "language": row["language"],
        "raw_sha256": row["raw_sha256"], "parser_version": row["parser_version"],
    })
    return result


def get_passage(passage_id: str, *, path: Path = DB_PATH) -> dict | None:
    connection = _connect(path)
    try:
        row = connection.execute(
            """SELECT p.*,t.content FROM passages p JOIN texts t ON t.text_hash=p.text_hash
               WHERE p.id=?""", (passage_id,)).fetchone()
        return _row_to_passage(row) if row else None
    finally:
        connection.close()


def search(query: str, limit: int = 20, *, path: Path = DB_PATH) -> list[dict]:
    if not query.strip():
        return []
    connection = _connect(path)
    try:
        rows = connection.execute(
            """SELECT p.id AS record_id,'passage' AS record_type,p.page_url AS url,
                      p.section_type,p.canonical_reference,t.content
               FROM text_fts f JOIN texts t ON t.rowid=f.rowid
               JOIN passages p ON p.text_hash=t.text_hash WHERE text_fts MATCH ?
               UNION ALL
               SELECT b.id AS record_id,'block' AS record_type,b.page_url AS url,
                      NULL AS section_type,NULL AS canonical_reference,t.content
               FROM text_fts f JOIN texts t ON t.rowid=f.rowid
               JOIN blocks b ON b.text_hash=t.text_hash WHERE text_fts MATCH ?
               LIMIT ?""", (query, query, max(1, int(limit))),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def find(*, passage_id: str | None = None, book: str | None = None,
         chapter: str | None = None, reference: str | None = None,
         section_type: str | None = None, url: str | None = None,
         content_hash: str | None = None, limit: int = 100,
         path: Path = DB_PATH) -> list[dict]:
    """Indexed structured lookup for source metadata and canonical content."""
    clauses = []
    values: list[Any] = []
    if passage_id:
        clauses.append("p.id=?")
        values.append(passage_id)
    if book:
        clauses.append("p.work_id=?")
        values.append(book if book.startswith("work:") else f"work:vedabase:{book}")
    if chapter:
        clauses.append("p.canonical_reference LIKE ?")
        values.append(f"%{chapter}%")
    if reference:
        clauses.append("p.canonical_reference=?")
        values.append(reference)
    if section_type:
        clauses.append("p.section_type=?")
        values.append(section_type)
    if url:
        clauses.append("p.page_url=?")
        values.append(url)
    if content_hash:
        clauses.append("p.text_hash=?")
        values.append(content_hash)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    connection = _connect(path)
    try:
        rows = connection.execute(
            """SELECT p.id AS passage_id,p.page_url AS url,p.work_id,p.canonical_reference,
                      p.section_type,p.source_order,p.text_hash AS content_hash,t.content
               FROM passages p JOIN texts t ON t.text_hash=p.text_hash""" + where +
            " ORDER BY p.id LIMIT ?", (*values, max(1, int(limit))),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def stats(*, path: Path = DB_PATH) -> dict:
    if not path.exists():
        return {"status": "missing", "path": str(path)}
    connection = _connect(path)
    try:
        counts = {
            "pages": connection.execute("SELECT COUNT(*) FROM pages").fetchone()[0],
            "passages": connection.execute("SELECT COUNT(*) FROM passages").fetchone()[0],
            "blocks": connection.execute("SELECT COUNT(*) FROM blocks").fetchone()[0],
            "unique_content": connection.execute("SELECT COUNT(*) FROM texts").fetchone()[0],
            "links": connection.execute("SELECT COUNT(*) FROM links").fetchone()[0],
            "quarantined": connection.execute("SELECT COUNT(*) FROM quarantine").fetchone()[0],
        }
        by_type = dict(connection.execute("SELECT section_type,COUNT(*) FROM passages GROUP BY section_type").fetchall())
        by_work = dict(connection.execute("SELECT work_id,COUNT(*) FROM passages GROUP BY work_id").fetchall())
        return {"status": "complete", "schema_version": SCHEMA_VERSION, "path": str(path),
                **counts, "sections_by_type": by_type, "passages_by_work": by_work,
                "bytes": path.stat().st_size}
    finally:
        connection.close()


def verify(*, path: Path = DB_PATH) -> dict:
    started = time.perf_counter()
    if not path.exists():
        return {"status": "failed", "failure_count": 1, "failures": [{"error": "store_missing"}]}
    failures: list[dict] = []
    connection = _connect(path)
    try:
        _schema(connection)
        for row in connection.execute("SELECT text_hash,content FROM texts"):
            if _sha256(row[1]) != row[0]:
                failures.append({"text_hash": row[0], "error": "text_hash_mismatch"})
        for row in connection.execute(
            """SELECT p.id,p.page_url,p.text_hash,p.raw_sha256,p.metadata_json,t.content,pg.raw_sha256 AS page_raw
               FROM passages p JOIN texts t ON t.text_hash=p.text_hash JOIN pages pg ON pg.url=p.page_url"""
        ):
            if _sha256(row["content"]) != row["text_hash"]:
                failures.append({"passage_id": row["id"], "error": "passage_content_hash_mismatch"})
            metadata = json.loads(row["metadata_json"])
            # Chroma-derived rows may share a canonical URL with a directly
            # acquired page but retain a distinct upstream raw hash.  Only a
            # direct Vedabase row is expected to match the page acquisition.
            if (metadata.get("source_kind") == "direct_vedabase" and row["raw_sha256"]
                    and row["page_raw"] and row["raw_sha256"] != row["page_raw"]):
                failures.append({"passage_id": row["id"], "error": "page_raw_hash_mismatch"})
        for row in connection.execute(
            "SELECT url,section_count,(SELECT COUNT(*) FROM passages p WHERE p.page_url=pages.url) AS actual FROM pages"
        ):
            if row["section_count"] != row["actual"]:
                failures.append({"url": row["url"], "error": "page_section_count_mismatch",
                                 "expected": row["section_count"], "actual": row["actual"]})
        counts = stats(path=path)
    finally:
        connection.close()
    return {"status": "passed" if not failures else "failed", "schema_version": SCHEMA_VERSION,
            "failure_count": len(failures), "failures": failures[:1000], "counts": counts,
            "runtime_seconds": round(time.perf_counter() - started, 3)}


def build_from_corpus(*, force: bool = False, path: Path = DB_PATH) -> dict:
    """Create/rebuild the source store from the canonical source JSONL."""
    if path.exists() and not force:
        return {"status": "reused", "stats": stats(path=path)}
    started = time.perf_counter()
    corpus_path = ROOT / "corpus" / "passages.jsonl"
    hierarchy_path = ROOT / "hierarchy.jsonl"
    rows_by_url: dict[str, list[dict]] = {}
    for row in _read_jsonl(corpus_path):
        url = row.get("url")
        if url:
            rows_by_url.setdefault(str(url), []).append(row)
    hierarchy = {str(row.get("url")): row for row in _read_jsonl(hierarchy_path) if row.get("url")}
    archive_payloads: dict[str, dict] = {}
    try:
        import source_archive
        for index_row in source_archive._index_rows():
            payload = source_archive._read_archive_file(ROOT / index_row["archive_path"])
            if payload and payload.get("url"):
                archive_payloads[str(payload["url"])] = payload
    except (ImportError, OSError, ValueError, KeyError):
        archive_payloads = {}
    for url in archive_payloads:
        rows_by_url.setdefault(url, [])
    temporary = path.with_name(path.name + ".tmp")
    temporary.unlink(missing_ok=True)
    connection = _connect(temporary)
    try:
        _schema(connection)
        connection.execute("BEGIN IMMEDIATE")
        total = Counter()
        for url in sorted(rows_by_url):
            rows = sorted(rows_by_url[url], key=lambda row: (row.get("source_order", 0), row.get("id", "")))
            archive_payload = archive_payloads.get(url, {})
            extracted = archive_payload.get("extracted") or {}
            first = next((row for row in rows if row.get("source_kind") == "direct_vedabase"), rows[0] if rows else {})
            hierarchy_row = hierarchy.get(url, {})
            page = {
                "url": url, "archive_key": hashlib.sha256(url.encode()).hexdigest(),
                "work_id": first.get("work_id"), "title": first.get("title") or extracted.get("title"),
                "page_type": ("verse" if first.get("section_type") in {"original", "bengali", "transliteration", "synonyms", "translation", "purport"}
                              else "prose" if rows else "navigation"),
                "raw_sha256": first.get("raw_sha256") or archive_payload.get("raw_sha256", ""),
                "retrieved_at": first.get("ingested_at") or archive_payload.get("retrieved_at"),
                "parser_version": first.get("parser_version") or archive_payload.get("parser_version"),
                "source_kind": first.get("source_kind") or archive_payload.get("source_kind", "navigation_or_catalog"),
                "status": "completed", "completed_at": first.get("ingested_at"),
            }
            links = hierarchy_row.get("children") or extracted.get("links") or []
            blocks = extracted.get("blocks") or []
            result = _commit_page_connection(connection, page, rows, links, blocks)
            total.update({key: result[key] for key in ("passages", "unique_content_added", "duplicate_content_avoided")})
        connection.execute("INSERT OR REPLACE INTO metadata(key,value) VALUES('schema_version',?)", (SCHEMA_VERSION,))
        connection.execute("INSERT OR REPLACE INTO metadata(key,value) VALUES('built_at',?)", (_now(),))
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
    path.parent.mkdir(parents=True, exist_ok=True)
    os.replace(temporary, path)
    return {"status": "built", "pages": len(rows_by_url), "passages": total["passages"],
            "unique_content_added": total["unique_content_added"],
            "duplicate_content_avoided": total["duplicate_content_avoided"],
            "runtime_seconds": round(time.perf_counter() - started, 3), "stats": stats(path=path)}


def export_jsonl(output: Path, *, path: Path = DB_PATH) -> dict:
    connection = _connect(path)
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = output.with_name(output.name + ".tmp")
        with temporary.open("w", encoding="utf-8", newline="\n") as handle:
            rows = connection.execute(
                """SELECT p.*,t.content FROM passages p JOIN texts t ON t.text_hash=p.text_hash ORDER BY p.id"""
            )
            for row in rows:
                handle.write(json.dumps(_row_to_passage(row), ensure_ascii=False, sort_keys=True) + "\n")
        os.replace(temporary, output)
        return {"status": "complete", "output": str(output), "rows": stats(path=path)["passages"]}
    finally:
        connection.close()


def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "verify", "stats", "search", "lookup", "export"))
    parser.add_argument("query", nargs="?")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--output", default=None)
    parser.add_argument("--passage-id", default=None)
    parser.add_argument("--book", default=None)
    parser.add_argument("--chapter", default=None)
    parser.add_argument("--reference", default=None)
    parser.add_argument("--section-type", default=None)
    parser.add_argument("--url", default=None)
    parser.add_argument("--content-hash", default=None)
    args = parser.parse_args()
    if args.command == "build":
        result = build_from_corpus(force=args.force)
    elif args.command == "verify":
        result = verify()
        _write_json(VERIFICATION_PATH, result)
    elif args.command == "stats":
        result = stats()
        _write_json(STATS_PATH, result)
    elif args.command == "search":
        result = {"status": "complete", "query": args.query or "", "rows": search(args.query or "", args.limit)}
    elif args.command == "lookup":
        result = {"status": "complete", "rows": find(passage_id=args.passage_id, book=args.book,
                    chapter=args.chapter, reference=args.reference, section_type=args.section_type,
                    url=args.url, content_hash=args.content_hash, limit=args.limit)}
    else:
        result = export_jsonl(Path(args.output or (ROOT / "corpus" / "source_store_export.jsonl")))
    print(json.dumps(result, ensure_ascii=True, sort_keys=True))


if __name__ == "__main__":
    _main()
