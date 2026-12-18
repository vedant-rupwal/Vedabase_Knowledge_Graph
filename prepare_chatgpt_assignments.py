"""Create immutable, non-overlapping ChatGPT production assignments.

The local corpus and in-agent task ledger remain authoritative.  This command
claims a bounded set of previously unassigned canonical passages, writes one
manifest per assignment, and records a per-passage assignment ledger.  It does
not transmit source text, perform extraction, promote assertions, or compile
the graph.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import in_agent_semantic_production as in_agent
import task_exchange
from pipeline import write_json, write_jsonl


ROOT = Path(__file__).resolve().parent
CHATGPT_ROOT = ROOT / "data" / "ChatGPT"
LEDGER_PATH = CHATGPT_ROOT / "chatgpt_assignment_ledger.jsonl"
REPORT_PATH = CHATGPT_ROOT / "chatgpt_assignment_report.json"
MANIFEST_PREFIX = "chatgpt_production_manifest_"
DEFAULT_ASSIGNMENTS = 5
DEFAULT_BATCH_SIZE = 500


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines()
            if line.strip()]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _existing_assignment_passages() -> set[str]:
    """Index every prior assignment/reading before selecting new work."""

    passage_ids: set[str] = set()
    if LEDGER_PATH.exists():
        passage_ids.update(str(row.get("passage_id")) for row in _read_jsonl(LEDGER_PATH)
                           if row.get("passage_id"))
    # Existing manifests may predate the assignment ledger.
    for path in CHATGPT_ROOT.glob("*manifest*.jsonl"):
        passage_ids.update(str(row.get("passage_id")) for row in _read_jsonl(path)
                           if row.get("passage_id"))
    for path in CHATGPT_ROOT.glob("*readings*.jsonl"):
        passage_ids.update(str(row.get("passage_id")) for row in _read_jsonl(path)
                           if row.get("passage_id"))
    # Never assign a passage already represented in the authoritative task
    # ledger, including claimed/retryable work owned by another worker.
    for row in _read_jsonl(in_agent.TASK_LEDGER_PATH):
        if row.get("passage_id"):
            passage_ids.add(str(row["passage_id"]))
    return passage_ids


def _select_candidates(passages: dict[str, dict[str, Any]],
                       excluded: set[str], total: int) -> list[dict[str, Any]]:
    config = in_agent._selection_config()
    candidates = []
    for passage in passages.values():
        passage_id = str(passage.get("id") or "")
        book = in_agent._book_for_passage(passage)
        if not passage_id or passage_id in excluded or book not in in_agent.BOOK_ORDER:
            continue
        if not str(passage.get("content") or "").strip():
            continue
        # The first production queue exhausted the configured translation /
        # prose / purport priorities.  Continue through canonical chapter
        # summaries and synonym/original loci rather than reassigning an
        # already claimed passage.  These remain source-grounded tasks; their
        # lower-priority section type is recorded in the manifest.
        priority = in_agent._priority_score(passage, config)
        fallback_sections = {"chapter_summary", "synonyms", "original", "transliteration"}
        if priority[0] == 9 and str(passage.get("section_type") or "") not in fallback_sections:
            continue
        candidates.append(passage)
    candidates.sort(key=lambda row: (
        1 if in_agent._priority_score(row, config)[0] == 9 else 0,
        in_agent._chapter_sort_key(row),
        str(row.get("id") or ""),
    ))
    buckets = {book: [row for row in candidates
                      if in_agent._book_for_passage(row) == book]
               for book in in_agent.BOOK_ORDER}
    selected: list[dict[str, Any]] = []
    index = 0
    while any(buckets.values()) and len(selected) < total:
        book = in_agent.BOOK_ORDER[index % len(in_agent.BOOK_ORDER)]
        if buckets[book]:
            selected.append(buckets[book].pop(0))
        index += 1
    return selected


def _assignment_rows(assignment_id: str, manifest_path: Path,
                     tasks: list[dict[str, Any]], prepared_at: float,
                     assignment_status: str = "prepared") -> list[dict[str, Any]]:
    rows = []
    for index, task in enumerate(tasks):
        rows.append({
            "id": f"assignment:{assignment_id}:{index:04d}",
            "assignment_id": assignment_id,
            "assignment_status": assignment_status,
            "assigned_worker": "ChatGPT",
            "manifest_path": str(manifest_path.relative_to(ROOT)).replace("\\", "/"),
            "manifest_index": index,
            "task_id": task["task_id"],
            "passage_id": task["passage_id"],
            "source_hash": task["source_hash"],
            "ontology_sha256": task["ontology_sha256"],
            "prompt_version": task["prompt_version"],
            "schema_version": task["schema_version"],
            "task_config_version": task.get("task_config_version"),
            "book": task.get("book"),
            "chapter_key": task.get("chapter_key"),
            "chapter_context_ids": task.get("chapter_context_ids", []),
            "upstream_hints": task.get("upstream_hints", []),
            "prepared_at": prepared_at,
        })
    return rows


def register_existing_manifest(manifest_path: Path, assignment_id: str,
                               assignment_status: str = "prepared_existing") -> dict[str, Any]:
    """Bring a pre-ledger manifest under the non-overlap assignment ledger."""

    tasks = _read_jsonl(manifest_path)
    if not tasks:
        raise ValueError(f"manifest is empty: {manifest_path}")
    passage_ids = [str(task.get("passage_id") or "") for task in tasks]
    task_ids = [str(task.get("task_id") or "") for task in tasks]
    if not all(passage_ids) or not all(task_ids):
        raise ValueError("manifest rows must contain passage_id and task_id")
    if len(set(passage_ids)) != len(passage_ids) or len(set(task_ids)) != len(task_ids):
        raise ValueError("manifest contains duplicate passage or task IDs")
    current = _read_jsonl(LEDGER_PATH)
    existing_by_passage = {str(row.get("passage_id")): row for row in current
                           if row.get("passage_id")}
    conflicting = [passage_id for passage_id in passage_ids
                   if passage_id in existing_by_passage and
                   str(existing_by_passage[passage_id].get("task_id")) not in task_ids]
    if conflicting:
        raise ValueError(f"manifest overlaps an existing assignment: {conflicting[:3]}")
    now = time.time()
    rows = _assignment_rows(assignment_id, manifest_path, tasks, now, assignment_status)
    existing_ids = {str(row.get("id")) for row in current if row.get("id")}
    merged = current + [row for row in rows if row["id"] not in existing_ids]
    write_jsonl(LEDGER_PATH, merged)
    report = {
        "version": "chatgpt-assignment-registration-v1",
        "status": "registered",
        "assignment_id": assignment_id,
        "manifest": str(manifest_path.relative_to(ROOT)).replace("\\", "/"),
        "task_count": len(tasks),
        "passage_count": len(set(passage_ids)),
        "assignment_status": assignment_status,
        "ledger_rows_after": len(merged),
        "source_text_included": bool(tasks[0].get("source_text_included", True)),
        "remote_processing_authorized": bool(tasks[0].get("remote_processing_authorized", False)),
        "manifest_sha256": _sha256(manifest_path),
    }
    write_json(CHATGPT_ROOT / f"{assignment_id}_registration_report.json", report)
    assignment_report_path = CHATGPT_ROOT / "chatgpt_assignment_report.json"
    if assignment_report_path.exists():
        assignment_report = json.loads(assignment_report_path.read_text(encoding="utf-8"))
        registered = list(assignment_report.get("registered_existing_assignments") or [])
        if not any(item.get("assignment_id") == assignment_id for item in registered):
            registered.append({"assignment_id": assignment_id,
                               "manifest": report["manifest"],
                               "task_count": report["task_count"],
                               "status": assignment_status})
        assignment_report["registered_existing_assignments"] = registered
        assignment_report["assignment_ledger_rows_after"] = len(merged)
        assignment_report["assignment_ledger_unique_passages"] = len({
            str(row.get("passage_id")) for row in merged if row.get("passage_id")
        })
        for manifest_report in assignment_report.get("manifest_reports", []):
            manifest_value = manifest_report.get("manifest")
            if not manifest_value:
                continue
            manifest_file = ROOT / manifest_value
            if manifest_file.exists():
                manifest_rows = _read_jsonl(manifest_file)
                manifest_report["section_types"] = dict(Counter(
                    row.get("section_type") for row in manifest_rows
                ))
        current_passages = task_exchange._load_passages()
        assignment_report["corpus_passages_current"] = len(current_passages)
        assignment_report["current_source_hash_mismatches"] = sum(
            1 for row in merged
            if row.get("passage_id") not in current_passages
            or row.get("source_hash") != task_exchange._passage_hash(current_passages[row["passage_id"]])
        )
        write_json(assignment_report_path, assignment_report)
    return report


def prepare(assignments: int = DEFAULT_ASSIGNMENTS,
            batch_size: int = DEFAULT_BATCH_SIZE) -> dict[str, Any]:
    if assignments < 1 or assignments > 20:
        raise ValueError("assignments must be between 1 and 20")
    if batch_size < 500 or batch_size > 1000:
        raise ValueError("batch_size must be between 500 and 1000")
    started = time.perf_counter()
    total = assignments * batch_size
    passages = task_exchange._load_passages()
    excluded = _existing_assignment_passages()
    selected = _select_candidates(passages, excluded, total)
    if len(selected) != total:
        raise RuntimeError(f"only {len(selected)} non-overlapping passages available; need {total}")

    # Claim all five task kinds in one authoritative ledger write.  A fresh
    # task ID is deterministic from passage/source/version and therefore cannot
    # collide with historical work.
    task_ledger = _read_jsonl(in_agent.TASK_LEDGER_PATH)
    hints = in_agent._upstream_hint_index()
    context_index = in_agent._chapter_context_index(passages)
    all_assignment_rows: list[dict[str, Any]] = []
    manifest_reports: list[dict[str, Any]] = []
    prepared_at = time.time()
    for number in range(assignments):
        assignment_id = f"chatgpt-production-{number + 1:03d}"
        batch = selected[number * batch_size:(number + 1) * batch_size]
        run_id = f"assignment:{assignment_id}"
        in_agent._mark_claimed(batch, task_ledger, run_id)
        manifest_path = CHATGPT_ROOT / f"{MANIFEST_PREFIX}{number + 1:03d}.jsonl"
        tasks = [in_agent._manifest_task(passage, "open_world_passage_extraction",
                                         passages, hints, context_index)
                 for passage in batch]
        for task in tasks:
            task.update({
                "assignment_id": assignment_id,
                "assignment_status": "prepared",
                "assigned_worker": "ChatGPT",
                "manifest_prepared_at": prepared_at,
                "selection_track": "chatgpt_production_assignments_v1",
                "source_text_included": True,
                "remote_processing_authorized": False,
            })
        # Attach assignment metadata to all five ledger task kinds so later
        # retries and completion updates remain attributable.
        selected_ids = {str(passage["id"]) for passage in batch}
        for row in task_ledger:
            if str(row.get("passage_id")) in selected_ids:
                row.update({
                    "assignment_id": assignment_id,
                    "assignment_status": "prepared",
                    "assigned_worker": "ChatGPT",
                    "manifest_path": str(manifest_path.relative_to(ROOT)).replace("\\", "/"),
                    "prepared_at": prepared_at,
                })
        write_jsonl(manifest_path, tasks)
        assignment_rows = _assignment_rows(assignment_id, manifest_path, tasks, prepared_at)
        all_assignment_rows.extend(assignment_rows)
        manifest_reports.append({
            "assignment_id": assignment_id,
            "manifest": str(manifest_path.relative_to(ROOT)).replace("\\", "/"),
            "task_count": len(tasks),
            "passage_count": len({task["passage_id"] for task in tasks}),
            "books": dict(Counter(task.get("book") for task in tasks)),
            "section_types": dict(Counter(task.get("section_type") for task in tasks)),
            "passage_ids_sha256": hashlib.sha256(
                "\n".join(task["passage_id"] for task in tasks).encode("utf-8")
            ).hexdigest(),
            "manifest_sha256": _sha256(manifest_path),
        })

    # Persist task claims before the assignment ledger.  A rerun can inspect
    # the authoritative ledger and will refuse to select these passages again.
    write_jsonl(in_agent.TASK_LEDGER_PATH, task_ledger)
    prior_assignments = _read_jsonl(LEDGER_PATH)
    prior_ids = {str(row.get("id")) for row in prior_assignments if row.get("id")}
    merged = prior_assignments + [row for row in all_assignment_rows
                                  if row["id"] not in prior_ids]
    write_jsonl(LEDGER_PATH, merged)
    report = {
        "version": "chatgpt-assignment-ledger-v1",
        "status": "prepared",
        "assignments": assignments,
        "batch_size": batch_size,
        "total_passages": total,
        "selected_passages": len(selected),
        "unique_passage_ids": len({row["passage_id"] for row in all_assignment_rows}),
        "unique_task_ids": len({row["task_id"] for row in all_assignment_rows}),
        "manifest_reports": manifest_reports,
        "assignment_ledger": str(LEDGER_PATH.relative_to(ROOT)).replace("\\", "/"),
        "excluded_prior_passages": len(excluded),
        "corpus_passages": len(passages),
        "task_ledger_rows_after": len(task_ledger),
        "remote_processing_authorized": False,
        "source_text_included": True,
        "non_overlap_verified": len({row["passage_id"] for row in all_assignment_rows}) == total,
        "runtime_seconds": round(time.perf_counter() - started, 3),
        "limitations": [
            "Assignments are local and prepared only; no canonical text was transmitted.",
            "Returned readings must preserve task IDs, source hashes, ontology and prompt versions.",
            "Model-generated assertions remain candidate-only pending local validation and review.",
        ],
    }
    write_json(REPORT_PATH, report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assignments", type=int, default=DEFAULT_ASSIGNMENTS)
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument("--register-existing", default=None,
                        help="Register one pre-ledger JSONL manifest without selecting or claiming work")
    parser.add_argument("--assignment-id", default=None,
                        help="Stable ID used with --register-existing")
    args = parser.parse_args()
    if args.register_existing:
        manifest_path = Path(args.register_existing)
        if not manifest_path.is_absolute():
            manifest_path = ROOT / manifest_path
        assignment_id = args.assignment_id or f"chatgpt-existing-{manifest_path.stem}"
        report = register_existing_manifest(manifest_path, assignment_id)
        print(json.dumps({"status": report["status"], "assignment_id": assignment_id,
                          "task_count": report["task_count"]}, sort_keys=True))
        return
    report = prepare(args.assignments, args.batch_size)
    print(json.dumps({
        "status": report["status"],
        "assignments": report["assignments"],
        "total_passages": report["total_passages"],
        "runtime_seconds": report["runtime_seconds"],
    }, sort_keys=True))


if __name__ == "__main__":
    main()
