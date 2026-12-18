"""Reconcile and import ChatGPT batch readings without re-extraction.

The ChatGPT bundles are source-authored candidate readings.  This command
binds each reading to its manifest task and current canonical passage, runs the
existing strict result validator, then imports only missing valid tasks through
the session-scoped task-exchange materializer.  It is resumable: valid task IDs
already present in the result ledger are skipped, and each import chunk writes a
checkpoint before the next chunk.
"""
from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from pathlib import Path
from typing import Any

from pipeline import write_json, write_jsonl
from task_exchange import (
    RESULT_LEDGER_PATH,
    _iter_jsonl,
    _load_passages,
    _passage_hash,
    import_results,
    validate_result,
)

ROOT = Path(__file__).resolve().parent
CHATGPT_ROOT = ROOT / "data" / "ChatGPT"
STAGE_ROOT = ROOT / "cache" / "in_agent_semantic" / "chatgpt_batches_6_43"
REPORT_PATH = ROOT / "reports" / "chatgpt_batches_6_43_integration.json"
TASK_LEDGER_PATH = ROOT / "cache" / "in_agent_semantic" / "task_ledger.jsonl"
BATCHES = tuple(range(6, 44))


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid JSON in {path}:{line_number}: {exc}") from exc
        if not isinstance(value, dict):
            raise ValueError(f"non-object JSON row in {path}:{line_number}")
        rows.append(value)
    return rows


def _pick_manifest(batch: int) -> Path | None:
    candidates = sorted(CHATGPT_ROOT.glob(f"chatgpt_batch{batch}_*_manifest*.jsonl"))
    if not candidates:
        return None
    # Prefer the established non-reconstructed name when both are present.
    preferred = [path for path in candidates if "reconstructed" not in path.name]
    return preferred[0] if preferred else candidates[0]


def _pick_readings(batch: int) -> Path | None:
    candidates = sorted(CHATGPT_ROOT.glob(f"chatgpt_batch{batch}_*_readings.jsonl"))
    return candidates[0] if candidates else None


def _completed_ids() -> set[str]:
    return {
        str(row.get("task_id"))
        for row in _iter_jsonl(RESULT_LEDGER_PATH)
        if row.get("task_id")
        and row.get("validation_status") == "valid"
        and row.get("execution_status") in {"completed", "completed_empty"}
    }


def _audit(passages: dict[str, dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    completed = _completed_ids()
    seen_tasks: dict[str, int] = {}
    eligible: list[dict[str, Any]] = []
    batch_reports: list[dict[str, Any]] = []
    totals = Counter()
    for batch in BATCHES:
        manifest_path = _pick_manifest(batch)
        readings_path = _pick_readings(batch)
        if not manifest_path or not readings_path:
            batch_reports.append({
                "batch": batch,
                "status": "missing_file",
                "manifest": str(manifest_path) if manifest_path else None,
                "readings": str(readings_path) if readings_path else None,
            })
            totals["missing_batches"] += 1
            continue
        manifest_rows = read_jsonl(manifest_path)
        reading_rows = read_jsonl(readings_path)
        tasks = {str(row.get("task_id")): row for row in manifest_rows if row.get("task_id")}
        duplicate_ids: list[str] = []
        local_seen: set[str] = set()
        valid = already = missing = rejected = 0
        invalid_reasons: Counter[str] = Counter()
        for reading in reading_rows:
            task_id = str(reading.get("task_id") or reading.get("id") or "")
            if not task_id:
                rejected += 1
                invalid_reasons["missing_task_id"] += 1
                continue
            if task_id in local_seen:
                duplicate_ids.append(task_id)
                totals["duplicate_reading_rows"] += 1
                continue
            local_seen.add(task_id)
            if task_id in seen_tasks:
                duplicate_ids.append(task_id)
                totals["duplicate_cross_batch_rows"] += 1
                continue
            seen_tasks[task_id] = batch
            task = tasks.get(task_id)
            passage = passages.get(str(reading.get("passage_id") or ""))
            if not task or not passage:
                rejected += 1
                invalid_reasons["unknown_task_or_passage"] += 1
                continue
            valid_result, errors, _normalized = validate_result(reading, task, passage)
            if not valid_result:
                rejected += 1
                for error in errors:
                    invalid_reasons[error] += 1
                continue
            valid += 1
            if task_id in completed:
                already += 1
                continue
            missing += 1
            eligible.append({"batch": batch, "task": task, "reading": reading})
        report = {
            "batch": batch,
            "status": "audited",
            "manifest": str(manifest_path.relative_to(ROOT)).replace("\\", "/"),
            "readings": str(readings_path.relative_to(ROOT)).replace("\\", "/"),
            "manifest_rows": len(manifest_rows),
            "reading_rows": len(reading_rows),
            "unique_reading_task_ids": len(local_seen),
            "valid_rows": valid,
            "already_valid_completed": already,
            "eligible_missing_import": missing,
            "rejected_rows": rejected,
            "duplicate_task_ids": sorted(set(duplicate_ids)),
            "invalid_reasons": dict(invalid_reasons),
            "candidate_only": True,
            "promotion_authorized": False,
        }
        batch_reports.append(report)
        totals["manifest_rows"] += len(manifest_rows)
        totals["reading_rows"] += len(reading_rows)
        totals["valid_rows"] += valid
        totals["already_valid_completed"] += already
        totals["eligible_missing_import"] += missing
        totals["rejected_rows"] += rejected
    audit = {
        "version": "chatgpt-batches-6-43-integration-v1",
        "batch_range": [6, 43],
        "batch_count": len(BATCHES),
        "batches": batch_reports,
        "totals": dict(totals),
        "current_result_ledger_valid_completed": len(completed),
        "current_corpus_passages": len(passages),
        "candidate_only": True,
        "promotion_authorized": False,
    }
    return eligible, audit


def _update_task_ledger(completed_ids: set[str], source_paths: dict[str, str]) -> dict[str, int]:
    rows = read_jsonl(TASK_LEDGER_PATH)
    by_id = {str(row.get("task_id")): row for row in rows if row.get("task_id")}
    updated = missing = 0
    now = time.time()
    for task_id in sorted(completed_ids):
        row = by_id.get(task_id)
        if row is None:
            missing += 1
            continue
        if row.get("task_kind") != "open_world_passage_extraction":
            continue
        if row.get("status") != "completed" or row.get("external_source") != "ChatGPT":
            row.update({
                "status": "completed",
                "completed_at": now,
                "external_source": "ChatGPT",
                "candidate_only": True,
                "promotion_authorized": False,
                "result_path": source_paths.get(task_id),
            })
            updated += 1
    # Missing task rows are not silently invented: the manifest/task ledger is
    # authoritative. They are reported for follow-up instead.
    if updated:
        write_jsonl(TASK_LEDGER_PATH, rows)
    return {"updated_open_world_rows": updated, "missing_task_rows": missing}


def _batch_result_paths() -> dict[str, str]:
    """Return source bundle paths for every batch task, including prior runs.

    The first import attempt can publish candidates and the result ledger before
    a process terminates.  Rebuilding this map from the authoritative ChatGPT
    bundles lets a later idempotent run repair only the task-ledger state that
    corresponds to these already-validated readings.
    """
    paths: dict[str, str] = {}
    for batch in BATCHES:
        reading_path = _pick_readings(batch)
        if not reading_path:
            continue
        relative = str(reading_path.relative_to(ROOT)).replace("\\", "/")
        for row in read_jsonl(reading_path):
            task_id = str(row.get("task_id") or row.get("id") or "")
            if task_id:
                paths[task_id] = relative
    return paths


def _batch_task_ids() -> set[str]:
    task_ids: set[str] = set()
    for batch in BATCHES:
        manifest_path = _pick_manifest(batch)
        if manifest_path:
            task_ids.update(
                str(row["task_id"])
                for row in read_jsonl(manifest_path)
                if row.get("task_id")
            )
    return task_ids


def _batch_for_task() -> dict[str, int]:
    mapping: dict[str, int] = {}
    for batch in BATCHES:
        manifest_path = _pick_manifest(batch)
        if manifest_path:
            for row in read_jsonl(manifest_path):
                if row.get("task_id"):
                    mapping[str(row["task_id"])] = batch
    return mapping


def _staged_task_ids() -> set[str]:
    task_ids: set[str] = set()
    for manifest_path in STAGE_ROOT.glob("chunks/manifest_*.jsonl"):
        task_ids.update(
            str(row["task_id"])
            for row in read_jsonl(manifest_path)
            if row.get("task_id")
        )
    return task_ids


def _recover_chunk_history() -> list[dict[str, Any]]:
    """Recover durable chunk checkpoints when a later repair run rewrites report.

    Candidate and result-ledger publication is durable per chunk.  A process
    can therefore be interrupted after those writes but before the wrapper's
    top-level report is finalized.  The staged manifests are sufficient to
    reconstruct the row-level checkpoint history without re-importing rows.
    """
    history: list[dict[str, Any]] = []
    offset = 0
    for manifest_path in sorted(STAGE_ROOT.glob("chunks/manifest_*.jsonl")):
        try:
            chunk_number = int(manifest_path.stem.rsplit("_", 1)[1])
        except (ValueError, IndexError):
            continue
        result_path = manifest_path.with_name(manifest_path.name.replace("manifest_", "results_"))
        if not result_path.exists():
            continue
        rows = len(read_jsonl(manifest_path))
        history.append({
            "chunk": chunk_number,
            "offset": offset,
            "rows": rows,
            "result_path": str(result_path.relative_to(ROOT)).replace("\\", "/"),
            "manifest_path": str(manifest_path.relative_to(ROOT)).replace("\\", "/"),
            "status": "durable_import_chunk",
            "recovered_from_checkpoint": True,
            "candidate_only": True,
            "promotion_authorized": False,
        })
        offset += rows
    return history


def run(*, execute: bool = False, chunk_size: int = 500) -> dict[str, Any]:
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    started = time.perf_counter()
    passages = _load_passages()
    eligible, audit = _audit(passages)
    report: dict[str, Any] = {
        **audit,
        "status": "audit_only",
        "execute_requested": execute,
        "chunk_size": chunk_size,
        "chunks": [],
        "runtime_seconds": 0.0,
    }
    if execute:
        recovered_chunks = _recover_chunk_history()
        if recovered_chunks:
            report["historical_chunks"] = len(recovered_chunks)
            report["historical_imported_rows"] = sum(row["rows"] for row in recovered_chunks)
            # If this is a ledger-repair/idempotency run, retain the durable
            # chunk history instead of replacing it with an empty list.
            if not eligible:
                report["chunks"] = recovered_chunks
        completed_batch_ids = _batch_task_ids().intersection(_completed_ids())
        staged_task_ids = _staged_task_ids()
        report["integrated_batch_rows"] = len(completed_batch_ids)
        report["staged_imported_rows"] = len(completed_batch_ids.intersection(staged_task_ids))
        report["durable_unstaged_rows"] = len(completed_batch_ids - staged_task_ids)
        task_batches = _batch_for_task()
        report["durable_unstaged_rows_by_batch"] = dict(sorted(Counter(
            task_batches[task_id]
            for task_id in completed_batch_ids - staged_task_ids
            if task_id in task_batches
        ).items()))
    if not execute:
        report["runtime_seconds"] = round(time.perf_counter() - started, 3)
        write_json(REPORT_PATH, report)
        return report
    STAGE_ROOT.mkdir(parents=True, exist_ok=True)
    chunks_dir = STAGE_ROOT / "chunks"
    chunks_dir.mkdir(parents=True, exist_ok=True)
    completed_ids = _completed_ids()
    from groq_semantic import SemanticMaterializationContext
    materialization_context = SemanticMaterializationContext()
    imported_task_paths: dict[str, str] = {}
    for offset in range(0, len(eligible), chunk_size):
        chunk_number = offset // chunk_size + 1
        chunk = eligible[offset:offset + chunk_size]
        result_rows = [item["reading"] for item in chunk]
        manifest_rows = [item["task"] for item in chunk]
        result_path = chunks_dir / f"results_{chunk_number:04d}.jsonl"
        manifest_path = chunks_dir / f"manifest_{chunk_number:04d}.jsonl"
        write_jsonl(result_path, result_rows)
        write_jsonl(manifest_path, manifest_rows)
        import_report = import_results(
            result_path=result_path,
            task_manifest_path=manifest_path,
            provider_label="ChatGPT in-session extraction",
            extraction_method="chatgpt_in_session_semantic_v1",
            candidate_stem="in_agent_semantic",
            progress_every=25,
            passage_index=passages,
            completed_task_ids=completed_ids,
            materialization_context=materialization_context,
        )
        # ``eligible`` entries are envelopes containing the manifest task and
        # source reading.  Use the manifest task id here (rather than looking
        # for a top-level task_id on the envelope) so a successful import can
        # be checkpointed after candidate and result-ledger publication.
        imported_ids = {
            str(item["task"].get("task_id"))
            for item in chunk
            if item.get("task", {}).get("task_id")
            and str(item["task"].get("task_id")) in completed_ids
        }
        for task_id in imported_ids:
            imported_task_paths[task_id] = str(result_path.relative_to(ROOT)).replace("\\", "/")
        chunk_report = {
            "chunk": chunk_number,
            "offset": offset,
            "rows": len(chunk),
            "result_path": str(result_path.relative_to(ROOT)).replace("\\", "/"),
            "manifest_path": str(manifest_path.relative_to(ROOT)).replace("\\", "/"),
            "import": import_report,
            "completed_task_ids": len(imported_ids),
        }
        report["chunks"].append(chunk_report)
        report["status"] = "importing"
        report["completed_during_run"] = sum(item["completed_task_ids"] for item in report["chunks"])
        report["runtime_seconds"] = round(time.perf_counter() - started, 3)
        write_json(REPORT_PATH, report)
    # Reconcile every valid task represented by batches 6--43, not only rows
    # imported in this process.  This repairs an interrupted publication where
    # candidates/result-ledger rows were durable but the task-ledger update was
    # not, while leaving unrelated task kinds untouched.
    batch_paths = _batch_result_paths()
    valid_batch_ids = set(batch_paths).intersection(_completed_ids())
    ledger_update = _update_task_ledger(valid_batch_ids, batch_paths)
    report["status"] = "complete"
    report["ledger_update"] = ledger_update
    report["completed_during_run"] = len(imported_task_paths)
    report["runtime_seconds"] = round(time.perf_counter() - started, 3)
    report["candidate_only"] = True
    report["promotion_authorized"] = False
    write_json(REPORT_PATH, report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--chunk-size", type=int, default=500)
    args = parser.parse_args()
    print(json.dumps(run(execute=args.execute, chunk_size=args.chunk_size), ensure_ascii=True))
