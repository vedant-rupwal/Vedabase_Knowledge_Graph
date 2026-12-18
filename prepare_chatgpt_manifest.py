"""Prepare a non-overlapping local task manifest for a future ChatGPT batch.

This only selects already-canonical passages and writes a task manifest.  It
does not claim tasks, transmit source text, extract semantics or modify the
graph.  Existing ChatGPT reading files are indexed so previously interpreted
passages are excluded.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import in_agent_semantic_production as in_agent
import task_exchange
from pipeline import write_json, write_jsonl


ROOT = Path(__file__).resolve().parent
CHATGPT_ROOT = ROOT / "data" / "ChatGPT"
DEFAULT_OUTPUT = CHATGPT_ROOT / "chatgpt_next_500_manifest_2.jsonl"
DEFAULT_REPORT = CHATGPT_ROOT / "chatgpt_next_500_manifest_2_report.json"


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines()
            if line.strip()]


def _reading_task_ids() -> set[str]:
    task_ids: set[str] = set()
    for path in CHATGPT_ROOT.glob("*readings*.jsonl"):
        for row in _read_jsonl(path):
            task_id = row.get("task_id") or row.get("id")
            if task_id:
                task_ids.add(str(task_id))
    # The original recovery filename has a numeric suffix between readings
    # and .jsonl, so it is included by the broader glob above.
    return task_ids


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def prepare(count: int, output_path: Path = DEFAULT_OUTPUT,
            report_path: Path = DEFAULT_REPORT) -> dict[str, Any]:
    if count < 500 or count > 1000:
        raise ValueError("count must be between 500 and 1000")
    started = time.perf_counter()
    passages = task_exchange._load_passages()
    ledger = _read_jsonl(in_agent.TASK_LEDGER_PATH)
    by_passage: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in ledger:
        if row.get("passage_id"):
            by_passage[str(row["passage_id"])].append(row)
    reading_ids = _reading_task_ids()
    result_ids = {
        str(row.get("task_id")) for row in _read_jsonl(task_exchange.RESULT_LEDGER_PATH)
        if row.get("task_id") and row.get("validation_status") == "valid"
        and row.get("execution_status") in task_exchange.COMPLETED_RESULT_STATUSES
    }
    hints = in_agent._upstream_hint_index()
    candidates: list[dict[str, Any]] = []
    for passage_id, group in by_passage.items():
        passage = passages.get(passage_id)
        if not passage or not str(passage.get("content") or "").strip():
            continue
        open_world = next((row for row in group
                           if row.get("task_kind") == "open_world_passage_extraction"), None)
        if not open_world or open_world.get("status") not in {"claimed", "retryable"}:
            continue
        task_id = str(open_world.get("task_id") or "")
        if task_id in reading_ids or task_id in result_ids:
            continue
        if open_world.get("source_hash") != task_exchange._passage_hash(passage):
            continue
        candidates.append(passage)

    selection_config = in_agent._selection_config()
    candidates.sort(key=lambda row: in_agent._priority_score(row, selection_config))
    buckets = {book: [row for row in candidates if in_agent._book_for_passage(row) == book]
               for book in in_agent.BOOK_ORDER}
    selected: list[dict[str, Any]] = []
    index = 0
    while any(buckets.values()) and len(selected) < count:
        book = in_agent.BOOK_ORDER[index % len(in_agent.BOOK_ORDER)]
        if buckets[book]:
            selected.append(buckets[book].pop(0))
        index += 1

    context_index = in_agent._chapter_context_index(passages)
    tasks = [in_agent._manifest_task(passage, "open_world_passage_extraction", passages, hints,
                                     context_index)
             for passage in selected]
    for task in tasks:
        task.update({
            "manifest_reconstructed": False,
            "manifest_prepared_at": time.time(),
            "source_text_included": True,
            "remote_processing_authorized": False,
            "selection_track": "chatgpt_nonoverlap_pending_claims_v1",
        })
    output_path.parent.mkdir(parents=True, exist_ok=True)
    write_jsonl(output_path, tasks)
    report = {
        "version": "chatgpt-nonoverlap-manifest-v1",
        "status": "manifest_prepared",
        "output": str(output_path.relative_to(ROOT)).replace("\\", "/"),
        "task_count": len(tasks),
        "requested_count": count,
        "source_text_included": True,
        "remote_processing_authorized": False,
        "selected_passages_by_book": {
            book: sum(in_agent._book_for_passage(row) == book for row in selected)
            for book in in_agent.BOOK_ORDER
        },
        "ledger_distinct_passages": len(by_passage),
        "ledger_completed_passages": sum(
            all(row.get("status") == "completed" for row in group)
            for group in by_passage.values()),
        "pending_candidates_available": len(candidates),
        "excluded_prior_chatgpt_task_ids": len(reading_ids),
        "excluded_valid_result_task_ids": len(result_ids),
        "passage_ids_sha256": hashlib.sha256(
            "\n".join(row["passage_id"] for row in tasks).encode("utf-8")).hexdigest(),
        "manifest_sha256": _file_sha256(output_path),
        "runtime_seconds": round(time.perf_counter() - started, 3),
        "limitations": [
            "Manifest preparation does not claim tasks or transmit canonical text.",
            "ChatGPT readings must be returned with the task IDs/source hashes unchanged and imported through the local validator.",
        ],
    }
    write_json(report_path, report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=500)
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--report", default=str(DEFAULT_REPORT))
    args = parser.parse_args()
    resolve = lambda value: Path(value) if Path(value).is_absolute() else ROOT / value
    report = prepare(args.count, resolve(args.output), resolve(args.report))
    print(json.dumps({"status": report["status"], "task_count": report["task_count"],
                      "output": report["output"]}, sort_keys=True))


if __name__ == "__main__":
    main()
