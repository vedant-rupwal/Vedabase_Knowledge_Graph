"""Reconcile catalog work statuses with the local acquisition queue and corpus.

This updates only inventory metadata.  It does not assert that a work is
complete merely because it has some passages: queue closure, hierarchy state
and source coverage remain separate fields.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pipeline import read_jsonl, write_json, write_jsonl


ROOT = Path(__file__).resolve().parent
INVENTORY_PATH = ROOT / "inventory.json"
QUEUE_PATH = ROOT / "discovery_queue.json"
PASSAGES_PATH = ROOT / "corpus" / "passages.jsonl"
HIERARCHY_PATH = ROOT / "hierarchy.jsonl"
CHROMA_REPORT_PATH = ROOT / "reports" / "chroma_import.json"
REPORT_PATH = ROOT / "reports" / "inventory_reconciliation.json"


def reconcile() -> dict[str, Any]:
    inventory = json.loads(INVENTORY_PATH.read_text(encoding="utf-8-sig"))
    queue = json.loads(QUEUE_PATH.read_text(encoding="utf-8-sig")) if QUEUE_PATH.exists() else {"items": []}
    passages = read_jsonl(PASSAGES_PATH) if PASSAGES_PATH.exists() else []
    hierarchy = read_jsonl(HIERARCHY_PATH) if HIERARCHY_PATH.exists() else []
    chroma_report = (json.loads(CHROMA_REPORT_PATH.read_text(encoding="utf-8-sig"))
                     if CHROMA_REPORT_PATH.exists() else {})
    queue_by_work: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in queue.get("items", []):
        queue_by_work[str(item.get("work_id"))].append(item)
    passage_by_work = Counter(str(row.get("work_id")) for row in passages if row.get("work_id"))
    hierarchy_by_work = Counter(str(row.get("work_id")) for row in hierarchy if row.get("work_id"))
    chroma_books = set(str(book) for book in (chroma_report.get("book_reconciliation") or {})
                       if (chroma_report.get("book_reconciliation") or {}).get(book, {}).get("status") == "available")
    now = datetime.now(timezone.utc).isoformat()
    status_counts: Counter[str] = Counter()
    coverage_counts: Counter[str] = Counter()
    outcomes: list[dict[str, Any]] = []
    for work in inventory.get("works", []):
        work_id = str(work.get("id"))
        slug = str(work.get("slug"))
        items = queue_by_work.get(work_id, [])
        queue_counts = Counter(str(item.get("status")) for item in items)
        pending = sum(queue_counts.get(status, 0) for status in ("pending", "retry", "in_progress"))
        failed = queue_counts.get("failed", 0)
        completed = queue_counts.get("completed", 0)
        direct_count = passage_by_work.get(work_id, 0)
        nav_count = hierarchy_by_work.get(work_id, 0)
        chroma_available = slug in chroma_books
        if failed:
            status = "failed"
        elif pending:
            status = "pending"
        elif direct_count or chroma_available:
            status = "imported"
        else:
            status = "unavailable"
        if failed:
            coverage = "failed"
        elif pending:
            coverage = "partial" if (direct_count or chroma_available) else "pending"
        elif direct_count or chroma_available:
            coverage = "complete_candidate" if nav_count or chroma_available else "imported_unverified"
        else:
            coverage = "unavailable"
        work.update({
            "status": status,
            "inventory_reconciliation_version": "inventory-queue-corpus-v1",
            "last_reconciled_at": now,
            "coverage_status": coverage,
            "acquisition": {
                "queue_items": len(items),
                "queue_status_counts": dict(queue_counts),
                "queue_completed": completed,
                "queue_pending": pending,
                "queue_failed": failed,
                "navigation_pages_recorded": nav_count,
                "canonical_passage_count": direct_count,
                "chroma_available": chroma_available,
                "source_outcome_is_complete": False,
            },
        })
        status_counts[status] += 1
        coverage_counts[coverage] += 1
        outcomes.append({"work_id": work_id, "slug": slug, "status": status,
                         "coverage_status": coverage, "queue": dict(queue_counts),
                         "passages": direct_count, "navigation_pages": nav_count,
                         "chroma_available": chroma_available})
    inventory["inventory_reconciled_at"] = now
    inventory["inventory_reconciliation_version"] = "inventory-queue-corpus-v1"
    inventory["status_counts"] = dict(status_counts)
    inventory["coverage_status_counts"] = dict(coverage_counts)
    write_json(INVENTORY_PATH, inventory)
    report = {
        "version": "inventory-reconciliation-v1",
        "status": "reconciled",
        "inventory": "inventory.json",
        "works": len(outcomes),
        "status_counts": dict(status_counts),
        "coverage_status_counts": dict(coverage_counts),
        "outcomes": outcomes,
        "queue_stats": queue.get("stats", {}),
        "corpus_passages": len(passages),
        "hierarchy_pages": len(hierarchy),
        "chroma_available_books": sorted(chroma_books),
        "completion_policy": "queue closure and source evidence are required; a nonzero passage count is not proof of completeness",
    }
    write_json(REPORT_PATH, report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    report = reconcile()
    print(json.dumps({"status": report["status"], "works": report["works"],
                      "status_counts": report["status_counts"],
                      "coverage_status_counts": report["coverage_status_counts"]},
                     ensure_ascii=True, sort_keys=True))


if __name__ == "__main__":
    main()
