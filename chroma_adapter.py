"""Read-only adapter for the supplied ChromaDB SQLite corpus.

The adapter intentionally uses SQLite's read-only URI mode. It does not open
Chroma's client, rebuild embeddings, or modify the source database. Legacy
records are retained verbatim in ``corpus/chroma_records.jsonl`` and a
normalized representation is merged into the existing canonical passage
registry used by ``pipeline.py``.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from pipeline import BASE, ROOT, canonical_url, normalize_surface, read_jsonl, sha, write_json, write_jsonl


DEFAULT_DB = Path(r"C:\Users\vedan\Python\GooglePlugin\chroma_db\chroma.sqlite3")
IMPORT_VERSION = "0.1.0"


def _value(row: sqlite3.Row) -> object:
    for key in ("string_value", "int_value", "float_value", "bool_value"):
        value = row[key]
        if value is not None:
            return bool(value) if key == "bool_value" else value
    return None


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", normalize_surface(value)).strip("-")


def _inventory_maps() -> tuple[dict[str, dict], dict[str, dict]]:
    data = json.loads((ROOT / "inventory.json").read_text(encoding="utf-8"))
    by_slug = {w["slug"]: w for w in data["works"]}
    by_title = {normalize_surface(w["title"]): w for w in data["works"]}
    aliases = {
        "bhagavad gita": "bg",
        "srimad bhagavatam": "sb",
        "sri isopanisad": "iso",
        "sri isopanisad": "iso",
        "nectar of devotion": "nod",
    }
    for title, slug in aliases.items():
        if slug in by_slug:
            by_title[title] = by_slug[slug]
    return by_slug, by_title


def _book_info(collection: str, metadata: dict, by_slug: dict, by_title: dict) -> dict:
    if collection == "bhagavad-gita":
        return {"slug": "bg", "title": "Bhagavad-gītā As It Is", "canto": None}
    match = re.fullmatch(r"srimad-bhagavatam_canto_(\d+)", collection)
    if match:
        return {"slug": "sb", "title": "Śrīmad-Bhāgavatam", "canto": int(match.group(1))}
    title = str(metadata.get("book_title") or "").strip()
    known = by_title.get(normalize_surface(title))
    if known:
        return {"slug": known["slug"], "title": known["title"], "canto": None}
    return {"slug": "legacy-" + _slug(title or collection), "title": title or collection, "canto": None}


def _canonical_ref(book: dict, metadata: dict) -> str:
    chapter = _chapter_value(book, metadata)
    verse = str(metadata.get("verse_num") or "").strip()
    if book["slug"] == "bg" and chapter and verse:
        return f"BG {chapter}.{verse}"
    if book["slug"] == "sb" and book["canto"] is not None and chapter and verse:
        return f"SB {book['canto']}.{chapter}.{verse}"
    if book["slug"] == "iso" and verse:
        return f"ISO {verse}"
    if chapter:
        return f"{book['slug']} chapter {chapter}"
    return f"{book['slug']} unresolved"


def _reconstructed_url(book: dict, metadata: dict) -> str | None:
    chapter = _chapter_value(book, metadata)
    verse = str(metadata.get("verse_num") or "").strip()
    if book["slug"] == "bg" and chapter and verse:
        return f"{BASE}/en/library/bg/{chapter}/{verse}/"
    if book["slug"] == "sb" and book["canto"] is not None and chapter and verse:
        return f"{BASE}/en/library/sb/{book['canto']}/{chapter}/{verse}/"
    if book["slug"] == "iso" and verse:
        return f"{BASE}/en/library/iso/{verse}/"
    if chapter and book["slug"].startswith("legacy-") is False:
        return f"{BASE}/en/library/{book['slug']}/{chapter}/"
    return None


def _chapter_value(book: dict, metadata: dict) -> str:
    chapter = str(metadata.get("chapter_num") or "").strip()
    if book["slug"] == "sb" and book["canto"] is not None:
        prefix = str(book["canto"]) + "."
        if chapter.startswith(prefix):
            return chapter[len(prefix):]
    return chapter


def _expand_numbers(value: object) -> list[int]:
    if value is None:
        return []
    numbers = []
    for part in str(value).split(","):
        token = part.strip()
        if not token:
            continue
        try:
            if "-" in token:
                start, end = token.split("-", 1)
                numbers.extend(range(int(start), int(end) + 1))
            else:
                numbers.append(int(token))
        except ValueError:
            continue
    return sorted(set(numbers))


def _split_document(collection: str, doc: str, metadata: dict, record_id: str, book: dict) -> list[dict]:
    kind = str(metadata.get("type") or "").strip().casefold()
    canonical_ref = _canonical_ref(book, metadata)
    source_url = _reconstructed_url(book, metadata)
    url_status = "reconstructed" if source_url else "unresolved"
    base = {"legacy_record_id": record_id, "collection": collection,
            "canonical_ref": canonical_ref, "source_url": source_url,
            "source_url_status": url_status, "book_title": book["title"],
            "chapter_num": metadata.get("chapter_num"), "verse_num": metadata.get("verse_num"),
            "legacy_type": metadata.get("type"), "legacy_metadata": metadata}
    if kind == "core verse":
        parts = doc.split("\n\n", 1)
        rows = []
        if parts and parts[0].strip():
            rows.append(dict(base, section_type="translation", content=parts[0].strip(),
                             normalization_status="separated_core_translation"))
        if len(parts) == 2 and parts[1].strip():
            rows.append(dict(base, section_type="synonyms", content=parts[1].strip(),
                             normalization_status="separated_core_synonyms"))
        if not rows:
            rows.append(dict(base, section_type="unresolved_core", content=doc,
                             normalization_status="unresolved_core_boundary"))
        return rows
    if kind == "purport":
        match = re.match(r"^Context:\s*(.*?)\s*\|\s*Purport:\s*(.*)$", doc, re.DOTALL)
        if match:
            return [dict(base, section_type="purport", content=match.group(2).strip(),
                         context_text=match.group(1).strip(), normalization_status="separated_context")]
        return [dict(base, section_type="purport", content=doc,
                     context_text=None, normalization_status="unresolved_context_boundary")]
    return [dict(base, section_type="prose", content=doc,
                 normalization_status="legacy_non_verse")]


def import_chroma(db_path: str | Path = DEFAULT_DB) -> dict:
    db_path = Path(db_path)
    if not db_path.exists():
        raise FileNotFoundError(db_path)
    by_slug, by_title = _inventory_maps()
    uri = "file:" + db_path.as_posix() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    collections = [dict(row) for row in conn.execute("select id,name,dimension,database_id from collections order by name")]
    query = """
        select e.id as row_id, e.embedding_id, e.segment_id,
               col.name as collection, md.key, md.string_value,
               md.int_value, md.float_value, md.bool_value
        from embeddings e
        join segments s on s.id=e.segment_id
        join collections col on col.id=s.collection
        join embedding_metadata md on md.id=e.id
        order by e.id, md.key
    """
    records = {}
    for row in conn.execute(query):
        record = records.setdefault(row["row_id"], {"id": row["embedding_id"],
            "row_id": row["row_id"], "segment_id": row["segment_id"],
            "collection": row["collection"], "metadata": {}})
        record["metadata"][row["key"]] = _value(row)
    conn.close()

    raw_rows = []
    normalized = []
    duplicates = []
    conflicts = []
    seen_keys = {}
    collection_counts = Counter()
    book_counts = Counter()
    normalized_book_counts = Counter()
    unique_refs = defaultdict(set)
    unique_item_ids = defaultdict(set)
    for record in records.values():
        metadata = record["metadata"]
        doc = metadata.get("chroma:document")
        if not isinstance(doc, str) or not doc.strip():
            continue
        record_hash = sha(doc)
        book = _book_info(record["collection"], metadata, by_slug, by_title)
        original = {"id": "chroma-record:" + record["id"], "database_row_id": record["row_id"],
                    "embedding_id": record["id"], "segment_id": record["segment_id"],
                    "collection": record["collection"], "metadata": metadata,
                    "document": doc, "document_sha256": record_hash,
                    "source_database": str(db_path), "import_version": IMPORT_VERSION}
        raw_rows.append(original)
        collection_counts[record["collection"]] += 1
        book_counts[book["slug"]] += 1
        chapter = _chapter_value(book, metadata)
        for verse_number in _expand_numbers(metadata.get("verse_num")):
            if book["slug"] == "bg":
                unique_item_ids[book["slug"]].add(f"bg-ch{chapter}-v{verse_number}")
            elif book["slug"] == "sb" and book["canto"] is not None:
                unique_item_ids[book["slug"]].add(f"sb-c{book['canto']}-ch{chapter}-v{verse_number}")
            elif book["slug"] == "iso":
                unique_item_ids[book["slug"]].add(f"iso-mantra-{verse_number}")
        if book["slug"] not in {"bg", "sb", "iso"} and chapter:
            unique_item_ids[book["slug"]].add(f"{book['slug']}-ch{chapter}")
        for part_no, row in enumerate(_split_document(record["collection"], doc, metadata, record["id"], book), 1):
            key = (book["slug"], row["canonical_ref"], row["section_type"], metadata.get("paragraph"))
            unique_refs[book["slug"]].add(row["canonical_ref"])
            normalized_book_counts[book["slug"]] += 1
            content_hash = sha(row["content"])
            if key in seen_keys:
                if seen_keys[key] == content_hash:
                    duplicates.append({"key": list(key), "record_id": record["id"], "duplicate_of": raw_rows[-1]["id"]})
                else:
                    conflicts.append({"key": list(key), "record_id": record["id"],
                                      "existing_hash": seen_keys[key], "new_hash": content_hash})
            else:
                seen_keys[key] = content_hash
            passage_key = ":".join([book["slug"], _slug(row["canonical_ref"]), row["section_type"],
                                     str(metadata.get("paragraph") or part_no)])
            normalized.append({"id": "passage:chroma:" + passage_key,
                               "work_id": "work:vedabase:" + book["slug"],
                               "edition_id": "edition:vedabase:" + book["slug"] + ":unknown",
                               "edition_status": "unknown", "url": row["source_url"],
                               "url_status": row["source_url_status"], "title": book["title"],
                               "reference": row["canonical_ref"], "canonical_ref": row["canonical_ref"],
                               "hierarchy": [book["title"], row["canonical_ref"]],
                               "language": "en", "section_type": row["section_type"],
                               "source_order": part_no, "anchor": "chroma:" + record["id"],
                               "content": row["content"], "text_sha256": content_hash,
                               "raw_sha256": record_hash, "ingested_at": datetime.now(timezone.utc).isoformat(),
                               "parser_version": "chroma_adapter:" + IMPORT_VERSION,
                               "rights_policy": "local_only_scope_unconfirmed", "status": "imported",
                               "source_kind": "existing_chromadb", "legacy_record_id": record["id"],
                               "source_ref": row.get("legacy_metadata", {}).get("source_ref"),
                               "normalization_status": row["normalization_status"],
                               "context_text": row.get("context_text"),
                               "missing_fields": ["verified_edition", "verified_source_url"]})

    passage_path = ROOT / "corpus" / "passages.jsonl"
    existing = {row["id"]: row for row in read_jsonl(passage_path)} if passage_path.exists() else {}
    # Remove only derived rows from an earlier adapter run whose title alias was
    # incomplete. The source database itself is never changed.
    existing = {key: row for key, row in existing.items()
                if row.get("source_kind") != "existing_chromadb"
                and row.get("work_id") != "work:vedabase:legacy-nectar-of-devotion"}
    conflicts_with_existing = []
    for row in normalized:
        old = existing.get(row["id"])
        if old and old.get("text_sha256") != row["text_sha256"]:
            conflicts_with_existing.append({"id": row["id"], "existing_hash": old.get("text_sha256"),
                                            "new_hash": row["text_sha256"]})
            continue
        existing[row["id"]] = row
    write_jsonl(ROOT / "corpus" / "passages.jsonl", list(existing.values()))
    write_jsonl(ROOT / "corpus" / "chroma_records.jsonl", raw_rows)
    checkpoint_counts = {}
    checkpoint_path = Path(r"C:\Users\vedan\Python\GooglePlugin\server\scraped_verses.json")
    if checkpoint_path.exists():
        try:
            checkpoint_ids = json.loads(checkpoint_path.read_text(encoding="utf-8"))
            checkpoint_counts = dict(Counter(str(item).split("-", 1)[0] for item in checkpoint_ids))
        except (OSError, json.JSONDecodeError):
            checkpoint_counts = {}
    missing_slugs = sorted(set(by_slug) - set(book_counts))
    book_reconciliation = {}
    checkpoint_ids_by_slug = defaultdict(set)
    if checkpoint_path.exists():
        try:
            for item in json.loads(checkpoint_path.read_text(encoding="utf-8")):
                checkpoint_ids_by_slug[str(item).split("-", 1)[0]].add(str(item))
        except (OSError, json.JSONDecodeError):
            pass
    for slug in sorted(set(book_counts) | set(by_slug)):
        missing_checkpoint_ids = sorted(checkpoint_ids_by_slug[slug] - unique_item_ids.get(slug, set()))
        extra_import_ids = sorted(unique_item_ids.get(slug, set()) - checkpoint_ids_by_slug[slug])
        book_reconciliation[slug] = {"raw_records": book_counts.get(slug, 0),
            "normalized_sections": normalized_book_counts.get(slug, 0),
            "unique_canonical_references": len(unique_refs.get(slug, set())),
            "unique_individual_item_ids": len(unique_item_ids.get(slug, set())),
            "checkpoint_reference_count": checkpoint_counts.get(slug, 0),
            "missing_checkpoint_ids": missing_checkpoint_ids[:1000],
            "extra_import_ids": extra_import_ids[:1000],
            "status": "available" if slug in book_counts else "missing_from_chromadb"}
    report = {"import_version": IMPORT_VERSION, "source_database": str(db_path),
              "source_database_sha256": sha(db_path.read_bytes()),
              "imported_at": datetime.now(timezone.utc).isoformat(),
              "collection_count": len(collections), "collections": collections,
              "stored_record_count": len(records), "raw_record_count": len(raw_rows),
              "normalized_passage_count": len(normalized), "merged_passage_count": len(existing),
              "collection_counts": dict(collection_counts), "book_counts": dict(book_counts),
              "available_book_count": len(book_counts), "missing_inventory_slugs": missing_slugs,
              "checkpoint_path": str(checkpoint_path), "checkpoint_counts": checkpoint_counts,
              "book_reconciliation": book_reconciliation,
              "duplicate_count": len(duplicates), "conflict_count": len(conflicts) + len(conflicts_with_existing),
              "duplicate_records": duplicates[:1000], "conflicts": conflicts[:1000],
              "conflicts_with_existing": conflicts_with_existing[:1000],
              "unresolved_url_count": sum(row["url"] is None for row in normalized),
              "normalization_counts": dict(Counter(row["normalization_status"] for row in normalized)),
              "source_kind": "existing_chromadb_read_only"}
    write_json(ROOT / "reports" / "chroma_import.json", report)
    write_json(ROOT / "corpus" / "chroma_checkpoint.json", {"source_database_sha256": report["source_database_sha256"],
        "raw_record_count": len(raw_rows), "normalized_passage_count": len(normalized),
        "merged_passage_count": len(existing), "completed_at": report["imported_at"]})
    return {k: report[k] for k in ("collection_count", "stored_record_count", "raw_record_count",
                                   "normalized_passage_count", "merged_passage_count", "duplicate_count",
                                   "conflict_count", "unresolved_url_count")}
