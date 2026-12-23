"""Source-only Vedabase acquisition workflow.

This runner intentionally stops at durable source storage.  It never calls
entity discovery, semantic extraction, graph compilation, graph validation or
publication.  A source page is completed only after its archive record and
indexed source-store transaction have both been verified.
"""
from __future__ import annotations

import argparse
import ctypes
import gzip
import hashlib
import json
import os
import shutil
import time
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pipeline
import source_archive
import source_store


ROOT = Path(__file__).resolve().parent
QUEUE_PATH = ROOT / "discovery_queue.json"
CHECKPOINT_PATH = ROOT / "reports" / "source_acquisition_checkpoint.json"
QUARANTINE_ROOT = ROOT / "data" / "source_quarantine"
DELTA_PATH = ROOT / "corpus" / ".source_acquisition_delta.jsonl"
LOCK_PATH = ROOT / "corpus" / ".source_acquisition.lock"
SOURCE_CHECKPOINT_VERSION = "source-acquisition-v1"
ATOMIC_REPLACE_ATTEMPTS = 12
ATOMIC_REPLACE_INITIAL_BACKOFF_SECONDS = 0.25


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_replace(temporary: Path, path: Path) -> None:
    """Promote a flushed temp file, tolerating transient Windows sharing locks.

    Antivirus/indexer handles can briefly deny ``os.replace`` even though the
    acquisition writer is the only process using the queue.  Bounded retry
    keeps the transaction atomic while preserving the temp file for recovery if
    the lock is not transient.
    """
    for attempt in range(ATOMIC_REPLACE_ATTEMPTS):
        try:
            os.replace(temporary, path)
            return
        except PermissionError:
            if attempt == ATOMIC_REPLACE_ATTEMPTS - 1:
                raise
            time.sleep(min(2.0, ATOMIC_REPLACE_INITIAL_BACKOFF_SECONDS * (2 ** attempt)))


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    _atomic_replace(temporary, path)


def _write_jsonl_atomic(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    _atomic_replace(temporary, path)


def _read_json(path: Path, default: object = None) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def _pid_running(pid: object) -> bool:
    """Check a lock owner without treating Windows ``os.kill`` as a signal."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == "nt":
        process_query_limited_information = 0x1000
        handle = ctypes.windll.kernel32.OpenProcess(process_query_limited_information, False, pid)
        if not handle:
            return False
        code = ctypes.c_ulong()
        try:
            ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return bool(ok and code.value == 259)  # STILL_ACTIVE
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


@contextmanager
def _acquisition_lock():
    """Enforce a single source writer and recover stale locks safely."""
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(str(LOCK_PATH), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        metadata = _read_json(LOCK_PATH, {}) or {}
        pid = metadata.get("pid")
        if isinstance(pid, int):
            if not _pid_running(pid):
                LOCK_PATH.unlink(missing_ok=True)
                fd = os.open(str(LOCK_PATH), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            else:
                raise RuntimeError(f"source acquisition already running (pid {pid})")
        else:
            raise RuntimeError(f"source acquisition lock exists: {LOCK_PATH}")
    try:
        os.write(fd, json.dumps({"pid": os.getpid(), "started_at": _now()}, sort_keys=True).encode("utf-8"))
        os.close(fd)
        yield
    finally:
        LOCK_PATH.unlink(missing_ok=True)


def _load_queue() -> dict:
    queue = _read_json(QUEUE_PATH, None)
    if not isinstance(queue, dict):
        raise FileNotFoundError(f"source discovery queue is missing: {QUEUE_PATH}")
    queue.setdefault("items", [])
    queue.setdefault("stats", {})
    return queue


def _save_queue(queue: dict) -> None:
    queue["updated_at"] = _now()
    _write_json(QUEUE_PATH, queue)


def _load_inventory() -> dict:
    inventory = _read_json(ROOT / "inventory.json", None)
    if not isinstance(inventory, dict) or not inventory.get("works"):
        raise FileNotFoundError("inventory.json is required for source-only acquisition")
    return inventory


def _graph_snapshot() -> str | None:
    publication = _read_json(ROOT / "graph" / "publication.json", {})
    return publication.get("snapshot_id") if isinstance(publication, dict) else None


def _load_source_maps() -> tuple[dict[str, dict], dict[str, dict]]:
    passages = {row["id"]: row for row in _read_jsonl(ROOT / "corpus" / "passages.jsonl") if row.get("id")}
    hierarchy = {row["url"]: row for row in _read_jsonl(ROOT / "hierarchy.jsonl") if row.get("url")}
    return passages, hierarchy


def _recover_delta(passages: dict[str, dict], hierarchy: dict[str, dict]) -> dict:
    if not DELTA_PATH.exists():
        return {"records": 0, "passages": 0, "hierarchy": 0, "malformed": 0}
    recovered = Counter()
    malformed = []
    for line_number, line in enumerate(DELTA_PATH.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            kind = row.get("kind")
            record = row.get("record") or {}
            if kind == "passage" and record.get("id"):
                passages[record["id"]] = record
                recovered["passages"] += 1
            elif kind == "hierarchy" and record.get("url"):
                hierarchy[record["url"]] = record
                recovered["hierarchy"] += 1
            else:
                raise ValueError("invalid source delta record")
            recovered["records"] += 1
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            malformed.append({"line": line_number, "error": str(exc)})
    if malformed:
        quarantine = DELTA_PATH.with_suffix(".quarantine.jsonl")
        with quarantine.open("a", encoding="utf-8", newline="\n") as handle:
            for row in malformed:
                handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    _write_jsonl_atomic(ROOT / "corpus" / "passages.jsonl", list(passages.values()))
    _write_jsonl_atomic(ROOT / "hierarchy.jsonl", list(hierarchy.values()))
    DELTA_PATH.unlink(missing_ok=True)
    recovered["malformed"] = len(malformed)
    return dict(recovered)


def _append_delta(records: list[dict]) -> None:
    if not records:
        return
    DELTA_PATH.parent.mkdir(parents=True, exist_ok=True)
    with DELTA_PATH.open("a", encoding="utf-8", newline="\n") as handle:
        for kind, record in records:
            handle.write(json.dumps({"kind": kind, "record": record}, ensure_ascii=False, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _compact(passages: dict[str, dict], hierarchy: dict[str, dict], queue: dict, recovered: dict) -> None:
    _write_jsonl_atomic(ROOT / "corpus" / "passages.jsonl", list(passages.values()))
    _write_jsonl_atomic(ROOT / "hierarchy.jsonl", list(hierarchy.values()))
    checkpoint = {
        "schema_version": SOURCE_CHECKPOINT_VERSION,
        "checkpoint_type": "source_only",
        "updated_at": _now(),
        "parser_version": pipeline.PARSER_VERSION,
        "passage_count": len(passages),
        "page_count": len(hierarchy),
        "queue_stats": queue.get("stats", {}),
        "recovered_delta": recovered,
        "graph_snapshot": _graph_snapshot(),
    }
    _write_json(ROOT / "corpus" / "source_checkpoint.json", checkpoint)
    DELTA_PATH.unlink(missing_ok=True)


def _quarantine_raw(url: str, raw: bytes, info: dict, attempts: int, error: Exception) -> str:
    QUARANTINE_ROOT.mkdir(parents=True, exist_ok=True)
    key = source_archive.archive_key(url)
    payload_path = QUARANTINE_ROOT / f"{key}.html.gz"
    temporary = payload_path.with_name(payload_path.name + ".tmp")
    temporary.write_bytes(gzip.compress(raw, compresslevel=9, mtime=0))
    os.replace(temporary, payload_path)
    metadata = {
        "schema_version": "source-quarantine-v1", "url": url,
        "raw_sha256": info.get("sha256") or _sha256(raw), "retrieved_at": info.get("retrieved_at"),
        "attempts": attempts, "error": f"{type(error).__name__}: {error}",
        "quarantined_at": _now(), "payload_path": str(payload_path.relative_to(ROOT)).replace("\\", "/"),
    }
    _write_json(payload_path.with_suffix(".json"), metadata)
    cache_raw = ROOT / "cache" / f"{source_archive.archive_key(url)}.html"
    cache_gzip = ROOT / "cache" / f"{source_archive.archive_key(url)}.html.gz"
    cache_raw.unlink(missing_ok=True)
    cache_gzip.unlink(missing_ok=True)
    source_store.record_quarantine(url, metadata["raw_sha256"], str(error), attempts, metadata["payload_path"], metadata)
    return metadata["payload_path"]


def _remove_raw_after_verification(url: str, info: dict) -> dict:
    key = source_archive.archive_key(url)
    removed = []
    for path in (ROOT / "cache" / f"{key}.html", ROOT / "cache" / f"{key}.html.gz"):
        if not path.exists():
            continue
        raw = path.read_bytes() if path.suffix != ".gz" else gzip.decompress(path.read_bytes())
        expected = info.get("sha256")
        if expected and _sha256(raw) != expected:
            raise ValueError(f"raw source hash changed before removal: {url}")
        path.unlink()
        removed.append(str(path.relative_to(ROOT)).replace("\\", "/"))
    metadata_path = ROOT / "cache" / f"{key}.json"
    metadata = _read_json(metadata_path, {}) or {}
    metadata.update({"storage_format": "extracted_archive",
                     "storage_path": f"data/source_archive/pages/{key}.json.gz",
                     "raw_payload_removed_at": _now(),
                     "raw_payload_sha256": info.get("sha256")})
    _write_json(metadata_path, metadata)
    return {"removed": removed, "metadata_path": str(metadata_path.relative_to(ROOT)).replace("\\", "/")}


def _page_metadata(item: dict, info: dict, kind: str, title: str, work: dict, rows: list[dict]) -> dict:
    return {
        "url": item["url"], "archive_key": source_archive.archive_key(item["url"]),
        "work_id": work["id"], "title": title, "page_type": kind,
        "raw_sha256": info["sha256"], "retrieved_at": info.get("retrieved_at"),
        "parser_version": pipeline.PARSER_VERSION, "source_kind": "direct_vedabase",
        "status": "completed", "section_count": len(rows), "completed_at": _now(),
    }


def _queue_stats(queue: dict, passages: dict[str, dict], store_stats: dict, elapsed: float, processed: int) -> dict:
    items = queue.get("items", [])
    counts = Counter(item.get("status") for item in items)
    completed_urls = [item.get("url", "") for item in items if item.get("status") == "completed"]
    chapter_keys = set()
    for url in completed_urls:
        parts = pipeline.url_parts(url)
        if len(parts) >= 4:
            chapter_keys.add("/".join(parts[2:-1]))
    work_ids = {item.get("work_id") for item in items if item.get("status") == "completed" and item.get("work_id")}
    per_page = elapsed / processed if processed else 0.0
    pending = counts.get("pending", 0) + counts.get("retry", 0) + counts.get("in_progress", 0)
    return {
        "discovered_sources": len(items), "completed_source_pages": counts.get("completed", 0),
        "pending_source_pages": pending, "failed_source_pages": counts.get("failed", 0),
        "quarantined_source_pages": counts.get("quarantined", 0),
        "books_with_completed_pages": len(work_ids), "chapters_with_completed_pages": len(chapter_keys),
        "canonical_passages": len(passages), "unique_content_records": store_stats.get("unique_content", 0),
        "duplicate_content_avoided": store_stats.get("duplicate_content_avoided", 0),
        "processed_this_run": processed, "elapsed_seconds": round(elapsed, 3),
        "throughput_pages_per_minute": round(60.0 / per_page, 3) if per_page else 0.0,
        "estimated_remaining_seconds": round(pending * per_page, 3) if per_page else None,
    }


def status() -> dict:
    queue = _load_queue()
    store = source_store.stats()
    archive_manifest = _read_json(ROOT / "data" / "source_archive" / "manifest.json", {}) or {}
    return {"schema_version": SOURCE_CHECKPOINT_VERSION, "status": "complete",
            "queue": dict(Counter(item.get("status") for item in queue.get("items", []))),
            "queue_items": len(queue.get("items", [])), "source_store": store,
            "source_archive": {"pages": archive_manifest.get("archived_pages", 0),
                               "sections": archive_manifest.get("total_sections", 0)},
            "graph_snapshot": _graph_snapshot(), "checkpoint": _read_json(CHECKPOINT_PATH, None)}


def _acquire(max_pages: int = 100, persist_interval: int = 10, work_slug: str | None = None) -> dict:
    """Acquire a bounded batch without invoking any graph operation."""
    if max_pages < 1 or persist_interval < 1:
        raise ValueError("max_pages and persist_interval must be positive")
    from storage_manager import assert_ingestion_allowed
    storage_budget = assert_ingestion_allowed()
    graph_before = _graph_snapshot()
    queue = _load_queue()
    inventory = _load_inventory()
    works = {work["slug"]: work for work in inventory["works"]}
    if work_slug and work_slug not in works:
        raise ValueError(f"unknown work slug: {work_slug}")
    passages, hierarchy = _load_source_maps()
    recovered = _recover_delta(passages, hierarchy)
    # Replay any records durably appended by the previous worker before
    # rebuilding the indexed store.  Rebuilding first could discard pages that
    # were committed to SQLite but had not yet reached the compacted JSONL
    # corpus when a process stopped between checkpoints.
    store_build = source_store.build_from_corpus()
    by_url = {item.get("url"): item for item in queue.get("items", [])}
    for item in queue.get("items", []):
        if item.get("status") == "in_progress":
            item["status"] = "pending"
            item["last_error"] = "requeued_after_interrupted_source_acquisition"
    pending = lambda: sorted(
        [item for item in queue["items"] if item.get("status") in {"pending", "retry"}
         and (not work_slug or item.get("work_id") == works[work_slug]["id"])],
        key=lambda row: (row.get("depth", 0), row.get("source_order", 0), row.get("url", "")),
    )
    fetcher = pipeline.Fetcher()
    processed = succeeded = failed = quarantined = 0
    duplicate_content_avoided = 0
    started = time.monotonic()
    pages_since_compaction = 0
    errors: list[dict] = []
    queue["source_mode"] = "source_only"
    queue["persist_interval"] = persist_interval
    while processed < max_pages:
        candidates = pending()
        if not candidates:
            break
        item = candidates[0]
        item["status"] = "in_progress"
        item["attempts"] = int(item.get("attempts", 0)) + 1
        _save_queue(queue)
        raw = b""
        info: dict = {}
        try:
            raw, info = fetcher.get(item["url"])
            soup = pipeline.BeautifulSoup(raw, "html.parser")
            kind, has_navigation = pipeline.page_kind(soup)
            parts = pipeline.url_parts(item["url"])
            work = works[parts[2]]
            main = soup.find("main")
            if main is None or not main.find("h1"):
                raise ValueError("source page has no heading")
            title = main.find("h1").get_text(" ", strip=True)
            children = pipeline.navigation_children(soup, item["url"])
            rows = pipeline.parse_page(raw, item["url"], work, info) if kind in {"verse", "prose"} else []
            if kind == "failed" or (kind == "navigation" and not children and not main.find_all("div", class_="copy")):
                raise ValueError(f"unrecoverable source page type: {kind}")
            page = _page_metadata(item, info, kind, title, work, rows)
            known_ids = {row.get("anchor") for row in rows if row.get("anchor")}
            supplemental_blocks = []
            for order, body in enumerate(main.select("div.copy[id]"), 1):
                body_id = body.get("id")
                if body_id in known_ids or body.find_parent("nav"):
                    continue
                content = body.get_text("\n", strip=True)
                if content:
                    supplemental_blocks.append({"id": body_id or f"supplement-{order:04d}",
                                                "text": content, "text_sha256": pipeline.sha(content),
                                                "class": list(body.get("class") or [])})
            archive = source_archive.store_page(info | {"url": item["url"]}, raw, rows,
                                                supplemental_blocks=supplemental_blocks)
            blocks = (archive["payload"].get("extracted") or {}).get("blocks", [])
            store_result = source_store.commit_page(page, rows, children, blocks)
            source_store_page = source_store.get_passage(rows[0]["id"]) if rows else None
            if rows and source_store_page is None:
                raise ValueError("source store retrieval failed after commit")
            if source_archive.verify_payload(archive["payload"], rows)["status"] != "passed":
                raise ValueError("source archive retrieval failed after commit")
            hierarchy_record = {"id": "navigation:vedabase:" + ":".join(parts[2:]), "work_id": work["id"],
                                "url": item["url"], "title": title, "raw_sha256": info["sha256"],
                                "retrieved_at": info.get("retrieved_at"), "status": "completed",
                                "page_type": kind, "has_navigation": has_navigation,
                                "children": [dict(child, status="pending") for child in children]}
            hierarchy[item["url"]] = hierarchy_record
            for row in rows:
                passages[row["id"]] = row
            _append_delta(
                [("hierarchy", hierarchy_record)] + [("passage", row) for row in rows]
            )
            for child in children:
                child_url = child["url"]
                if child_url in by_url:
                    continue
                child_item = {"id": "page:" + pipeline.sha(child_url)[:24], "url": child_url,
                              "work_id": work["id"], "depth": item.get("depth", 0) + 1,
                              "source_order": child.get("source_order", 0), "parent_url": item["url"],
                              "status": "pending", "page_type": None, "attempts": 0,
                              "children": 0, "passages": 0}
                queue["items"].append(child_item)
                by_url[child_url] = child_item
            _remove_raw_after_verification(item["url"], info)
            item.update({"status": "completed", "page_type": kind, "children": len(children),
                         "passages": len(rows), "raw_sha256": info["sha256"],
                         "completed_at": _now(), "last_error": None})
            succeeded += 1
            duplicate_content_avoided += int(store_result.get("duplicate_content_avoided", 0))
            pages_since_compaction += 1
        except Exception as exc:
            item["last_error"] = f"{type(exc).__name__}: {exc}"
            errors.append({"url": item.get("url"), "error": item["last_error"], "attempts": item.get("attempts")})
            if item.get("attempts", 0) >= 3:
                if raw:
                    try:
                        item["quarantine_path"] = _quarantine_raw(item["url"], raw, info, item["attempts"], exc)
                        item["status"] = "quarantined"
                        quarantined += 1
                    except Exception as quarantine_error:
                        item["status"] = "failed"
                        item["last_error"] += f"; quarantine failed: {quarantine_error}"
                        failed += 1
                else:
                    item["status"] = "failed"
                    failed += 1
            else:
                item["status"] = "retry"
        processed += 1
        queue["stats"] = {
            "completed": sum(x.get("status") == "completed" for x in queue["items"]),
            "pending": sum(x.get("status") in {"pending", "retry", "in_progress"} for x in queue["items"]),
            "failed": sum(x.get("status") == "failed" for x in queue["items"]),
            "quarantined": sum(x.get("status") == "quarantined" for x in queue["items"]),
            "last_batch_pages": processed, "mode": "source_only",
        }
        if pages_since_compaction >= persist_interval:
            _compact(passages, hierarchy, queue, recovered)
            pages_since_compaction = 0
        _save_queue(queue)
    if pages_since_compaction:
        _compact(passages, hierarchy, queue, recovered)
    provenance_reconciliation = source_archive.reconcile_corpus_provenance()
    store_report = source_store.verify()
    _write_json(ROOT / "reports" / "source_store_verification.json", store_report)
    archive_report = source_archive.verify_archive()
    _write_json(ROOT / "reports" / "source_archive_verification.json", archive_report)
    archive_manifest = _read_json(ROOT / "data" / "source_archive" / "manifest.json", {}) or {}
    store_stats = source_store.stats()
    elapsed = time.monotonic() - started
    queue["stats"] = _queue_stats(queue, passages, {**store_stats, "duplicate_content_avoided": duplicate_content_avoided}, elapsed, processed)
    checkpoint = {
        "schema_version": SOURCE_CHECKPOINT_VERSION, "checkpoint_type": "source_only",
        "generated_at": _now(), "mode": "source_only", "requested_pages": max_pages,
        "processed_pages": processed, "succeeded_pages": succeeded, "failed_pages": failed,
        "quarantined_pages": quarantined, "errors": errors[:1000], "recovered_delta": recovered,
        "store_initialization": store_build, "source_store_verification": store_report,
        "source_archive_provenance_reconciliation": provenance_reconciliation,
        "source_archive_verification": archive_report,
        "source_archive": {"pages": archive_manifest.get("archived_pages", 0),
                           "sections": archive_manifest.get("total_sections", 0)},
        "queue_stats": queue["stats"], "storage_budget": storage_budget,
        "graph_snapshot_before": graph_before, "graph_snapshot_after": _graph_snapshot(),
        "graph_operations": [], "semantic_operations": [], "runtime_seconds": round(elapsed, 3),
        "raw_html_retention": "temporary_after_verified_extraction",
    }
    _write_json(CHECKPOINT_PATH, checkpoint)
    _save_queue(queue)
    return checkpoint


def acquire(max_pages: int = 100, persist_interval: int = 10, work_slug: str | None = None) -> dict:
    """Run one source-only batch under the single-writer lock."""
    with _acquisition_lock():
        return _acquire(max_pages, persist_interval, work_slug)


def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("acquire", "status"))
    parser.add_argument("--max-pages", type=int, default=20)
    parser.add_argument("--persist-interval", type=int, default=10)
    parser.add_argument("--work", default=None)
    args = parser.parse_args()
    result = acquire(args.max_pages, args.persist_interval, args.work) if args.command == "acquire" else status()
    print(json.dumps(result, ensure_ascii=True, sort_keys=True))


if __name__ == "__main__":
    _main()
