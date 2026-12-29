"""Build and read the lossless extracted Vedabase source archive.

The crawler's HTML cache is an acquisition artifact.  The extracted source
archive is the durable local source layer used for evidence verification and
reproducible downstream work.  It keeps the canonical section text, source
URL, raw-page hash, parser metadata, links and stable passage identifiers.  A
verified archive can therefore serve a page locally after the HTML payload is
removed; no network request is needed for validation or re-ingestion of an
already acquired page.

The archive deliberately does *not* claim to be the original HTML bytes.  The
original byte hash is retained and every extracted section is independently
hashed.  Exact byte-level HTML replay remains a separate, optional retention
choice; graph evidence replay uses this archive and the canonical corpus.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import html
import json
import os
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
ARCHIVE_ROOT = ROOT / "data" / "source_archive"
PAGES_ROOT = ARCHIVE_ROOT / "pages"
INDEX_PATH = ARCHIVE_ROOT / "index.jsonl"
MANIFEST_PATH = ARCHIVE_ROOT / "manifest.json"
VERIFICATION_PATH = ROOT / "reports" / "source_archive_verification.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_text(text: str) -> str:
    return _sha256_bytes(text.encode("utf-8"))


def _canonical_bytes(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def _canonical_sha(value: object) -> str:
    return _sha256_bytes(_canonical_bytes(value))


def _read_json(path: Path, default: object = None) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _write_gzip_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = _canonical_bytes(value)
    compressed = gzip.compress(encoded, compresslevel=9, mtime=0)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(compressed)
    os.replace(temporary, path)


def archive_key(url: str) -> str:
    """Return the stable content-addressed key used for a source URL."""
    return hashlib.sha256(url.encode("utf-8")).hexdigest()


def _read_jsonl(path: Path):
    if not path.exists():
        return
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSON at {path}:{line_number}: {exc}") from exc


def _load_corpus_by_url() -> dict[str, list[dict]]:
    """Load direct Vedabase rows grouped by URL for archive construction.

    This is a bounded one-time build operation.  It only retains direct source
    rows, not Chroma-derived rows, and never rewrites the authoritative corpus.
    """
    grouped: dict[str, list[dict]] = defaultdict(list)
    path = ROOT / "corpus" / "passages.jsonl"
    for row in _read_jsonl(path) or ():
        if row.get("source_kind") != "direct_vedabase":
            continue
        url = row.get("url")
        if url:
            grouped[str(url)].append(row)
    for rows in grouped.values():
        rows.sort(key=lambda row: (row.get("source_order", 0), row.get("id", "")))
    return dict(grouped)


def _raw_payload(cache_key: str) -> tuple[bytes | None, str]:
    cache = ROOT / "cache"
    raw = cache / f"{cache_key}.html"
    compressed = cache / f"{cache_key}.html.gz"
    if raw.exists():
        return raw.read_bytes(), "html"
    if compressed.exists():
        return gzip.decompress(compressed.read_bytes()), "gzip"
    return None, "missing"


def _navigation_extract(raw: bytes, url: str) -> tuple[str | None, list[dict], list[dict]]:
    """Extract reusable page text and links for pages without corpus rows."""
    soup = BeautifulSoup(raw, "html.parser")
    main = soup.find("main") or soup
    heading = main.find("h1")
    title = heading.get_text(" ", strip=True) if heading else None
    links = []
    for anchor in main.find_all("a", href=True):
        href = str(anchor.get("href"))
        parsed = urlparse(href)
        if parsed.scheme and parsed.netloc:
            href = parsed.path + (("?" + parsed.query) if parsed.query else "")
        links.append({"href": href, "text": anchor.get_text(" ", strip=True)})
    blocks = []
    for index, body in enumerate(main.select("div.copy[id], div.copy"), 1):
        text = body.get_text("\n", strip=True)
        if not text:
            continue
        blocks.append({"id": body.get("id") or f"archive-block-{index:04d}", "text": text,
                       "text_sha256": _sha256_text(text), "class": list(body.get("class") or [])})
    if not blocks:
        text = main.get_text("\n", strip=True)
        if text:
            blocks.append({"id": "archive-main", "text": text,
                           "text_sha256": _sha256_text(text), "class": []})
    return title, links, blocks


def _section_projection(row: dict) -> dict:
    """Keep all source/evidence fields needed to reproduce canonical rows."""
    # A full canonical row is intentionally retained.  Registry and graph
    # records refer to these exact IDs, hashes and metadata fields.
    return dict(row)


def _page_payload(metadata: dict, raw: bytes, source_rows: list[dict],
                  supplemental_blocks: list[dict] | None = None,
                  navigation_links: list[dict] | None = None) -> dict:
    url = str(metadata["url"])
    title = source_rows[0].get("title") if source_rows else None
    links: list[dict] = []
    blocks: list[dict] = []
    if not source_rows:
        title, links, blocks = _navigation_extract(raw, url)
    elif raw:
        # Links are useful for deterministic navigation replay, but do not
        # retain markup.  Section text remains sourced from corpus rows.
        _, links, _ = _navigation_extract(raw, url)
        blocks = list(supplemental_blocks or [])
    if navigation_links is not None:
        links = list(navigation_links)
    sections = [_section_projection(row) for row in source_rows]
    extracted = {"title": title, "sections": sections, "blocks": blocks, "links": links}
    return {
        "schema_version": "source-archive-v1",
        "archive_key": archive_key(url),
        "url": url,
        "raw_sha256": str(metadata["sha256"]),
        "retrieved_at": metadata.get("retrieved_at"),
        "etag": metadata.get("etag"),
        "last_modified": metadata.get("last_modified"),
        "parser_version": source_rows[0].get("parser_version") if source_rows else None,
        "extracted_at": _now(),
        "source_kind": "direct_vedabase" if source_rows else "navigation_or_catalog",
        "extracted": extracted,
        "extracted_sha256": _canonical_sha(extracted),
    }


def _index_row(payload: dict, archive_path: Path) -> dict:
    extracted = payload["extracted"]
    return {
        "schema_version": payload["schema_version"],
        "archive_key": payload["archive_key"],
        "url": payload["url"],
        "raw_sha256": payload["raw_sha256"],
        "extracted_sha256": payload["extracted_sha256"],
        "archive_path": str(archive_path.relative_to(ROOT)).replace("\\", "/"),
        "section_count": len(extracted.get("sections", [])),
        "block_count": len(extracted.get("blocks", [])),
        "link_count": len(extracted.get("links", [])),
        "source_kind": payload.get("source_kind"),
    }


def _persist_index(index_rows: list[dict], *, metadata_pages_seen: int | None = None,
                   reused_pages: int = 0, missing_payloads: list[dict] | None = None,
                   started: float | None = None) -> dict:
    """Atomically persist the archive index and manifest.

    This small page-level commit primitive lets source-only acquisition add a
    verified page without rebuilding the graph or rescanning every raw cache
    payload.  ``build_archive`` still performs the complete reconciliation
    operation; this helper is deliberately limited to archive state.
    """
    rows = sorted(index_rows, key=lambda row: row.get("url", ""))
    index_bytes = b"".join(_canonical_bytes(row) for row in rows)
    temporary = INDEX_PATH.with_name(INDEX_PATH.name + ".tmp")
    temporary.parent.mkdir(parents=True, exist_ok=True)
    temporary.write_bytes(index_bytes)
    os.replace(temporary, INDEX_PATH)
    manifest = {
        "schema_version": "source-archive-v1",
        "generated_at": _now(),
        "metadata_pages_seen": metadata_pages_seen if metadata_pages_seen is not None else len(rows),
        "archived_pages": len(rows),
        "direct_pages": sum(row.get("source_kind") == "direct_vedabase" for row in rows),
        "navigation_or_catalog_pages": sum(row.get("source_kind") != "direct_vedabase" for row in rows),
        "total_sections": sum(int(row.get("section_count", 0) or 0) for row in rows),
        "total_blocks": sum(int(row.get("block_count", 0) or 0) for row in rows),
        "reused_pages": reused_pages,
        "missing_payloads": missing_payloads or [],
        "index_sha256": _sha256_bytes(index_bytes),
        "archive_root": str(ARCHIVE_ROOT.relative_to(ROOT)).replace("\\", "/"),
        "raw_html_retention": "not_required_for_extracted_replay",
        "runtime_seconds": round(time.perf_counter() - started, 3) if started is not None else 0.0,
    }
    _write_json(MANIFEST_PATH, manifest)
    return manifest


def verify_payload(payload: dict, source_rows: list[dict] | None = None) -> dict:
    """Verify one extracted page without invoking graph validation."""
    failures: list[dict] = []
    extracted = payload.get("extracted") or {}
    if payload.get("extracted_sha256") != _canonical_sha(extracted):
        failures.append({"error": "extracted_hash_mismatch"})
    by_id = {row.get("id"): row for row in (source_rows or [])}
    archived_ids = {section.get("id") for section in extracted.get("sections", [])}
    if source_rows and archived_ids != set(by_id):
        failures.append({"error": "source_section_identity_set_mismatch",
                         "missing": sorted(set(by_id) - archived_ids)[:100],
                         "unexpected": sorted(archived_ids - set(by_id))[:100]})
    for section in extracted.get("sections", []):
        passage_id = section.get("id")
        if _sha256_text(section.get("content", "")) != section.get("text_sha256"):
            failures.append({"passage_id": passage_id, "error": "text_hash_mismatch"})
        source = by_id.get(passage_id)
        if source is None:
            failures.append({"passage_id": passage_id, "error": "source_section_missing"})
            continue
        for key in ("url", "raw_sha256", "text_sha256"):
            if section.get(key) != source.get(key):
                failures.append({"passage_id": passage_id, "error": f"{key}_mismatch"})
    for block in extracted.get("blocks", []):
        if block.get("text_sha256") and _sha256_text(block.get("text", "")) != block.get("text_sha256"):
            failures.append({"block_id": block.get("id"), "error": "block_text_hash_mismatch"})
    return {"status": "passed" if not failures else "failed", "failure_count": len(failures),
            "failures": failures}


def _replace_existing_sections(payload: dict, source_rows: list[dict]) -> dict:
    """Repair an archive page from retained canonical rows after raw purge."""
    repaired = dict(payload)
    extracted = dict(payload.get("extracted") or {})
    extracted["sections"] = [_section_projection(row) for row in source_rows]
    repaired["extracted"] = extracted
    repaired["parser_version"] = source_rows[0].get("parser_version") if source_rows else payload.get("parser_version")
    repaired["extracted_at"] = _now()
    repaired["extracted_sha256"] = _canonical_sha(extracted)
    return repaired


def reconcile_corpus_provenance() -> dict:
    """Reconcile page hashes with the current direct corpus rows.

    A source page can be fetched more than once while older workers are being
    recovered.  If the extracted section text is identical but a later direct
    corpus row carries a different raw-page hash, retain the latest corpus
    hash and preserve the superseded hash in the archive payload.  Rewrites
    are refused when section identities or text hashes differ, because that
    requires a separate source review rather than a provenance repair.
    """
    started = time.perf_counter()
    grouped = _load_corpus_by_url()
    index_rows = _index_rows()
    rows_by_url = {row.get("url"): row for row in index_rows if row.get("url")}
    repaired: list[dict] = []
    failures: list[dict] = []
    for url, source_rows in grouped.items():
        index_row = rows_by_url.get(url)
        if not index_row:
            failures.append({"url": url, "error": "archive_index_missing"})
            continue
        archive_path = ROOT / index_row["archive_path"]
        payload = _read_archive_file(archive_path)
        if not payload:
            failures.append({"url": url, "error": "archive_payload_missing_or_invalid"})
            continue
        archived_sections = {section.get("id"): section
                             for section in (payload.get("extracted") or {}).get("sections", [])}
        current_sections = {row.get("id"): row for row in source_rows}
        if set(archived_sections) != set(current_sections):
            failures.append({"url": url, "error": "section_identity_mismatch"})
            continue
        content_failures = []
        for passage_id, source in current_sections.items():
            archived = archived_sections[passage_id]
            if (archived.get("text_sha256") != source.get("text_sha256") or
                    archived.get("content") != source.get("content")):
                content_failures.append(passage_id)
        if content_failures:
            failures.append({"url": url, "error": "section_content_mismatch",
                             "passage_ids": content_failures[:100]})
            continue
        raw_hashes = {str(row.get("raw_sha256")) for row in source_rows if row.get("raw_sha256")}
        if len(raw_hashes) > 1:
            failures.append({"url": url, "error": "multiple_direct_raw_hashes",
                             "raw_sha256": sorted(raw_hashes)})
            continue
        if not raw_hashes:
            continue
        current_raw = next(iter(raw_hashes))
        if payload.get("raw_sha256") == current_raw:
            continue
        prior_raw = payload.get("raw_sha256")
        repaired_payload = _replace_existing_sections(payload, source_rows)
        repaired_payload["raw_sha256"] = current_raw
        repaired_payload["retrieved_at"] = max(
            (row.get("ingested_at") for row in source_rows if row.get("ingested_at")),
            default=payload.get("retrieved_at"),
        )
        history = list(payload.get("raw_sha256_history") or [])
        for value in (prior_raw, current_raw):
            if value and value not in history:
                history.append(value)
        repaired_payload["raw_sha256_history"] = history
        _write_gzip_json(archive_path, repaired_payload)
        new_index = _index_row(repaired_payload, archive_path)
        rows_by_url[url] = new_index
        repaired.append({"url": url, "previous_raw_sha256": prior_raw,
                         "current_raw_sha256": current_raw,
                         "section_count": len(source_rows)})
    if repaired:
        _persist_index(list(rows_by_url.values()), metadata_pages_seen=len(rows_by_url),
                       reused_pages=len(rows_by_url) - len(repaired), started=started)
    return {
        "schema_version": "source-archive-provenance-reconciliation-v1",
        "status": "passed" if not failures else "failed",
        "repaired_pages": len(repaired),
        "repaired_sections": sum(row["section_count"] for row in repaired),
        "failure_count": len(failures),
        "failures": failures[:1000],
        "repairs": repaired,
        "runtime_seconds": round(time.perf_counter() - started, 3),
    }


def store_page(metadata: dict, raw: bytes, source_rows: list[dict], *, overwrite: bool = False,
               supplemental_blocks: list[dict] | None = None,
               navigation_links: list[dict] | None = None) -> dict:
    """Persist one extracted page and atomically upsert its archive index row."""
    started = time.perf_counter()
    payload = _page_payload(metadata, raw, source_rows, supplemental_blocks, navigation_links)
    archive_path = PAGES_ROOT / f"{payload['archive_key']}.json.gz"
    existing = None if overwrite or not archive_path.exists() else _read_archive_file(archive_path)
    reused = bool(existing and existing.get("raw_sha256") == payload.get("raw_sha256") and
                  existing.get("extracted_sha256") == payload.get("extracted_sha256"))
    if not reused:
        _write_gzip_json(archive_path, payload)
    else:
        payload = existing
    verification = verify_payload(payload, source_rows)
    if verification["status"] != "passed":
        raise ValueError(f"source archive page verification failed: {verification['failures'][:3]}")
    rows_by_url = {row.get("url"): row for row in _index_rows() if row.get("url")}
    rows_by_url[payload["url"]] = _index_row(payload, archive_path)
    manifest = _persist_index(
        list(rows_by_url.values()),
        metadata_pages_seen=len(list((ROOT / "cache").glob("*.json"))),
        reused_pages=1 if reused else 0,
        started=started,
    )
    return {"payload": payload, "index": rows_by_url[payload["url"]],
            "manifest": manifest, "reused": reused, "verification": verification}


def build_archive(*, overwrite: bool = False) -> dict:
    """Materialize one extracted record per acquired source metadata page."""
    started = time.perf_counter()
    metadata_paths = sorted((ROOT / "cache").glob("*.json"))
    grouped = _load_corpus_by_url()
    PAGES_ROOT.mkdir(parents=True, exist_ok=True)
    index_rows: list[dict] = []
    missing: list[dict] = []
    sections = 0
    blocks = 0
    reused = 0
    for metadata_path in metadata_paths:
        metadata = _read_json(metadata_path)
        if not isinstance(metadata, dict) or not metadata.get("url") or not metadata.get("sha256"):
            continue
        url = str(metadata["url"])
        key = archive_key(url)
        archive_path = PAGES_ROOT / f"{key}.json.gz"
        existing = None if overwrite or not archive_path.exists() else _read_archive_file(archive_path)
        if existing and existing.get("raw_sha256") == str(metadata["sha256"]):
            current_rows = grouped.get(url, [])
            archived_ids = {section.get("id") for section in (existing.get("extracted") or {}).get("sections", [])}
            current_ids = {row.get("id") for row in current_rows}
            if current_rows and archived_ids != current_ids:
                payload = _replace_existing_sections(existing, current_rows)
                _write_gzip_json(archive_path, payload)
            else:
                payload = existing
                reused += 1
        else:
            raw, _ = _raw_payload(metadata_path.stem)
            if raw is None:
                missing.append({"url": url, "raw_sha256": metadata["sha256"], "reason": "cache_payload_missing"})
                continue
            payload = _page_payload(metadata, raw, grouped.get(url, []))
            _write_gzip_json(archive_path, payload)
        row = _index_row(payload, archive_path)
        index_rows.append(row)
        sections += row["section_count"]
        blocks += row["block_count"]
    index_rows.sort(key=lambda row: row["url"])
    index_bytes = b"".join(_canonical_bytes(row) for row in index_rows)
    temporary = INDEX_PATH.with_name(INDEX_PATH.name + ".tmp")
    temporary.parent.mkdir(parents=True, exist_ok=True)
    temporary.write_bytes(index_bytes)
    os.replace(temporary, INDEX_PATH)
    manifest = {
        "schema_version": "source-archive-v1",
        "generated_at": _now(),
        "metadata_pages_seen": len(metadata_paths),
        "archived_pages": len(index_rows),
        "direct_pages": sum(row["source_kind"] == "direct_vedabase" for row in index_rows),
        "navigation_or_catalog_pages": sum(row["source_kind"] != "direct_vedabase" for row in index_rows),
        "total_sections": sections,
        "total_blocks": blocks,
        "reused_pages": reused,
        "missing_payloads": missing,
        "index_sha256": _sha256_bytes(index_bytes),
        "archive_root": str(ARCHIVE_ROOT.relative_to(ROOT)).replace("\\", "/"),
        "raw_html_retention": "not_required_for_extracted_replay",
        "runtime_seconds": round(time.perf_counter() - started, 3),
    }
    _write_json(MANIFEST_PATH, manifest)
    return manifest


def _read_archive_file(path: Path) -> dict | None:
    try:
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            value = json.load(handle)
        return value if isinstance(value, dict) else None
    except (OSError, gzip.BadGzipFile, json.JSONDecodeError):
        return None


def _index_rows() -> list[dict]:
    return list(_read_jsonl(INDEX_PATH) or ())


def _corpus_source_check(rows: list[dict]) -> tuple[dict[str, list[dict]], list[dict]]:
    grouped = _load_corpus_by_url()
    failures = []
    archived_ids_by_url: dict[str, set[str]] = defaultdict(set)
    for index_row in rows:
        payload = _read_archive_file(ROOT / index_row["archive_path"])
        if not payload:
            failures.append({"url": index_row.get("url"), "error": "archive_payload_missing_or_invalid"})
            continue
        extracted = payload.get("extracted") or {}
        if _canonical_sha(extracted) != payload.get("extracted_sha256"):
            failures.append({"url": payload.get("url"), "error": "extracted_hash_mismatch"})
        for section in extracted.get("sections", []):
            archived_ids_by_url[str(payload.get("url"))].add(str(section.get("id")))
            if _sha256_text(section.get("content", "")) != section.get("text_sha256"):
                failures.append({"url": payload.get("url"), "passage_id": section.get("id"), "error": "text_hash_mismatch"})
        source_rows = grouped.get(payload.get("url"), [])
        by_id = {row.get("id"): row for row in source_rows}
        for section in extracted.get("sections", []):
            source = by_id.get(section.get("id"))
            if not source:
                failures.append({"url": payload.get("url"), "passage_id": section.get("id"), "error": "corpus_section_missing"})
                continue
            for key in ("text_sha256", "raw_sha256", "url"):
                if section.get(key) != source.get(key):
                    failures.append({"url": payload.get("url"), "passage_id": section.get("id"), "error": f"corpus_{key}_mismatch"})
    for url, source_rows in grouped.items():
        expected_ids = {str(row.get("id")) for row in source_rows if row.get("id")}
        missing_ids = expected_ids - archived_ids_by_url.get(url, set())
        if missing_ids:
            failures.append({"url": url, "error": "corpus_direct_section_missing_from_archive",
                             "missing_passage_ids": sorted(missing_ids)[:100]})
    return grouped, failures


def verify_archive() -> dict:
    """Verify archive records, hashes and correspondence with the corpus."""
    started = time.perf_counter()
    rows = _index_rows()
    failures: list[dict] = []
    seen_urls: set[str] = set()
    seen_keys: set[str] = set()
    raw_hashes: Counter[str] = Counter()
    extracted_hashes: Counter[str] = Counter()
    for row in rows:
        url = row.get("url")
        key = row.get("archive_key")
        if not url or not key or url in seen_urls or key in seen_keys:
            failures.append({"url": url, "error": "duplicate_or_missing_index_identity"})
        seen_urls.add(str(url))
        seen_keys.add(str(key))
        if row.get("raw_sha256"):
            raw_hashes[str(row["raw_sha256"])] += 1
        if row.get("extracted_sha256"):
            extracted_hashes[str(row["extracted_sha256"])] += 1
        archive_path = ROOT / str(row.get("archive_path", ""))
        if not archive_path.exists():
            failures.append({"url": url, "error": "archive_file_missing"})
            continue
        payload = _read_archive_file(archive_path)
        if not payload:
            failures.append({"url": url, "error": "archive_file_invalid"})
            continue
        if payload.get("archive_key") != key or payload.get("raw_sha256") != row.get("raw_sha256"):
            failures.append({"url": url, "error": "index_payload_identity_mismatch"})
        if payload.get("extracted_sha256") != row.get("extracted_sha256"):
            failures.append({"url": url, "error": "index_payload_hash_mismatch"})
    index_bytes = INDEX_PATH.read_bytes() if INDEX_PATH.exists() else b""
    manifest = _read_json(MANIFEST_PATH, {}) or {}
    if manifest.get("index_sha256") != _sha256_bytes(index_bytes):
        failures.append({"error": "manifest_index_hash_mismatch"})
    _, corpus_failures = _corpus_source_check(rows)
    failures.extend(corpus_failures)
    result = {
        "schema_version": "source-archive-verification-v1",
        "generated_at": _now(),
        "status": "passed" if not failures and rows else "failed",
        "index_rows": len(rows),
        "archive_files_checked": len(rows),
        "corpus_correspondence_checked": sum(row.get("section_count", 0) for row in rows),
        "unique_raw_payloads": len(raw_hashes),
        "duplicate_raw_payload_groups": sum(count > 1 for count in raw_hashes.values()),
        "duplicate_raw_payload_records": sum(count - 1 for count in raw_hashes.values() if count > 1),
        "unique_extracted_payloads": len(extracted_hashes),
        "duplicate_extracted_payload_groups": sum(count > 1 for count in extracted_hashes.values()),
        "duplicate_extracted_payload_records": sum(count - 1 for count in extracted_hashes.values() if count > 1),
        "failure_count": len(failures),
        "failures": failures[:1000],
        "runtime_seconds": round(time.perf_counter() - started, 3),
    }
    return result


_INDEX_CACHE: tuple[float, dict[str, dict]] | None = None


def load_archived_page(url: str) -> dict | None:
    """Load one verified extracted page by URL, without network access."""
    global _INDEX_CACHE
    if not INDEX_PATH.exists():
        return None
    stamp = INDEX_PATH.stat().st_mtime
    if _INDEX_CACHE is None or _INDEX_CACHE[0] != stamp:
        _INDEX_CACHE = (stamp, {row["url"]: row for row in _index_rows() if row.get("url")})
    row = _INDEX_CACHE[1].get(url)
    if not row:
        return None
    payload = _read_archive_file(ROOT / row["archive_path"])
    return payload if payload and payload.get("raw_sha256") == row.get("raw_sha256") else None


def _class_for_section(section_type: str) -> str:
    return {
        "original": "av-devanagari",
        "bengali": "av-bengali",
        "transliteration": "av-verse_text",
        "synonyms": "av-synonyms",
        "translation": "av-translation",
        "purport": "av-purport",
    }.get(section_type, "av-purport")


def render_archived_html(payload: dict) -> bytes:
    """Render a parser-compatible local representation of an archive record.

    This is intentionally a synthetic representation: it is sufficient for
    the deterministic parser and navigation routines, while the archive's
    raw-page hash records the identity of the original acquisition.
    """
    extracted = payload.get("extracted") or {}
    title = html.escape(str(extracted.get("title") or payload.get("url") or ""))
    pieces = ["<html><main><h1>", title, "</h1>"]
    links = extracted.get("links") or []
    if links:
        pieces.append("<div class=\"grid\">")
        for link in links:
            pieces.extend(["<a href=\"", html.escape(str(link.get("href", "")), quote=True), "\">",
                           html.escape(str(link.get("text", ""))), "</a>"])
        pieces.append("</div>")
    for section in extracted.get("sections", []):
        cls = _class_for_section(str(section.get("section_type", "purport")))
        anchor = html.escape(str(section.get("anchor") or section.get("id") or "archive-section"), quote=True)
        content = html.escape(str(section.get("content", ""))).replace("\n", "<br/>")
        pieces.extend(["<div class=\"", cls, "\"><div class=\"copy\" id=\"", anchor, "\">",
                       content, "</div></div>"])
    for block in extracted.get("blocks", []):
        anchor = html.escape(str(block.get("id", "archive-block")), quote=True)
        content = html.escape(str(block.get("text", ""))).replace("\n", "<br/>")
        pieces.extend(["<div class=\"copy\" id=\"", anchor, "\">", content, "</div>"])
    pieces.append("</main></html>")
    return "".join(pieces).encode("utf-8")


def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "verify", "reconcile"))
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    if args.command == "build":
        result = build_archive(overwrite=args.overwrite)
        output = Path(args.output) if args.output else MANIFEST_PATH
    elif args.command == "verify":
        result = verify_archive()
        output = Path(args.output) if args.output else VERIFICATION_PATH
    else:
        result = reconcile_corpus_provenance()
        output = Path(args.output) if args.output else ROOT / "reports" / "source_archive_reconciliation.json"
    if output != MANIFEST_PATH or args.command in {"verify", "reconcile"}:
        _write_json(output, result)
    print(json.dumps({"status": result.get("status", "built"), "archive_pages": result.get("archived_pages", result.get("index_rows")),
                      "sections": result.get("total_sections", result.get("corpus_correspondence_checked")),
                      "failures": result.get("failure_count", len(result.get("missing_payloads", [])))}, ensure_ascii=True))


if __name__ == "__main__":
    _main()
