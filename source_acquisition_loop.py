"""Resume source-only acquisition batches until the discovered queue closes.

This is a thin orchestration wrapper around ``source_acquisition.acquire``.
The underlying single-writer lock remains authoritative, so a loop process
waits for an already-running batch instead of competing with it.  Each batch
result is appended before the next batch starts.
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import source_acquisition


ROOT = Path(__file__).resolve().parent
LOG_PATH = ROOT / "reports" / "source_acquisition_loop.jsonl"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _append(row: dict) -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        handle.flush()


def run(batch_size: int = 500, persist_interval: int = 10,
        lock_wait_seconds: int = 30) -> dict:
    if batch_size < 1 or persist_interval < 1 or lock_wait_seconds < 1:
        raise ValueError("batch_size, persist_interval and lock_wait_seconds must be positive")
    batches = 0
    while True:
        started = _now()
        try:
            result = source_acquisition.acquire(batch_size, persist_interval)
        except RuntimeError as exc:
            # Another legitimate worker owns the lock.  Wait and retry; do not
            # alter its queue or checkpoint.
            _append({"started_at": started, "finished_at": _now(),
                     "status": "waiting_for_existing_worker", "error": str(exc)})
            time.sleep(lock_wait_seconds)
            continue
        batches += 1
        queue = result.get("queue_stats") or {}
        summary = {
            "started_at": started, "finished_at": _now(), "status": "batch_complete",
            "batch_number": batches, "requested_pages": result.get("requested_pages"),
            "processed_pages": result.get("processed_pages"),
            "succeeded_pages": result.get("succeeded_pages"),
            "failed_pages": result.get("failed_pages"),
            "quarantined_pages": result.get("quarantined_pages"),
            "completed_source_pages": queue.get("completed_source_pages"),
            "pending_source_pages": queue.get("pending_source_pages"),
            "failed_source_pages": queue.get("failed_source_pages"),
            "quarantined_source_pages": queue.get("quarantined_source_pages"),
            "canonical_passages": queue.get("canonical_passages"),
            "graph_snapshot_before": result.get("graph_snapshot_before"),
            "graph_snapshot_after": result.get("graph_snapshot_after"),
            "archive_verification": (result.get("source_archive_verification") or {}).get("status"),
            "store_verification": (result.get("source_store_verification") or {}).get("status"),
        }
        _append(summary)
        pending = int(queue.get("pending_source_pages") or 0)
        failures = int(queue.get("failed_source_pages") or 0)
        quarantined = int(queue.get("quarantined_source_pages") or 0)
        if pending == 0 or failures or quarantined:
            summary["status"] = "exhausted" if pending == 0 and not (failures or quarantined) else "stopped_with_source_failures"
            _append(summary)
            return summary


def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--persist-interval", type=int, default=10)
    parser.add_argument("--lock-wait-seconds", type=int, default=30)
    args = parser.parse_args()
    print(json.dumps(run(args.batch_size, args.persist_interval, args.lock_wait_seconds),
                     ensure_ascii=True, sort_keys=True))


if __name__ == "__main__":
    _main()
