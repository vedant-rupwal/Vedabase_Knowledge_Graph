"""Prepare non-overlapping ChatGPT assignments for batches 15--24.

This is an assignment-only operation.  It reuses the canonical passage loader,
task identity, context indexing, ontology and claim lifecycle from
``in_agent_semantic_production``.  It never performs extraction, fabricates
readings, promotes assertions, or compiles the graph.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import in_agent_semantic_production as in_agent
import task_exchange
from pipeline import write_json, write_jsonl


ROOT = Path(__file__).resolve().parent
CHATGPT_ROOT = ROOT / "data" / "ChatGPT"
ASSIGNMENT_LEDGER_PATH = CHATGPT_ROOT / "chatgpt_assignment_ledger.jsonl"
TASK_LEDGER_PATH = in_agent.TASK_LEDGER_PATH
RESULT_LEDGER_PATH = task_exchange.RESULT_LEDGER_PATH
DISCOVERY_MANIFEST_PATH = ROOT / "registry" / "discovery_passage_manifest.jsonl"
REPORT_PATH = ROOT / "reports" / "chatgpt_batches_15_24_assignment_reconciliation.json"
FIRST_BATCH = 15
LAST_BATCH = 24
BATCH_SIZE = 500

SECTION_RANK = {
    "purport": 0,
    "prose": 1,
    "translation": 2,
    "chapter_summary": 3,
    "synonyms": 4,
    "original": 5,
    "transliteration": 6,
}
ACTIVE_ASSIGNMENT_STATUSES = {"prepared", "prepared_existing", "claimed", "retryable"}
TERMINAL_ASSIGNMENT_STATUSES = {"completed", "rejected", "closed", "cancelled"}


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError(f"expected object at {path}:{line_number}")
            rows.append(value)
    return rows


def _atomic_write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        write_jsonl(temporary, rows)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _book_slug(passage: dict[str, Any]) -> str:
    passage_id = str(passage.get("id") or "")
    match = re.search(r"passage:(?:[^:]+):([^:]+):", passage_id, re.IGNORECASE)
    if match:
        return match.group(1).lower()
    return in_agent._book_for_passage(passage)


def _discovery_manifest_ids() -> set[str]:
    return {str(row.get("passage_id")) for row in _read_jsonl(DISCOVERY_MANIFEST_PATH)
            if row.get("passage_id")}


def _unresolved_passage_ids() -> set[str]:
    paths = [ROOT / "graph" / "review" / "unresolved_mentions.jsonl",
             ROOT / "graph" / "review" / "semantic_unresolved_identities.jsonl"]
    result: set[str] = set()
    for path in paths:
        result.update(str(row.get("passage_id")) for row in _read_jsonl(path)
                      if row.get("passage_id"))
    return result


def _source_ref(passage: dict[str, Any]) -> str:
    return str(passage.get("reference") or passage.get("canonical_ref") or
               passage.get("id") or "")


def _all_reserved_passages(assignment_rows: list[dict[str, Any]],
                           manifest_rows: list[dict[str, Any]],
                           reading_rows: list[dict[str, Any]],
                           task_rows: list[dict[str, Any]],
                           result_rows: list[dict[str, Any]]) -> set[str]:
    """Exclude every passage already assigned, claimed, read or completed."""

    reserved: set[str] = set()
    for rows in (assignment_rows, manifest_rows, reading_rows, task_rows):
        reserved.update(str(row.get("passage_id")) for row in rows
                        if row.get("passage_id"))
    valid_result_task_ids = {
        str(row.get("task_id")) for row in result_rows
        if row.get("task_id")
        and row.get("validation_status") == "valid"
        and row.get("execution_status") in task_exchange.COMPLETED_RESULT_STATUSES
    }
    task_to_passage = {str(row.get("task_id")): str(row.get("passage_id"))
                       for row in result_rows if row.get("task_id") and row.get("passage_id")}
    reserved.update(task_to_passage[task_id] for task_id in valid_result_task_ids
                    if task_id in task_to_passage)
    return reserved


def _assignment_rows(assignment_id: str, manifest_path: Path,
                     tasks: list[dict[str, Any]], prepared_at: float) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    relative_manifest = str(manifest_path.relative_to(ROOT)).replace("\\", "/")
    for index, task in enumerate(tasks):
        rows.append({
            "id": f"assignment:{assignment_id}:{index:04d}",
            "assignment_id": assignment_id,
            "assignment_status": "prepared",
            "assigned_worker": "ChatGPT",
            "manifest_path": relative_manifest,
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


def _priority_key(passage: dict[str, Any], new_ids: set[str], unresolved_ids: set[str],
                  corpus_counts: Counter[str]) -> tuple[Any, ...]:
    book = _book_slug(passage)
    section = str(passage.get("section_type") or "")
    passage_id = str(passage.get("id") or "")
    is_new_substantive = passage_id in new_ids and book in {"sb", "cc"}
    # New SB/CC material is first; then remaining BG; then underrepresented
    # works (including letters); finally older SB/CC material.
    if is_new_substantive:
        pool = 0
    elif book == "bg":
        pool = 1
    elif book not in {"sb", "cc"}:
        pool = 2
    else:
        pool = 3
    unresolved_rank = 0 if passage_id in unresolved_ids else 1
    section_rank = SECTION_RANK.get(section, 9)
    # Lower source counts receive preference within the underrepresented pool.
    representation_rank = corpus_counts.get(book, 0) if pool == 2 else 0
    chapter_key = in_agent._chapter_sort_key(passage)
    return (pool, unresolved_rank, section_rank, representation_rank, chapter_key, passage_id)


def _existing_files() -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    manifests: list[dict[str, Any]] = []
    readings: list[dict[str, Any]] = []
    for path in sorted(CHATGPT_ROOT.glob("*manifest*.jsonl")):
        manifests.extend(_read_jsonl(path))
    for path in sorted(CHATGPT_ROOT.glob("*readings*.jsonl")):
        readings.extend(_read_jsonl(path))
    assignments = _read_jsonl(ASSIGNMENT_LEDGER_PATH)
    return assignments, manifests, readings


def _validate_tasks(tasks: list[dict[str, Any]], passages: dict[str, dict[str, Any]]) -> dict[str, Any]:
    task_ids = [str(task.get("task_id")) for task in tasks]
    passage_ids = [str(task.get("passage_id")) for task in tasks]
    missing = [pid for pid in passage_ids if pid not in passages]
    hash_mismatches = [pid for pid in passage_ids
                       if pid in passages and task_exchange._passage_hash(passages[pid]) !=
                       str(next(task["source_hash"] for task in tasks if task["passage_id"] == pid))]
    fingerprints = {
        "ontology_sha256": sorted({str(task.get("ontology_sha256")) for task in tasks}),
        "prompt_version": sorted({str(task.get("prompt_version")) for task in tasks}),
        "schema_version": sorted({str(task.get("schema_version")) for task in tasks}),
        "task_config_version": sorted({str(task.get("task_config_version")) for task in tasks}),
    }
    return {
        "task_count": len(tasks),
        "unique_task_ids": len(set(task_ids)),
        "unique_passage_ids": len(set(passage_ids)),
        "missing_passages": missing,
        "source_hash_mismatches": hash_mismatches,
        "fingerprints": fingerprints,
        "fingerprints_valid": all(len(values) == 1 and values[0] not in {"None", ""}
                                   for values in fingerprints.values()),
    }


def prepare() -> dict[str, Any]:
    started = time.perf_counter()
    batch_numbers = list(range(FIRST_BATCH, LAST_BATCH + 1))
    target_total = len(batch_numbers) * BATCH_SIZE
    target_paths = [CHATGPT_ROOT / f"chatgpt_batch{number}_500_manifest.jsonl"
                    for number in batch_numbers]
    existing_target_paths = [str(path.relative_to(ROOT)).replace("\\", "/")
                             for path in target_paths if path.exists()]
    if existing_target_paths:
        raise RuntimeError(f"target manifests already exist: {existing_target_paths}")

    passages = task_exchange._load_passages()
    task_rows = _read_jsonl(TASK_LEDGER_PATH)
    result_rows = _read_jsonl(RESULT_LEDGER_PATH)
    assignment_rows, prior_manifest_rows, prior_reading_rows = _existing_files()
    # Recover only stale claims; no valid-completed row is altered.
    recovered_passages = in_agent._recover_interrupted(task_rows)
    if recovered_passages:
        _atomic_write_jsonl(TASK_LEDGER_PATH, task_rows)

    reserved = _all_reserved_passages(assignment_rows, prior_manifest_rows,
                                      prior_reading_rows, task_rows, result_rows)
    new_ids = set(passages) - _discovery_manifest_ids()
    unresolved_ids = _unresolved_passage_ids()
    corpus_counts = Counter(_book_slug(passage) for passage in passages.values())
    candidates = []
    for passage in passages.values():
        passage_id = str(passage.get("id") or "")
        if not passage_id or passage_id in reserved:
            continue
        if not str(passage.get("content") or "").strip():
            continue
        candidates.append(passage)
    candidates.sort(key=lambda row: _priority_key(row, new_ids, unresolved_ids, corpus_counts))
    selected = candidates[:target_total]
    if len(selected) < target_total:
        raise RuntimeError(f"only {len(selected)} eligible non-overlapping passages available; need {target_total}")

    hints = in_agent._upstream_hint_index()
    context_index = in_agent._chapter_context_index(passages)
    task_ledger_after = list(task_rows)
    prior_assignment_ids = {str(row.get("id")) for row in assignment_rows if row.get("id")}
    new_assignment_rows: list[dict[str, Any]] = []
    manifest_reports: list[dict[str, Any]] = []
    all_tasks: list[dict[str, Any]] = []
    prepared_at = time.time()
    task_ids_seen: set[str] = set()
    passage_ids_seen: set[str] = set()

    for offset, number in enumerate(batch_numbers):
        assignment_id = f"chatgpt-batch-{number}"
        batch = selected[offset * BATCH_SIZE:(offset + 1) * BATCH_SIZE]
        manifest_path = CHATGPT_ROOT / f"chatgpt_batch{number}_500_manifest.jsonl"
        tasks = [in_agent._manifest_task(passage, "open_world_passage_extraction",
                                         passages, hints, context_index)
                 for passage in batch]
        for task in tasks:
            task.update({
                "assignment_id": assignment_id,
                "assignment_status": "prepared",
                "assigned_worker": "ChatGPT",
                "manifest_prepared_at": prepared_at,
                "selection_track": "chatgpt_batches_15_24_v1",
                "source_text_included": True,
                "remote_processing_authorized": False,
            })
        validation = _validate_tasks(tasks, passages)
        if validation["task_count"] != BATCH_SIZE or validation["unique_passage_ids"] != BATCH_SIZE:
            raise RuntimeError(f"batch {number} failed cardinality validation: {validation}")
        if validation["missing_passages"] or validation["source_hash_mismatches"] or not validation["fingerprints_valid"]:
            raise RuntimeError(f"batch {number} failed integrity validation: {validation}")
        for task in tasks:
            task_id = str(task["task_id"])
            passage_id = str(task["passage_id"])
            if task_id in task_ids_seen or passage_id in passage_ids_seen:
                raise RuntimeError(f"new-manifest overlap at {task_id}/{passage_id}")
            task_ids_seen.add(task_id)
            passage_ids_seen.add(passage_id)
        _atomic_write_jsonl(manifest_path, tasks)
        assignment_rows_for_batch = _assignment_rows(assignment_id, manifest_path, tasks, prepared_at)
        new_assignment_rows.extend(assignment_rows_for_batch)
        all_tasks.extend(tasks)
        manifest_reports.append({
            "batch": number,
            "assignment_id": assignment_id,
            "manifest": str(manifest_path.relative_to(ROOT)).replace("\\", "/"),
            "manifest_sha256": _sha256(manifest_path),
            "task_count": len(tasks),
            "passage_count": len({task["passage_id"] for task in tasks}),
            "source_distribution": dict(Counter(_book_slug(passages[task["passage_id"]]) for task in tasks)),
            "section_type_distribution": dict(Counter(str(task.get("section_type")) for task in tasks)),
            "new_sb_cc_passages": sum(str(task["passage_id"]) in new_ids and
                                       _book_slug(passages[task["passage_id"]]) in {"sb", "cc"}
                                       for task in tasks),
            "unresolved_context_passages": sum(str(task["passage_id"]) in unresolved_ids for task in tasks),
            "integrity": validation,
        })

    # Reserve all five task kinds atomically in the authoritative task ledger.
    in_agent._mark_claimed(selected, task_ledger_after, "run:chatgpt-batches-15-24")
    _atomic_write_jsonl(TASK_LEDGER_PATH, task_ledger_after)
    if any(str(row.get("id")) in prior_assignment_ids for row in new_assignment_rows):
        raise RuntimeError("assignment ledger ID collision")
    _atomic_write_jsonl(ASSIGNMENT_LEDGER_PATH, assignment_rows + new_assignment_rows)

    valid_result_task_ids = {
        str(row.get("task_id")) for row in result_rows
        if row.get("task_id") and row.get("validation_status") == "valid"
        and row.get("execution_status") in task_exchange.COMPLETED_RESULT_STATUSES
    }
    selected_result_overlap = len(valid_result_task_ids & task_ids_seen)
    selected_prior_overlap = len(passage_ids_seen & reserved)
    assignment_passage_ids = [str(row.get("passage_id")) for row in new_assignment_rows]
    report = {
        "version": "chatgpt-batches-15-24-assignment-reconciliation-v1",
        "status": "prepared",
        "batch_range": {"first": FIRST_BATCH, "last": LAST_BATCH},
        "batch_size": BATCH_SIZE,
        "requested_passages": target_total,
        "prepared_passages": len(passage_ids_seen),
        "baseline_valid_completed_readings": len({str(row.get("task_id")) for row in result_rows
                                                  if row.get("task_id") and row.get("validation_status") == "valid"
                                                  and row.get("execution_status") in task_exchange.COMPLETED_RESULT_STATUSES}),
        "task_ledger_before_rows": len(task_rows),
        "task_ledger_after_rows": len(task_ledger_after),
        "task_ledger_recovered_stale_passages": recovered_passages,
        "assignment_ledger_before_rows": len(assignment_rows),
        "assignment_ledger_after_rows": len(assignment_rows) + len(new_assignment_rows),
        "manifest_reports": manifest_reports,
        "overlap_checks": {
            "new_manifest_passages": len(passage_ids_seen),
            "new_manifest_task_ids": len(task_ids_seen),
            "cross_batch_passage_overlap": target_total - len(passage_ids_seen),
            "cross_batch_task_overlap": target_total - len(task_ids_seen),
            "prior_reserved_passage_overlap": selected_prior_overlap,
            "valid_completed_task_overlap": selected_result_overlap,
            "active_assignment_overlap": selected_prior_overlap,
            "missing_source_passages": sum(1 for pid in passage_ids_seen if pid not in passages),
            "source_hash_mismatches": sum(
                1 for task in all_tasks
                if task_exchange._passage_hash(passages[task["passage_id"]]) != task["source_hash"]
            ),
            "ontology_fingerprint_invalid": sum(
                1 for task in all_tasks if not task.get("ontology_sha256")
            ),
        },
        "source_distribution": dict(Counter(_book_slug(passages[pid]) for pid in passage_ids_seen)),
        "section_type_distribution": dict(Counter(
            str(task.get("section_type")) for task in all_tasks
        )),
        "new_sb_cc_passages": sum(pid in new_ids and _book_slug(passages[pid]) in {"sb", "cc"}
                                   for pid in passage_ids_seen),
        "unresolved_context_passages": sum(pid in unresolved_ids for pid in passage_ids_seen),
        "corpus_passages": len(passages),
        "eligible_unassigned_after_preparation": len(candidates) - target_total,
        "remote_processing_authorized": False,
        "source_text_included": True,
        "automatic_promotion": False,
        "runtime_seconds": round(time.perf_counter() - started, 3),
        "limitations": [
            "Assignments are prepared locally; no remote inference was executed.",
            "Returned readings must retain task IDs, source hashes, evidence spans and fingerprints.",
            "All future semantic rows remain candidate-only pending local validation and review.",
        ],
    }
    if any(report["overlap_checks"][key] for key in (
            "cross_batch_passage_overlap", "cross_batch_task_overlap",
            "prior_reserved_passage_overlap", "valid_completed_task_overlap",
            "active_assignment_overlap", "missing_source_passages",
            "source_hash_mismatches", "ontology_fingerprint_invalid")):
        raise RuntimeError(f"assignment integrity checks failed: {report['overlap_checks']}")
    write_json(REPORT_PATH, report)
    return report


if __name__ == "__main__":
    result = prepare()
    print(json.dumps({
        "status": result["status"],
        "batches": result["batch_range"],
        "prepared_passages": result["prepared_passages"],
        "baseline_valid_completed_readings": result["baseline_valid_completed_readings"],
        "eligible_unassigned_after_preparation": result["eligible_unassigned_after_preparation"],
        "report": str(REPORT_PATH.relative_to(ROOT)).replace("\\", "/"),
    }, ensure_ascii=False, sort_keys=True))
