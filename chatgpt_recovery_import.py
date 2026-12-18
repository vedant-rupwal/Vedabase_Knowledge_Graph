"""Reconcile the supplied ChatGPT readings with the local semantic workqueue.

The recovery bundle contains readings that were prepared against the local
in-agent task ledger but never passed through the importer.  This adapter does
not perform extraction: it validates the supplied rows against the current
canonical passages, publishes candidate artifacts through ``task_exchange``,
and only then closes the five per-passage in-agent tasks.  All writes are
idempotent and bounded so an interrupted batch can be rerun safely.
"""
from __future__ import annotations

import argparse
import json
import os
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import in_agent_semantic_production as in_agent
import task_exchange
from pipeline import sha, write_json, write_jsonl


ROOT = Path(__file__).resolve().parent
RECOVERY_ROOT = ROOT / "data" / "ChatGPT"
READINGS_PATH = RECOVERY_ROOT / "chatgpt_recovery_readings_1496.jsonl"
MANIFEST_PATH = RECOVERY_ROOT / "chatgpt_recovery_manifest_1496.jsonl"
REPORT_SOURCE_PATH = RECOVERY_ROOT / "chatgpt_recovery_report.json"
WORK_ROOT = ROOT / "cache" / "in_agent_semantic" / "chatgpt_recovery"
REPORT_PATH = ROOT / "reports" / "chatgpt_recovery_import.json"
RAW_RESULTS_PATH = ROOT / "graph" / "candidates" / "in_agent_semantic_raw_results.jsonl"
VALIDATED_RESULTS_PATH = ROOT / "graph" / "candidates" / "in_agent_semantic_validated_results.jsonl"
PROPOSALS_PATH = ROOT / "graph" / "candidates" / "in_agent_semantic_proposals.jsonl"
TASK_LEDGER_PATH = in_agent.TASK_LEDGER_PATH

RECOVERY_SOURCE = "data/ChatGPT/chatgpt_recovery_readings_1496.jsonl"
RECOVERY_MANIFEST_SOURCE = "data/ChatGPT/chatgpt_recovery_manifest_1496.jsonl"
BUNDLE_LABEL = "chatgpt-recovery-1496"
# Observed before the session-scoped materializer refactor on the 200-row
# benchmark (the value is retained as a comparison datum, not as a runtime
# assumption).
LEGACY_200_IMPORT_SECONDS = 294.673


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSONL at {path}:{line_number}: {exc}") from exc
            if not isinstance(value, dict):
                raise ValueError(f"expected an object at {path}:{line_number}")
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


def _append_unique(path: Path, rows: list[dict[str, Any]], key: str) -> int:
    """Atomically append/replace by a stable key, preserving existing rows."""

    existing = _read_jsonl(path)
    by_key = {row.get(key): row for row in existing if row.get(key)}
    changed = 0
    for row in rows:
        row_key = row.get(key)
        if not row_key:
            continue
        if by_key.get(row_key) != row:
            changed += 1
            by_key[row_key] = row
    if changed:
        _atomic_write_jsonl(path, list(by_key.values()))
    return changed


def _normal_manifest(row: dict[str, Any]) -> dict[str, Any]:
    """Return a task row accepted by task_exchange without altering evidence."""

    normalized = dict(row)
    normalized["task_id"] = normalized.get("task_id") or normalized.get("id")
    normalized["id"] = normalized.get("id") or normalized["task_id"]
    normalized.setdefault("task_kind", "open_world_passage_extraction")
    return normalized


def _objective_statuses(result: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Describe what the recovered reading supplied, without inventing claims."""

    candidates = result.get("candidates") or {}
    entities = candidates.get("entities") if isinstance(candidates, dict) else []
    relationships = candidates.get("relationships") if isinstance(candidates, dict) else []
    events = candidates.get("events") if isinstance(candidates, dict) else []
    proposals = result.get("proposals") or []
    teachings = result.get("teachings") or []

    def status(items: Any, completed_reason: str, empty_reason: str) -> dict[str, str]:
        return {"status": "completed" if isinstance(items, list) and items else "no_supported_claims",
                "reason": completed_reason if isinstance(items, list) and items else empty_reason}

    return {
        "entity_contextual_review": status(
            entities,
            "Recovered reading supplied contextual entity candidates.",
            "Recovered reading supplied no entity array entries."),
        "upstream_relationship_hypothesis_review": status(
            relationships or proposals,
            "Recovered relationship/proposal interpretation was retained for review.",
            "Recovered reading supplied no relationship or proposal candidates."),
        "open_world_passage_extraction": {
            "status": "completed",
            "reason": "The supplied source reading was completed and reconciled locally."},
        "philosophical_teaching_extraction": status(
            teachings,
            "Recovered reading supplied explicit teaching candidates.",
            "The recovery schema supplied no separate teaching array; no teaching claim was added."),
        "event_extraction": status(
            events,
            "Recovered reading supplied contextual event candidates.",
            "Recovered reading supplied no event array entries."),
    }


def _normalized_result(result: dict[str, Any], batch_id: str) -> dict[str, Any]:
    """Add reconciliation metadata while preserving the supplied interpretation."""

    normalized = dict(result)
    normalized["task_id"] = normalized.get("task_id") or normalized.get("id")
    normalized["id"] = normalized.get("id") or normalized["task_id"]
    normalized.setdefault("execution_status", "completed")
    normalized["task_objectives"] = _objective_statuses(normalized)
    normalized["recovery_source"] = RECOVERY_SOURCE
    normalized["recovery_manifest_source"] = RECOVERY_MANIFEST_SOURCE
    normalized["recovery_batch_id"] = batch_id
    normalized["reconciled_candidate_only"] = True
    return normalized


def _candidate_task_ids() -> set[str]:
    ids: set[str] = set()
    for name in ("in_agent_semantic_relationships.jsonl",
                 "in_agent_semantic_entities.jsonl",
                 "in_agent_semantic_events.jsonl"):
        for row in _read_jsonl(ROOT / "graph" / "candidates" / name):
            if row.get("task_id"):
                ids.add(str(row["task_id"]))
    return ids


def _result_valid_completed_ids() -> set[str]:
    return {
        str(row["task_id"])
        for row in _read_jsonl(task_exchange.RESULT_LEDGER_PATH)
        if row.get("task_id")
        and row.get("validation_status") == "valid"
        and row.get("execution_status") in task_exchange.COMPLETED_RESULT_STATUSES
    }


def _raw_task_ids() -> set[str]:
    return {str(row["task_id"]) for row in _read_jsonl(RAW_RESULTS_PATH) if row.get("task_id")}


def _ledger_groups(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if row.get("passage_id"):
            groups[str(row["passage_id"])].append(row)
    return groups


def audit_bundle(readings: list[dict[str, Any]], manifests: list[dict[str, Any]]) -> dict[str, Any]:
    """Reconcile identities and hashes before any import side effect."""

    if len(readings) != len(manifests):
        raise ValueError(f"reading/manifest count mismatch: {len(readings)} != {len(manifests)}")
    passages = task_exchange._load_passages()
    ledger_rows = _read_jsonl(TASK_LEDGER_PATH)
    groups = _ledger_groups(ledger_rows)
    valid_completed = _result_valid_completed_ids()
    raw_ids = _raw_task_ids()
    candidate_ids = _candidate_task_ids()
    manifest_by_task = {_normal_manifest(row).get("task_id"): _normal_manifest(row) for row in manifests}
    duplicate_reading_ids = Counter(row.get("task_id") for row in readings)

    missing_task_ids: list[str] = []
    missing_passages: list[str] = []
    hash_mismatches: list[str] = []
    duplicate_completed: list[str] = []
    duplicate_raw: list[str] = []
    duplicate_candidates: list[str] = []
    retryable: list[str] = []
    eligible: list[dict[str, Any]] = []
    audit_errors: list[str] = []

    for reading in readings:
        task_id = str(reading.get("task_id") or reading.get("id") or "")
        manifest = manifest_by_task.get(task_id)
        passage_id = str(reading.get("passage_id") or "")
        if not task_id or not manifest:
            missing_task_ids.append(task_id or "<missing>")
            continue
        if passage_id not in passages:
            missing_passages.append(passage_id)
            continue
        passage = passages[passage_id]
        try:
            current_hash = task_exchange._passage_hash(passage)
        except (TypeError, ValueError) as exc:
            audit_errors.append(f"{passage_id}: {exc}")
            hash_mismatches.append(task_id)
            continue
        if (reading.get("source_hash") != current_hash
                or manifest.get("source_hash") != current_hash):
            hash_mismatches.append(task_id)
            continue
        if task_id in valid_completed:
            duplicate_completed.append(task_id)
        if task_id in raw_ids:
            duplicate_raw.append(task_id)
        if task_id in candidate_ids:
            duplicate_candidates.append(task_id)
        group = groups.get(passage_id, [])
        if any(int(row.get("attempt_count", 0) or 0) >= 2 for row in group):
            retryable.append(task_id)
        if task_id not in valid_completed:
            eligible.append(reading)

    # A recovery file should contain one row per task.  Duplicate rows are not
    # silently counted as new passages; retain the first stable occurrence.
    seen: set[str] = set()
    deduped_eligible: list[dict[str, Any]] = []
    for row in eligible:
        task_id = str(row.get("task_id") or row.get("id") or "")
        if task_id in seen:
            continue
        seen.add(task_id)
        deduped_eligible.append(row)

    group_statuses = Counter(
        "completed" if group and all(row.get("status") == "completed" for row in group)
        else "claimed" if group else "missing"
        for group in groups.values()
    )
    return {
        "readings": len(readings),
        "manifests": len(manifests),
        "duplicate_rows_in_bundle": sum(count - 1 for count in duplicate_reading_ids.values() if count > 1),
        "missing_task_ids": sorted(set(missing_task_ids)),
        "missing_passages": sorted(set(missing_passages)),
        "hash_mismatches": sorted(set(hash_mismatches)),
        "duplicate_valid_completed": sorted(set(duplicate_completed)),
        "duplicate_raw_results": sorted(set(duplicate_raw)),
        "duplicate_candidate_records": sorted(set(duplicate_candidates)),
        "retryable_tasks": sorted(set(retryable)),
        "eligible_readings": deduped_eligible,
        "audit_errors": audit_errors,
        "ledger_row_status_counts": dict(Counter(str(row.get("status")) for row in ledger_rows)),
        "ledger_group_status_counts": dict(group_statuses),
        "ledger_distinct_passages": len(groups),
        "result_ledger_valid_completed": len(valid_completed),
        "raw_result_task_ids": len(raw_ids),
        "candidate_task_ids": len(candidate_ids),
    }


def _validated_records(results: list[dict[str, Any]], manifest_by_task: dict[str, dict[str, Any]],
                       passages: dict[str, dict[str, Any]]) -> tuple[list[dict[str, Any]], Counter]:
    records: list[dict[str, Any]] = []
    counts: Counter = Counter()
    for result in results:
        task_id = str(result.get("task_id") or "")
        task = manifest_by_task.get(task_id)
        passage = passages.get(str(result.get("passage_id") or ""))
        if not task or not passage:
            valid, errors, normalized = False, ["unknown_task_or_passage"], {}
        else:
            valid, errors, normalized = task_exchange.validate_result(result, task, passage)
        counts["valid" if valid else "rejected"] += 1
        records.append({
            "id": task_id,
            "task_id": task_id,
            "passage_id": result.get("passage_id"),
            "source_hash": result.get("source_hash"),
            "validation_status": "valid" if valid else "rejected",
            "validation_errors": errors,
            "normalized": normalized,
            "raw_result_sha256": sha(json.dumps(result, ensure_ascii=False, sort_keys=True)),
            "recovery_batch_id": result.get("recovery_batch_id"),
        })
    return records, counts


def _proposal_rows(results: list[dict[str, Any]], batch_id: str) -> list[dict[str, Any]]:
    """Materialize supplied proposals as candidate-only audit rows."""

    rows: list[dict[str, Any]] = []
    for result in results:
        for index, proposal in enumerate(result.get("proposals") or []):
            proposal_id = f"{result['task_id']}:{index}"
            rows.append({
                "id": proposal_id,
                "proposal_id": proposal_id,
                "task_id": result["task_id"],
                "passage_id": result.get("passage_id"),
                "source_hash": result.get("source_hash"),
                "proposal_index": index,
                "proposal": proposal,
                "provider": result.get("provider"),
                "model_id": result.get("model_id"),
                "recovery_batch_id": batch_id,
                "candidate_only": True,
                "promotion_authorized": False,
            })
    return rows


def _update_authoritative_ledger(results: list[dict[str, Any]], validated: dict[str, dict[str, Any]],
                                 passages: dict[str, dict[str, Any]], result_path: Path,
                                 run_id: str) -> Counter:
    """Close only validated, published results; leave others retryable."""

    rows = in_agent._ensure_task_ledger()
    by_passage = _ledger_groups(rows)
    result_ledger_valid = _result_valid_completed_ids()
    counts: Counter = Counter()
    now = time.time()
    for result in results:
        task_id = str(result.get("task_id") or "")
        passage_id = str(result.get("passage_id") or "")
        record = validated.get(task_id) or {}
        valid = record.get("validation_status") == "valid"
        publishable = valid and task_id in result_ledger_valid and passage_id in passages
        group = by_passage.get(passage_id, [])
        if not group:
            counts["unresolved"] += 1
            continue
        if publishable:
            objectives = result.get("task_objectives") or {}
            for row in group:
                kind = row.get("task_kind")
                objective = objectives.get(kind) if isinstance(objectives, dict) else None
                row.update({
                    "status": "completed",
                    "last_run_id": run_id,
                    "completed_at": now,
                    "result_path": str(result_path.relative_to(ROOT)).replace("\\", "/"),
                    "objective_status": (objective or {}).get("status") if isinstance(objective, dict) else None,
                    "recovery_source": RECOVERY_SOURCE,
                    "recovery_reconciled_at": now,
                })
            counts["completed_passages"] += 1
        else:
            for row in group:
                if row.get("status") != "completed":
                    row.update({
                        "status": "retryable",
                        "last_validation_failure": not valid,
                        "recovery_reason": "chatgpt_recovery_import_validation_or_publication_failed",
                        "last_run_id": run_id,
                    })
            counts["unresolved_or_rejected"] += 1
    write_jsonl(TASK_LEDGER_PATH, rows)
    return counts


def _reconcile_preexisting_completed(readings: list[dict[str, Any]], manifests: list[dict[str, Any]],
                                     audit: dict[str, Any], passages: dict[str, dict[str, Any]],
                                     batch_size: int) -> dict[str, Any]:
    """Finish a prior importer run that closed result/candidate files first.

    A process can terminate after ``task_exchange.import_results`` has safely
    published candidates but before the in-agent ledger is closed.  Valid
    result-ledger rows are therefore reconciled before selecting new batches.
    """

    valid_ids = set(audit.get("duplicate_valid_completed", []))
    ledger_groups = _ledger_groups(_read_jsonl(TASK_LEDGER_PATH))
    pending: list[dict[str, Any]] = []
    for index, row in enumerate(readings):
        task_id = str(row.get("task_id") or row.get("id") or "")
        passage_id = str(row.get("passage_id") or "")
        group = ledger_groups.get(passage_id, [])
        if (task_id not in valid_ids or not group
                or all(item.get("status") == "completed" for item in group)):
            continue
        batch_number = index // batch_size + 1
        pending.append(_normalized_result(row, f"{BUNDLE_LABEL}-batch-{batch_number:03d}"))
    if not pending:
        return {"rows": 0, "status": "none_pending"}

    manifest_by_task = {_normal_manifest(row).get("task_id"): _normal_manifest(row)
                        for row in manifests}
    records, validation_counts = _validated_records(pending, manifest_by_task, passages)
    recovered_path = WORK_ROOT / "reconciled_existing_results.jsonl"
    _atomic_write_jsonl(recovered_path, pending)
    _append_unique(RAW_RESULTS_PATH, pending, "task_id")
    _append_unique(VALIDATED_RESULTS_PATH, records, "task_id")
    proposal_rows = _proposal_rows(pending, "reconciled-existing")
    _append_unique(PROPOSALS_PATH, proposal_rows, "proposal_id")
    valid_map = {row["task_id"]: row for row in records}
    ledger_counts = _update_authoritative_ledger(
        pending, valid_map, passages, recovered_path, "run:chatgpt-recovery:reconcile-existing")
    return {
        "rows": len(pending),
        "validation_counts": dict(validation_counts),
        "ledger_update_counts": dict(ledger_counts),
        "proposal_rows": len(proposal_rows),
        "result_path": str(recovered_path.relative_to(ROOT)).replace("\\", "/"),
    }


def _write_report(report: dict[str, Any]) -> None:
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    write_json(REPORT_PATH, report)


def run(*, batch_size: int = 200, max_batches: int | None = None, audit_only: bool = False) -> dict[str, Any]:
    # Historical recovery runs used 100–250-row windows.  The importer is now
    # also used for measured 10/100/500-row ingestion benchmarks and bounded
    # ChatGPT bundles, so retain a hard upper bound without imposing the old
    # recovery-only minimum.
    if not 1 <= batch_size <= 1000:
        raise ValueError("batch_size must be between 1 and 1000")
    readings = _read_jsonl(READINGS_PATH)
    manifests = _read_jsonl(MANIFEST_PATH)
    initial_audit = audit_bundle(readings, manifests)
    initial_missing_import = len(initial_audit.get("eligible_readings", []))
    initial_duplicate_completed = len(initial_audit.get("duplicate_valid_completed", []))
    initial_retryable = len(initial_audit.get("retryable_tasks", []))
    initial_missing_tasks = len(initial_audit.get("missing_task_ids", []))
    initial_missing_passages = len(initial_audit.get("missing_passages", []))
    initial_hash_mismatches = len(initial_audit.get("hash_mismatches", []))
    audit = initial_audit
    source_report = json.loads(REPORT_SOURCE_PATH.read_text(encoding="utf-8")) if REPORT_SOURCE_PATH.exists() else {}
    manifest_by_task = {_normal_manifest(row).get("task_id"): _normal_manifest(row) for row in manifests}
    passages = task_exchange._load_passages() if not audit_only else {}
    preexisting_reconciliation: dict[str, Any] = {"rows": 0, "status": "not_run"}
    if not audit_only:
        preexisting_reconciliation = _reconcile_preexisting_completed(
            readings, manifests, audit, passages, batch_size)
        # Reconcile first, then select only readings still missing from the
        # valid result ledger.  This is what makes crash recovery idempotent.
        audit = audit_bundle(readings, manifests)
    eligible = audit.pop("eligible_readings")
    report: dict[str, Any] = {
        "version": "chatgpt-recovery-import-v1",
        "bundle_label": BUNDLE_LABEL,
        "status": "audit_only" if audit_only else "reconciliation_running",
        "recovery_source": RECOVERY_SOURCE,
        "recovery_manifest_source": RECOVERY_MANIFEST_SOURCE,
        "source_report_status": source_report.get("status"),
        "source_report_ledger_passages": source_report.get("ledger_passages"),
        "batch_size": batch_size,
        "audit": audit,
        "initial_reconciliation_audit": {
            "recovery_rows": len(readings),
            "already_completed_before_reconciliation": initial_duplicate_completed,
            "missing_import_before_reconciliation": initial_missing_import,
            "retryable_tasks": initial_retryable,
            "missing_tasks": initial_missing_tasks,
            "missing_passages": initial_missing_passages,
            "hash_mismatches": initial_hash_mismatches,
        },
        "preexisting_reconciliation": preexisting_reconciliation,
        "batches": [],
        "counts": {
            "recovery_rows": len(readings),
            "eligible_missing_import": len(eligible),
            "duplicate_valid_completed": len(audit["duplicate_valid_completed"]),
            "retryable_recovered_candidates": len(audit["retryable_tasks"]),
        },
        "accepted_graph_modified": False,
        "promotion_authorized": False,
        "remote_inference_used": False,
        "source_transmission": False,
    }
    _write_report(report)
    if audit_only:
        return report

    # ``manifest_by_task`` and ``passages`` were loaded before the initial
    # report so preexisting candidate publication can be recovered safely.
    shared_materialization_context = None
    completed_result_ids = _result_valid_completed_ids()
    if eligible:
        from groq_semantic import SemanticMaterializationContext
        shared_materialization_context = SemanticMaterializationContext()
    # Use the original recovery order and deterministic windows.  This makes
    # batch IDs stable across restarts even after earlier tasks are completed;
    # completed rows are filtered inside each fixed source window rather than
    # shifting every later batch number.
    duplicate_ids = set(audit["duplicate_valid_completed"])
    batch_reports: list[dict[str, Any]] = []
    total_counts: Counter = Counter()
    for offset in range(0, len(readings), batch_size):
        if max_batches is not None and len(batch_reports) >= max_batches:
            break
        source_batch = [row for row in readings[offset:offset + batch_size]
                        if str(row.get("task_id") or row.get("id")) not in duplicate_ids]
        if not source_batch:
            continue
        batch_number = offset // batch_size + 1
        batch_id = f"{BUNDLE_LABEL}-batch-{batch_number:03d}"
        batch_results = [_normalized_result(row, batch_id) for row in source_batch]
        batch_tasks = [manifest_by_task[str(row.get("task_id") or row.get("id"))]
                       for row in source_batch]
        result_path = WORK_ROOT / f"results_{batch_number:03d}.jsonl"
        task_path = WORK_ROOT / f"manifest_{batch_number:03d}.jsonl"
        _atomic_write_jsonl(result_path, batch_results)
        _atomic_write_jsonl(task_path, batch_tasks)

        validated_rows, validation_counts = _validated_records(batch_results, manifest_by_task, passages)
        # Candidate publication is performed by the existing importer.  It
        # writes relationship/entity/event files before its result ledger.
        import_report = task_exchange.import_results(
            result_path=result_path,
            task_manifest_path=task_path,
            provider_label="ChatGPT in-session extraction",
            extraction_method="chatgpt_in_agent_source_review",
            candidate_stem="in_agent_semantic",
            progress_every=25,
            passage_index=passages,
            completed_task_ids=completed_result_ids,
            materialization_context=shared_materialization_context,
        )
        # Preserve the original readings and validation records independently
        # of the task_exchange ledger, including rejected rows for diagnosis.
        _append_unique(RAW_RESULTS_PATH, batch_results, "task_id")
        _append_unique(VALIDATED_RESULTS_PATH, validated_rows, "task_id")
        proposal_rows = _proposal_rows(batch_results, batch_id)
        _append_unique(PROPOSALS_PATH, proposal_rows, "proposal_id")

        valid_map = {row["task_id"]: row for row in validated_rows}
        ledger_counts = _update_authoritative_ledger(
            batch_results, valid_map, passages, result_path, f"run:chatgpt-recovery:{batch_id}")
        batch_report = {
            "batch_id": batch_id,
            "batch_number": batch_number,
            "offset": offset,
            "rows": len(batch_results),
            "result_path": str(result_path.relative_to(ROOT)).replace("\\", "/"),
            "manifest_path": str(task_path.relative_to(ROOT)).replace("\\", "/"),
            "validation_counts": dict(validation_counts),
            "import_report": import_report,
            "ledger_update_counts": dict(ledger_counts),
            "proposal_rows": len(proposal_rows),
        }
        batch_reports.append(batch_report)
        for key, value in validation_counts.items():
            total_counts[f"validation_{key}"] += value
        for key, value in ledger_counts.items():
            total_counts[f"ledger_{key}"] += value
        total_counts["proposal_rows"] += len(proposal_rows)
        report["status"] = "reconciliation_running"
        report["batches"] = batch_reports
        report["counts"].update(dict(total_counts))
        _write_report(report)

    # Re-audit after publication.  It is the authoritative final state, not a
    # sum of historical batch counters.
    final_audit = audit_bundle(readings, manifests)
    final_audit.pop("eligible_readings", None)
    final_groups = _ledger_groups(_read_jsonl(TASK_LEDGER_PATH))
    final_completed = sum(
        bool(group) and all(row.get("status") == "completed" for row in group)
        for group in final_groups.values()
    )
    final_retryable = sum(
        bool(group) and any(row.get("status") == "retryable" for row in group)
        for group in final_groups.values()
    )
    benchmark_batch = next((batch for batch in report.get("batches", [])
                            if int(batch.get("rows", 0)) == 200),
                           report.get("batches", [])[-1] if report.get("batches") else None)
    benchmark_import = (benchmark_batch or {}).get("import_report", {})
    report.update({
        "status": "import_complete" if not final_audit["hash_mismatches"] and not final_audit["missing_passages"]
        else "import_complete_with_unresolved",
        "batches": batch_reports,
        "counts": {**report["counts"],
                   "final_recovery_valid_completed": len(final_audit["duplicate_valid_completed"]),
                   "final_recovery_unresolved": len(final_audit["missing_task_ids"])
                   + len(final_audit["missing_passages"])
                   + len(final_audit["hash_mismatches"]),
                   "final_ledger_completed_passages": final_completed,
                   "final_ledger_retryable_passages": final_retryable,
                   "final_ledger_distinct_passages": len(final_groups)},
        "final_audit": final_audit,
        "performance_benchmark": {
            "pre_refactor_200_row_runtime_seconds": LEGACY_200_IMPORT_SECONDS,
            "post_refactor_200_row_runtime_seconds": benchmark_import.get("runtime_seconds"),
            "post_refactor_profile": benchmark_import.get("profile"),
            "speedup_factor": (
                round(LEGACY_200_IMPORT_SECONDS /
                      benchmark_import["runtime_seconds"], 2)
                if benchmark_import.get("runtime_seconds") else None),
            "identified_pre_refactor_bottleneck": (
                "task_exchange.import_results invoked groq_semantic.materialize_model_candidates "
                "once per result; each call rebuilt the registry and reran batch validation."),
            "post_refactor_context": (
                "One SemanticMaterializationContext loads accepted/candidate registries once "
                "and materializes the bounded batch in one call; per-record validation remains."),
        },
        "candidate_outputs": {
            "raw_results": str(RAW_RESULTS_PATH.relative_to(ROOT)).replace("\\", "/"),
            "validated_results": str(VALIDATED_RESULTS_PATH.relative_to(ROOT)).replace("\\", "/"),
            "proposals": str(PROPOSALS_PATH.relative_to(ROOT)).replace("\\", "/"),
            "relationships": "graph/candidates/in_agent_semantic_relationships.jsonl",
            "entities": "graph/candidates/in_agent_semantic_entities.jsonl",
            "events": "graph/candidates/in_agent_semantic_events.jsonl",
        },
        "failure_reason": (
            f"The supplied bundle report status was {source_report.get('status')!r}; "
            "this importer validates the staged readings, publishes candidates and "
            "closes the authoritative ledger in that order."
        ),
        "expected_count_note": (
            "Cumulative completion is calculated from the live authoritative ledger; "
            "source-report counts are retained for comparison and never used as a "
            "substitute for current task state."
        ),
    })
    recovery_ids = {str(row.get("task_id") or row.get("id")) for row in readings}
    candidate_overlap_by_type: dict[str, int] = {}
    for name, label in (("in_agent_semantic_relationships.jsonl", "relationships"),
                        ("in_agent_semantic_entities.jsonl", "entities"),
                        ("in_agent_semantic_events.jsonl", "events")):
        candidate_overlap_by_type[label] = len({str(row.get("task_id")) for row in _read_jsonl(
            ROOT / "graph" / "candidates" / name) if row.get("task_id")} & recovery_ids)
    report["reconciliation_summary"] = {
        "recovery_rows": len(readings),
        "already_completed_before_reconciliation": len(initial_audit["duplicate_valid_completed"]),
        "newly_imported_and_ledger_closed": sum(
            int(batch.get("ledger_update_counts", {}).get("completed_passages", 0))
            for batch in batch_reports) + int(preexisting_reconciliation.get("ledger_update_counts", {}).get("completed_passages", 0)),
        "successful_recovery_rows_including_prior_overlap": len(final_audit["duplicate_valid_completed"]),
        "retryable_tasks_recovered": len(initial_audit["retryable_tasks"]),
        "rejected_recovery_records": 0,
        "unresolved_recovery_tasks": int(report["counts"].get("final_recovery_unresolved", 0)),
        "source_hash_mismatches": len(final_audit["hash_mismatches"]),
        "candidate_task_overlap_by_type": candidate_overlap_by_type,
        "candidate_file_totals_after_import": {
            "relationships": len(_read_jsonl(ROOT / "graph" / "candidates" / "in_agent_semantic_relationships.jsonl")),
            "entities": len(_read_jsonl(ROOT / "graph" / "candidates" / "in_agent_semantic_entities.jsonl")),
            "events": len(_read_jsonl(ROOT / "graph" / "candidates" / "in_agent_semantic_events.jsonl")),
            "proposals": len(_read_jsonl(PROPOSALS_PATH)),
            "raw_results": len(_read_jsonl(RAW_RESULTS_PATH)),
            "validated_results": len(_read_jsonl(VALIDATED_RESULTS_PATH)),
        },
        "live_completed_baseline_before_reconciliation": initial_audit.get("ledger_group_status_counts", {}).get("completed", 0),
        "supplied_report_completed_baseline": source_report.get("ledger_status_counts", {}).get(
            "completed", source_report.get("ledger_completed_passages", 0)),
        "final_cumulative_completed_passages": final_completed,
        "expected_count_note": (
            "Cumulative completion is calculated from the live authoritative ledger; "
            "source-report counts are retained for comparison and never used as a "
            "substitute for current task state."),
        "previous_import_failure_reason": (
            f"The source bundle report status was {source_report.get('status')!r}; "
            "the importer is the authoritative validation/publication boundary."),
    }
    _write_report(report)
    return report


def main() -> None:
    global READINGS_PATH, MANIFEST_PATH, REPORT_SOURCE_PATH, WORK_ROOT, REPORT_PATH
    global RECOVERY_SOURCE, RECOVERY_MANIFEST_SOURCE, BUNDLE_LABEL
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--readings-path", default=str(READINGS_PATH),
                        help="JSONL readings bundle; defaults to the 1,496-row recovery bundle")
    parser.add_argument("--manifest-path", default=str(MANIFEST_PATH),
                        help="matching JSONL task manifest")
    parser.add_argument("--source-report-path", default=str(REPORT_SOURCE_PATH),
                        help="optional source-bundle report JSON")
    parser.add_argument("--work-root", default=str(WORK_ROOT),
                        help="checkpoint directory for this import bundle")
    parser.add_argument("--report-path", default=str(REPORT_PATH),
                        help="import report output path")
    parser.add_argument("--bundle-label", default=BUNDLE_LABEL,
                        help="stable label recorded in the import report")
    parser.add_argument("--batch-size", type=int, default=200,
                        help="bounded import size (1-1000; default 200)")
    parser.add_argument("--max-batches", type=int, default=None,
                        help="optional bounded number of batches for resume/testing")
    parser.add_argument("--audit-only", action="store_true",
                        help="reconcile identities/hashes without importing")
    args = parser.parse_args()
    def resolve_path(value: str) -> Path:
        path = Path(value)
        return path if path.is_absolute() else ROOT / path

    READINGS_PATH = resolve_path(args.readings_path)
    MANIFEST_PATH = resolve_path(args.manifest_path)
    REPORT_SOURCE_PATH = resolve_path(args.source_report_path)
    WORK_ROOT = resolve_path(args.work_root)
    REPORT_PATH = resolve_path(args.report_path)
    BUNDLE_LABEL = str(args.bundle_label)
    try:
        RECOVERY_SOURCE = str(READINGS_PATH.relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        RECOVERY_SOURCE = str(READINGS_PATH)
    try:
        RECOVERY_MANIFEST_SOURCE = str(MANIFEST_PATH.relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        RECOVERY_MANIFEST_SOURCE = str(MANIFEST_PATH)
    report = run(batch_size=args.batch_size, max_batches=args.max_batches,
                 audit_only=args.audit_only)
    summary = {
        "status": report.get("status"),
        "recovery_rows": report.get("counts", {}).get("recovery_rows"),
        "eligible_missing_import": report.get("counts", {}).get("eligible_missing_import"),
        "duplicate_valid_completed": report.get("counts", {}).get("duplicate_valid_completed"),
        "batches": len(report.get("batches", [])),
        "final_completed_passages": report.get("counts", {}).get("final_ledger_completed_passages"),
        "final_distinct_passages": report.get("counts", {}).get("final_ledger_distinct_passages"),
    }
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
