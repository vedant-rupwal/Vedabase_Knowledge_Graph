"""Reconcile staged ChatGPT readings without repeating semantic extraction.

This is a read-only ledger audit.  It identifies readings that still need the
optimized importer; it never treats a duplicate historical bundle as new work.
"""
from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from pathlib import Path
from typing import Any

import task_exchange
from pipeline import write_json


ROOT = Path(__file__).resolve().parent
CHATGPT_ROOT = ROOT / "data" / "ChatGPT"
DEFAULT_REPORT = ROOT / "reports" / "chatgpt_readings_reconciliation.json"


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines()
            if line.strip()]


def reconcile(report_path: Path = DEFAULT_REPORT) -> dict[str, Any]:
    started = time.perf_counter()
    passages = task_exchange._load_passages()
    result_rows = list(task_exchange._iter_jsonl(task_exchange.RESULT_LEDGER_PATH))
    valid_ids = {str(row.get("task_id")) for row in result_rows
                 if row.get("task_id")
                 and row.get("validation_status") == "valid"
                 and row.get("execution_status") in task_exchange.COMPLETED_RESULT_STATUSES}
    staged_by_task: dict[str, list[dict[str, Any]]] = {}
    file_stats = []
    for path in sorted(CHATGPT_ROOT.glob("*readings*.jsonl")):
        rows = _read_jsonl(path)
        ids = {str(row.get("task_id") or row.get("id")) for row in rows
               if row.get("task_id") or row.get("id")}
        for row in rows:
            task_id = str(row.get("task_id") or row.get("id") or "")
            if task_id:
                staged_by_task.setdefault(task_id, []).append(row)
        file_stats.append({"file": str(path.relative_to(ROOT)).replace("\\", "/"),
                           "rows": len(rows), "unique_task_ids": len(ids)})

    duplicate_rows = sum(len(rows) - 1 for rows in staged_by_task.values()
                         if len(rows) > 1)
    staged_ids = set(staged_by_task)
    pending_ids = sorted(staged_ids - valid_ids)
    hash_mismatches = []
    missing_passages = []
    for task_id in sorted(staged_ids):
        row = staged_by_task[task_id][0]
        passage_id = str(row.get("passage_id") or "")
        passage = passages.get(passage_id)
        if not passage:
            missing_passages.append(task_id)
            continue
        try:
            current_hash = task_exchange._passage_hash(passage)
        except (TypeError, ValueError):
            hash_mismatches.append(task_id)
            continue
        if row.get("source_hash") and row.get("source_hash") != current_hash:
            hash_mismatches.append(task_id)

    report = {
        "version": "chatgpt-readings-reconciliation-v1",
        "status": "complete",
        "read_only": True,
        "file_stats": file_stats,
        "staged_rows_total": sum(item["rows"] for item in file_stats),
        "staged_unique_task_ids": len(staged_ids),
        "duplicate_rows_across_historical_bundles": duplicate_rows,
        "already_valid_completed": len(staged_ids & valid_ids),
        "eligible_missing_import": len(pending_ids),
        "pending_task_ids": pending_ids,
        "source_hash_mismatches": sorted(set(hash_mismatches)),
        "missing_passage_ids": sorted(set(missing_passages)),
        "result_ledger_valid_unique_tasks": len(valid_ids),
        "result_ledger_rows": len(result_rows),
        "import_action": "none_pending" if not pending_ids else "required_via_optimized_bulk_importer",
        "graph_compilation": "not_run",
        "runtime_seconds": round(time.perf_counter() - started, 3),
        "limitations": [
            "Historical duplicate bundles were not re-imported.",
            "New assignments are prepared separately and have no readings yet.",
        ],
    }
    write_json(report_path, report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", default=str(DEFAULT_REPORT))
    args = parser.parse_args()
    path = Path(args.report)
    if not path.is_absolute():
        path = ROOT / path
    report = reconcile(path)
    print(json.dumps({k: report[k] for k in (
        "status", "staged_unique_task_ids", "already_valid_completed",
        "eligible_missing_import", "duplicate_rows_across_historical_bundles",
        "source_hash_mismatches")}, sort_keys=True))


if __name__ == "__main__":
    main()
