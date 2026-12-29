"""Bounded, resumable task exchange for portable semantic extraction workers.

The local repository remains authoritative.  Exported tasks carry hashes and
the exact extraction versions needed to reject stale or mismatched results.
Returned candidates are validated against the local canonical passage before
they are written to the candidate graph; no result is promoted automatically.
"""
from __future__ import annotations

import argparse
import json
import os
import time
from collections import Counter
from pathlib import Path
from typing import Any

from pipeline import read_jsonl, sha, write_json, write_jsonl
from registry_expansion import _file_fingerprint, _iter_jsonl


ROOT = Path(__file__).resolve().parent
TASK_ROOT = ROOT / "cache" / "task_exchange"
TASK_MANIFEST_PATH = TASK_ROOT / "tasks.jsonl"
TASK_INDEX_PATH = TASK_ROOT / "tasks_manifest.json"
RESULT_LEDGER_PATH = TASK_ROOT / "results.jsonl"
IMPORT_REPORT_PATH = ROOT / "reports" / "task_exchange_import.json"
EXPORT_REPORT_PATH = ROOT / "reports" / "task_exchange_export.json"
COMPILER_INTEGRATION_REPORT_PATH = ROOT / "reports" / "portable_worker_compiler_integration.json"
EXTRACTION_SCHEMA_VERSION = "portable-semantic-extraction-v1"
RESULT_SCHEMA_VERSION = "portable-semantic-result-v1"
UPSTREAM_HINT_VERSION = "visvarupa-hints-v1"
ALLOWED_RESULT_STATUSES = {"completed", "completed_empty", "failed", "incomplete", "blocked_quota", "blocked"}
COMPLETED_RESULT_STATUSES = {"completed", "completed_empty"}


def _versions() -> dict[str, Any]:
    """Read the active provider schema/prompt without duplicating definitions."""

    from groq_semantic import PROMPT_VERSION, _ontology_fingerprint, _schema_fingerprint

    return {
        "schema_version": EXTRACTION_SCHEMA_VERSION,
        "provider_schema_version": "groq-schema:" + str(_schema_fingerprint()),
        "prompt_version": PROMPT_VERSION,
        "ontology_sha256": _ontology_fingerprint(),
    }


def _passage_hash(passage: dict[str, Any]) -> str:
    content = str(passage.get("content", ""))
    expected = passage.get("text_sha256")
    actual = sha(content)
    if expected and expected != actual:
        raise ValueError(f"passage {passage.get('id')} has a source hash mismatch")
    return expected or actual


def _load_passages() -> dict[str, dict[str, Any]]:
    return {row.get("id"): row for row in _iter_jsonl(ROOT / "corpus" / "passages.jsonl") if row.get("id")}


def _completed_source_keys() -> set[tuple[str, str, str, str]]:
    """Return completed passage/version keys from every local worker ledger."""

    versions = _versions()
    keys: set[tuple[str, str, str, str]] = set()
    groq_ledger = ROOT / "cache" / "groq" / "task_ledger.jsonl"
    for row in _iter_jsonl(groq_ledger):
        if row.get("status") not in {"completed_nonempty", "completed_empty"}:
            continue
        keys.add((str(row.get("passage_id")), str(row.get("source_text_sha256")),
                  str(row.get("schema_version") or versions["provider_schema_version"]),
                  str(row.get("prompt_version") or versions["prompt_version"])))
    # Historical Groq v1 runs predate the task ledger.  Treat their completed
    # structured rows as processed by source hash so a notebook worker cannot
    # silently duplicate the same passage.
    for row in _iter_jsonl(ROOT / "graph" / "candidates" / "groq_semantic_extractions.jsonl"):
        if row.get("status") != "request_complete" or row.get("parse_status") not in {"structured_json", "valid_empty"}:
            continue
        keys.add((str(row.get("passage_id")), str(row.get("source_text_sha256")),
                  str(row.get("schema_version") or versions["provider_schema_version"]),
                  str(row.get("prompt_version") or versions["prompt_version"])))
    for row in _iter_jsonl(RESULT_LEDGER_PATH):
        if row.get("execution_status") not in COMPLETED_RESULT_STATUSES:
            continue
        keys.add((str(row.get("passage_id")), str(row.get("source_hash")),
                  str(row.get("schema_version")), str(row.get("prompt_version"))))
    return keys


def _historical_completed_sources() -> set[tuple[str, str]]:
    """Return source identities completed by the pre-ledger Groq pilot.

    The owner-authorized v1 pilot predates the portable task ledger and its
    prompt/schema identifiers intentionally differ from the current v2
    implementation.  Those rows are nevertheless completed work for the same
    source text.  Keep them out of a normal export so a worker cannot silently
    duplicate the pilot; callers can opt into reprocessing with ``force``.
    """

    completed: set[tuple[str, str]] = set()
    for row in _iter_jsonl(ROOT / "graph" / "candidates" / "groq_semantic_extractions.jsonl"):
        if row.get("status") != "request_complete":
            continue
        if row.get("parse_status") not in {"structured_json", "valid_empty"}:
            continue
        passage_id = str(row.get("passage_id") or "")
        source_hash = str(row.get("source_text_sha256") or "")
        if passage_id and source_hash:
            completed.add((passage_id, source_hash))
    return completed


def _priority_items(limit: int) -> list[dict[str, Any]]:
    """Reuse the existing bounded priority order, then fill from corpus order."""

    from groq_semantic import _priority_items as groq_priority_items

    passages = _load_passages()
    items = groq_priority_items(limit)
    seen = {str((item.get("passage") or {}).get("id")) for item in items}
    if len(items) < limit:
        for passage in passages.values():
            if passage.get("id") in seen:
                continue
            items.append({"passage": passage, "candidate": None, "priority": 9})
            seen.add(passage.get("id"))
            if len(items) >= limit:
                break
    return items[:limit]


def _upstream_hint_index() -> dict[str, list[dict[str, Any]]]:
    """Index corroborated Viśvarūpa candidates by local evidence passage.

    Hints are deliberately narrow: only upstream-provenanced candidate rows
    with persisted local source mentions are exposed, and only as review
    context.  No upstream relationship, class assertion or source text is
    copied into a task.
    """
    index: dict[str, list[dict[str, Any]]] = {}
    for row in _iter_jsonl(ROOT / "registry" / "candidates.jsonl"):
        if not row.get("upstream_provenance"):
            continue
        candidate_id = row.get("id")
        if not candidate_id:
            continue
        accepted_ids = sorted(set(row.get("matched_accepted_ids", [])))
        upstream_ids = sorted(set(row.get("upstream_entity_ids", [])))
        upstream_packs = sorted({str(item.get("pack")) for item in row.get("upstream_provenance", [])
                                 if isinstance(item, dict) and item.get("pack")})
        hint = {
            "candidate_id": candidate_id,
            "canonical_name": row.get("canonical_name") or row.get("label"),
            "entity_type": row.get("entity_type") or row.get("type"),
            "aliases": sorted(set(row.get("aliases", [])))[:12],
            "upstream_entity_ids": upstream_ids,
            "upstream_packs": upstream_packs,
            "matched_accepted_ids": accepted_ids,
            "identity_status": row.get("ambiguity_status"),
            "evidence_count": row.get("evidence_count", 0),
            "candidate_only": True,
        }
        for evidence in row.get("supporting_source_mentions", []):
            passage_id = evidence.get("passage_id") if isinstance(evidence, dict) else None
            if not passage_id:
                continue
            index.setdefault(str(passage_id), []).append(hint)
    for passage_id, hints in index.items():
        deduped = {hint["candidate_id"]: hint for hint in hints}
        index[passage_id] = sorted(deduped.values(), key=lambda item: (
            bool(item.get("matched_accepted_ids")), -int(item.get("evidence_count", 0)), item["candidate_id"]))[:24]
    return index


def _task_id(passage: dict[str, Any], candidate: dict[str, Any] | None, versions: dict[str, Any]) -> str:
    payload = {
        "passage_id": passage.get("id"),
        "source_hash": _passage_hash(passage),
        "candidate_id": (candidate or {}).get("id"),
        "schema_version": versions["schema_version"],
        "provider_schema_version": versions["provider_schema_version"],
        "prompt_version": versions["prompt_version"],
        "ontology_sha256": versions["ontology_sha256"],
    }
    return "task:portable:" + sha(json.dumps(payload, ensure_ascii=False, sort_keys=True))[:32]


def export_tasks(*, limit: int = 10, output_path: str | Path | None = None,
                 include_source_text: bool = False,
                 allow_remote_corpus: bool = False,
                 include_processed: bool = False) -> dict[str, Any]:
    """Export a bounded manifest; source text requires an explicit permission gate."""

    if limit <= 0:
        raise ValueError("limit must be positive")
    if include_source_text and not allow_remote_corpus:
        raise PermissionError("include_source_text requires allow_remote_corpus=True")
    versions = _versions()
    output = Path(output_path) if output_path else TASK_MANIFEST_PATH
    output = output if output.is_absolute() else ROOT / output
    processed = _completed_source_keys()
    historical_completed = _historical_completed_sources()
    upstream_hints = _upstream_hint_index()
    tasks: list[dict[str, Any]] = []
    skipped_processed = 0
    hinted_tasks = 0
    hinted_candidates = 0
    for item in _priority_items(limit):
        passage = item.get("passage") or {}
        if not passage.get("id"):
            continue
        source_hash = _passage_hash(passage)
        source_identity = (str(passage.get("id")), source_hash)
        if not include_processed and source_identity in historical_completed:
            skipped_processed += 1
            continue
        key = (str(passage.get("id")), source_hash,
               str(versions["provider_schema_version"]), str(versions["prompt_version"]))
        # Groq's ledger uses its own schema version; a matching prompt/source
        # is still treated as processed when a completed row exists.
        if not include_processed and any(existing[0] == key[0] and existing[1] == key[1]
                                         and existing[3] == key[3] for existing in processed):
            skipped_processed += 1
            continue
        candidate = item.get("candidate")
        passage_hints = upstream_hints.get(str(passage.get("id")), [])
        if passage_hints:
            hinted_tasks += 1
            hinted_candidates += len(passage_hints)
        known_handles = sorted({accepted_id for hint in passage_hints
                                for accepted_id in hint.get("matched_accepted_ids", [])})
        unknown_hints = [hint for hint in passage_hints if not hint.get("matched_accepted_ids")]
        task = {
            "id": _task_id(passage, candidate, versions),
            "task_id": _task_id(passage, candidate, versions),
            "passage_id": passage.get("id"),
            "source_hash": source_hash,
            "section_type": passage.get("section_type"),
            "reference": passage.get("reference"),
            "source_url": passage.get("url"),
            "candidate": candidate,
            "priority": item.get("priority"),
            "schema_version": versions["schema_version"],
            "provider_schema_version": versions["provider_schema_version"],
            "prompt_version": versions["prompt_version"],
            "ontology_sha256": versions["ontology_sha256"],
            "source_text_included": bool(include_source_text),
            "remote_processing_authorized": bool(include_source_text and allow_remote_corpus),
            "workflow_spec": "visvarupa/workqueue/EXTRACTION_SPEC.md",
            "upstream_hint_version": UPSTREAM_HINT_VERSION,
            "upstream_hints": passage_hints,
            "known_handles": known_handles,
            "unknown_entity_hints": unknown_hints,
            "speaker_context": {
                "speaker": passage.get("speaker"),
                "speaker_surface": passage.get("speaker_surface"),
                "addressee": passage.get("addressee"),
                "section_type": passage.get("section_type"),
                "reference": passage.get("reference"),
            },
            "predicate_vocabulary": sorted(_ontology_types_and_predicates()[1]),
        }
        if include_source_text:
            task["content"] = passage.get("content", "")
        tasks.append(task)
    write_jsonl(output, tasks)
    manifest = {
        "version": "portable-task-manifest-v1",
        "task_count": len(tasks),
        "source_text_included": bool(include_source_text),
        "remote_processing_authorized": bool(allow_remote_corpus),
        "schema_version": versions["schema_version"],
        "provider_schema_version": versions["provider_schema_version"],
        "prompt_version": versions["prompt_version"],
        "ontology_sha256": versions["ontology_sha256"],
        "task_file": str(output.relative_to(ROOT)) if output.is_relative_to(ROOT) else str(output),
        "task_file_sha256": _file_fingerprint(output),
        "skipped_processed": skipped_processed,
        "upstream_hint_version": UPSTREAM_HINT_VERSION,
        "upstream_hinted_task_count": hinted_tasks,
        "upstream_hint_count": hinted_candidates,
        "created_at": time.time(),
        "local_authority": "local repository remains authoritative; imported results are candidates only",
    }
    index_path = output.with_name(output.stem + "_manifest.json")
    write_json(index_path, manifest)
    write_json(EXPORT_REPORT_PATH, {**manifest, "status": "export_complete"})
    return {**manifest, "status": "export_complete", "output_path": str(output)}


def _evidence_valid(candidate: dict[str, Any], passage: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    # Use the strict v2 validator so empty quotes, zero-length spans and
    # missing source hashes cannot pass the local evidence gate.
    from groq_semantic import _evidence_for_relation_v2

    evidence, valid = _evidence_for_relation_v2(candidate, passage)
    return bool(valid), evidence


def _ontology_types_and_predicates() -> tuple[set[str], set[str]]:
    from groq_semantic import _ontology_node_types, _semantic_predicates

    return _ontology_node_types() | {"Unresolved"}, _semantic_predicates()


def validate_result(result: dict[str, Any], task: dict[str, Any], passage: dict[str, Any]) -> tuple[bool, list[str], dict[str, Any]]:
    """Validate identity, hashes, versions, exact evidence and ontology vocabulary."""

    errors: list[str] = []
    if result.get("task_id") != task.get("task_id"):
        errors.append("task_id_mismatch")
    if result.get("passage_id") != task.get("passage_id"):
        errors.append("passage_id_mismatch")
    if result.get("source_hash") != task.get("source_hash"):
        errors.append("source_hash_mismatch")
    try:
        current_source_hash = _passage_hash(passage)
    except (TypeError, ValueError):
        current_source_hash = None
        errors.append("canonical_passage_hash_invalid")
    if current_source_hash and task.get("source_hash") != current_source_hash:
        errors.append("task_source_hash_stale")
    if current_source_hash and result.get("source_hash") != current_source_hash:
        errors.append("result_source_hash_stale")
    if result.get("schema_version") != task.get("schema_version"):
        errors.append("schema_version_mismatch")
    if result.get("prompt_version") != task.get("prompt_version"):
        errors.append("prompt_version_mismatch")
    if not str(result.get("model_id") or "").strip():
        errors.append("model_id_missing")
    status = result.get("execution_status")
    if status not in ALLOWED_RESULT_STATUSES:
        errors.append("unsupported_execution_status")
    extraction = result.get("candidates") if "candidates" in result else result.get("extraction")
    if not isinstance(extraction, dict):
        errors.append("candidates_not_object")
        extraction = {}
    if status in COMPLETED_RESULT_STATUSES:
        for field in ("entities", "relationships", "events"):
            if field not in extraction:
                errors.append(f"{field}_array_missing")
            elif not isinstance(extraction.get(field), list):
                errors.append(f"{field}_array_not_list")
    node_types, predicates = _ontology_types_and_predicates()
    normalized: dict[str, Any] = {
        "passage_id": passage.get("id"),
        "entities": list(extraction.get("entities") or []),
        "relationships": list(extraction.get("relationships") or []),
        "events": list(extraction.get("events") or []),
    }
    for entity in normalized["entities"]:
        if not isinstance(entity, dict):
            errors.append("entity_not_object")
            continue
        entity_type = entity.get("entity_type") or entity.get("type")
        if entity_type not in node_types:
            errors.append("invalid_entity_type")
        valid, evidence = _evidence_valid(entity, passage)
        if not valid:
            errors.append("entity_evidence_unsupported")
        else:
            entity["evidence_quote"] = evidence.get("quote")
            entity["evidence_span"] = evidence.get("span")
    for relation in normalized["relationships"]:
        if not isinstance(relation, dict):
            errors.append("relationship_not_object")
            continue
        predicate = str(relation.get("predicate") or "").strip().upper().replace("-", "_").replace(" ", "_")
        if predicate not in predicates:
            errors.append("invalid_predicate")
        if not str(relation.get("subject_surface") or "").strip() or not str(relation.get("object_surface") or "").strip():
            errors.append("relationship_endpoint_surface_missing")
        valid, evidence = _evidence_valid(relation, passage)
        if not valid:
            errors.append("relationship_evidence_unsupported")
        else:
            relation["evidence_quote"] = evidence.get("quote")
            relation["evidence_span"] = evidence.get("span")
    for event in normalized["events"]:
        if not isinstance(event, dict) or not str(event.get("event_type") or event.get("type") or "").strip():
            errors.append("event_type_missing")
            continue
        valid, evidence = _evidence_valid(event, passage)
        if not valid:
            errors.append("event_evidence_unsupported")
        else:
            event["evidence_quote"] = evidence.get("quote")
            event["evidence_span"] = evidence.get("span")
    return not errors, sorted(set(errors)), normalized


def _atomic_write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    """Publish a complete JSONL artifact atomically for crash recovery."""

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        write_jsonl(temporary, rows)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _append_unique(path: Path, rows: list[dict[str, Any]], key: str = "id", replace: bool = False) -> int:
    existing = list(_iter_jsonl(path))
    if replace:
        by_key = {row.get(key): row for row in existing if row.get(key)}
        changed = 0
        for row in rows:
            row_key = row.get(key)
            if not row_key:
                continue
            if row_key not in by_key or by_key[row_key] != row:
                changed += 1
            by_key[row_key] = row
        if changed:
            _atomic_write_jsonl(path, list(by_key.values()))
        return changed
    known = {row.get(key) for row in existing if row.get(key)}
    additions = [row for row in rows if row.get(key) not in known]
    if additions:
        _atomic_write_jsonl(path, existing + additions)
    return len(additions)


def import_results(*, result_path: str | Path, task_manifest_path: str | Path | None = None,
                   force: bool = False, provider_label: str = "portable_worker",
                   extraction_method: str = "portable_cloud_model",
                   candidate_stem: str = "portable_cloud",
                   progress_every: int = 0,
                   passage_index: dict[str, dict[str, Any]] | None = None,
                   completed_task_ids: set[str] | None = None,
                   materialization_context: Any | None = None) -> dict[str, Any]:
    """Import and validate worker results without promoting any assertion."""

    from storage_manager import assert_ingestion_allowed
    storage_budget = assert_ingestion_allowed()
    result_file = Path(result_path)
    if not result_file.is_absolute():
        result_file = ROOT / result_file
    task_file = Path(task_manifest_path) if task_manifest_path else TASK_MANIFEST_PATH
    if not task_file.is_absolute():
        task_file = ROOT / task_file
    started = time.perf_counter()
    task_rows = list(_iter_jsonl(task_file))
    tasks = {row.get("task_id"): row for row in task_rows if row.get("task_id")}
    load_started = time.perf_counter()
    passages = passage_index if passage_index is not None else _load_passages()
    corpus_load_seconds = time.perf_counter() - load_started
    # Only a validated, completed result closes a task.  Rejected, failed,
    # incomplete and quota-blocked rows must remain retryable; otherwise a
    # first bad import would permanently suppress the corrected result.
    already = (set(completed_task_ids) if completed_task_ids is not None else {
        row.get("task_id") for row in _iter_jsonl(RESULT_LEDGER_PATH)
        if row.get("task_id") and row.get("validation_status") == "valid"
        and row.get("execution_status") in COMPLETED_RESULT_STATUSES
    })
    relation_rows: list[dict[str, Any]] = []
    entity_rows: list[dict[str, Any]] = []
    event_rows: list[dict[str, Any]] = []
    ledger_rows: list[dict[str, Any]] = []
    materialization_inputs: list[dict[str, Any]] = []
    materialization_metadata: dict[str, dict[str, Any]] = {}
    counts = Counter()
    result_rows = list(_iter_jsonl(result_file))
    try:
        from groq_semantic import ontology_runtime_metrics
        ontology_before = ontology_runtime_metrics()
    except ImportError:
        ontology_runtime_metrics = None
        ontology_before = {}
    validation_started = time.perf_counter()
    for index, result in enumerate(result_rows, 1):
        task_id = result.get("task_id")
        if task_id in already and not force:
            counts["duplicate_skipped"] += 1
            continue
        task = tasks.get(task_id)
        passage = passages.get(result.get("passage_id")) if result.get("passage_id") else None
        if not task or not passage:
            valid, errors, normalized = False, ["unknown_task_or_passage"], {}
        else:
            valid, errors, normalized = validate_result(result, task, passage)
        ledger = {
            "id": "result:" + sha(json.dumps(result, ensure_ascii=False, sort_keys=True))[:32],
            "result_id": "result:" + sha(json.dumps(result, ensure_ascii=False, sort_keys=True))[:32],
            "task_id": task_id,
            "passage_id": result.get("passage_id"),
            "source_hash": result.get("source_hash"),
            "model_id": result.get("model_id"),
            "provider": result.get("provider") or "portable_worker",
            "schema_version": result.get("schema_version"),
            "prompt_version": result.get("prompt_version"),
            "execution_status": result.get("execution_status"),
            "validation_status": "valid" if valid else "rejected",
            "validation_errors": errors,
            "usage": result.get("usage") or {},
            "imported_at": time.time(),
        }
        ledger_rows.append(ledger)
        if not valid:
            counts["rejected"] += 1
            continue
        counts["valid"] += 1
        if result.get("execution_status") not in COMPLETED_RESULT_STATUSES:
            counts["noncompleted"] += 1
            continue
        if result.get("execution_status") == "completed_empty":
            counts["completed_empty"] += 1
            continue
        # Collect validated rows and materialize the whole bounded batch below.
        # The previous implementation called the materializer here, rebuilding
        # the registry once per result.  A batch context preserves every
        # evidence check while making registry initialization session-scoped.
        materialization_inputs.append({"passage_id": passage["id"], "model_result": normalized})
        materialization_metadata[passage["id"]] = {
            "task_id": task_id,
            "provider": result.get("provider") or provider_label,
            "model_id": result.get("model_id"),
        }
        if progress_every and index % progress_every == 0:
            print(json.dumps({"stage": "validation", "processed": index,
                              "validated": counts["valid"], "rejected": counts["rejected"],
                              "duplicates": counts["duplicate_skipped"]}, sort_keys=True), flush=True)
    validation_seconds = time.perf_counter() - validation_started

    materialization_seconds = 0.0
    if materialization_inputs:
        if materialization_context is None:
            from groq_semantic import SemanticMaterializationContext
            materialization_context = SemanticMaterializationContext()
        materialization_started = time.perf_counter()
        materialized, discovered_entities, discovered_events = materialization_context.materialize(
            materialization_inputs,
            {item["passage_id"]: passages[item["passage_id"]] for item in materialization_inputs},
        )
        materialization_seconds = time.perf_counter() - materialization_started

        def _source_passage_id(row: dict[str, Any]) -> str | None:
            if row.get("source_passage_id"):
                return str(row["source_passage_id"])
            evidence = row.get("evidence")
            if isinstance(evidence, dict) and evidence.get("passage_id"):
                return str(evidence["passage_id"])
            mentions = row.get("supporting_source_mentions") or []
            if mentions and isinstance(mentions[0], dict) and mentions[0].get("passage_id"):
                return str(mentions[0]["passage_id"])
            return None

        def _metadata(row: dict[str, Any]) -> dict[str, Any]:
            metadata = materialization_metadata.get(_source_passage_id(row), {})
            return {
                "extraction_method": extraction_method,
                "provider": metadata.get("provider") or provider_label,
                "model_id": metadata.get("model_id"),
                "task_id": metadata.get("task_id"),
                "promotion_authorized": False,
            }

        for row in materialized:
            row.update({**_metadata(row), "review_status": "pending_review"})
        for row in discovered_entities:
            row.update(_metadata(row))
        for row in discovered_events:
            row.update(_metadata(row))
        relation_rows.extend(materialized)
        entity_rows.extend(discovered_entities)
        event_rows.extend(discovered_events)
        counts["relationships"] += len(materialized)
        counts["entities"] += len(discovered_entities)
        counts["events"] += len(discovered_events)
        if progress_every:
            print(json.dumps({"stage": "materialization", "processed": len(materialization_inputs),
                              "relationships": len(materialized), "entities": len(discovered_entities),
                              "events": len(discovered_events)}, sort_keys=True), flush=True)
    relationship_path = ROOT / "graph" / "candidates" / f"{candidate_stem}_relationships.jsonl"
    entity_path = ROOT / "graph" / "candidates" / f"{candidate_stem}_entities.jsonl"
    event_path = ROOT / "graph" / "candidates" / f"{candidate_stem}_events.jsonl"
    # Candidate artifacts are the publication boundary.  Write them before
    # closing result-ledger rows so a crash cannot mark a task complete before
    # its validated knowledge is durable.  Atomic replacement plus idempotent
    # keys makes a retry safe after any interruption.
    publication_started = time.perf_counter()
    relationship_added = _append_unique(relationship_path, relation_rows, replace=force)
    entity_added = _append_unique(entity_path, entity_rows, replace=force)
    event_added = _append_unique(event_path, event_rows, replace=force)
    candidate_publication_seconds = time.perf_counter() - publication_started
    if progress_every:
        print(json.dumps({"stage": "candidate_persistence", "relationships_added": relationship_added,
                          "entities_added": entity_added, "events_added": event_added}, sort_keys=True), flush=True)
    ledger_started = time.perf_counter()
    ledger_added = _append_unique(RESULT_LEDGER_PATH, ledger_rows, key="result_id")
    if completed_task_ids is not None:
        completed_task_ids.update(
            str(row.get("task_id")) for row in ledger_rows
            if row.get("task_id") and row.get("validation_status") == "valid"
            and row.get("execution_status") in COMPLETED_RESULT_STATUSES)
    ledger_publication_seconds = time.perf_counter() - ledger_started
    if progress_every:
        print(json.dumps({"stage": "result_ledger_persistence", "records_added": ledger_added,
                          "candidate_persistence_complete": True}, sort_keys=True), flush=True)
    if ontology_runtime_metrics is not None:
        ontology_after = ontology_runtime_metrics()
    else:
        ontology_after = {}
    runtime_seconds = time.perf_counter() - started
    logical_file_read_breakdown = {
        "task_manifest": 1,
        "result_batch": 1,
        "corpus_passages": 0 if passage_index is not None else 1,
        "result_ledger_duplicate_scan": 0 if completed_task_ids is not None else 1,
        "candidate_relationships": 1,
        "candidate_entities": 1,
        "candidate_events": 1,
        "result_ledger_publication": 1,
    }
    logical_file_write_breakdown = {
        "candidate_relationships": bool(relationship_added),
        "candidate_entities": bool(entity_added),
        "candidate_events": bool(event_added),
        "result_ledger": bool(ledger_added),
        "import_report": True,
    }
    profile = {
        "records_seen": len(result_rows),
        "records_validated": counts["valid"] + counts["rejected"],
        "records_materialized": len(materialization_inputs),
        "corpus_passage_load_count": len(passages),
        "corpus_load_seconds": round(corpus_load_seconds, 3),
        "corpus_load_reused": passage_index is not None,
        "registry_load_count": getattr(materialization_context, "registry_load_count", 0),
        "registry_file_load_count": getattr(materialization_context, "registry_file_count", 0),
        "candidate_materializer_initialization_count": getattr(materialization_context, "materializer_initialization_count", 0),
        "candidate_materializer_call_count": getattr(materialization_context, "materializer_call_count", 0),
        "materializer_context_reused": materialization_context is not None,
        "ontology_metrics_before": ontology_before,
        "ontology_metrics_after": ontology_after,
        "ontology_fingerprint_calculation_count": max(
            0, int(ontology_after.get("ontology_fingerprint_calculations", 0))
            - int(ontology_before.get("ontology_fingerprint_calculations", 0))),
        "stage_seconds": {
            "validation": round(validation_seconds, 3),
            "materialization": round(materialization_seconds, 3),
            "candidate_persistence": round(candidate_publication_seconds, 3),
            "result_ledger_persistence": round(ledger_publication_seconds, 3),
        },
        "candidate_rows_added": {
            "relationships": relationship_added, "entities": entity_added, "events": event_added,
        },
        "logical_file_reads": sum(logical_file_read_breakdown.values()),
        "logical_file_read_breakdown": logical_file_read_breakdown,
        "logical_file_writes": sum(logical_file_write_breakdown.values()),
        "logical_file_write_breakdown": logical_file_write_breakdown,
        "time_per_processed_passage_seconds": round(runtime_seconds / max(1, len(result_rows)), 4),
    }
    report = {
        "version": RESULT_SCHEMA_VERSION,
        "status": "import_complete",
        "result_path": str(result_file),
        "task_manifest_path": str(task_file),
        "counts": dict(counts),
        "runtime_seconds": round(runtime_seconds, 3),
        "profile": profile,
        "storage_budget": storage_budget,
        "promotion_authorized": False,
        "accepted_graph_modified": False,
        "candidate_outputs": {
            "relationships": str(relationship_path.relative_to(ROOT)).replace("\\", "/"),
            "entities": str(entity_path.relative_to(ROOT)).replace("\\", "/"),
            "events": str(event_path.relative_to(ROOT)).replace("\\", "/"),
            "ledger": str(RESULT_LEDGER_PATH.relative_to(ROOT)),
        },
        "limitations": ["Imported model output remains candidate-only and requires the existing review lifecycle."],
    }
    write_json(IMPORT_REPORT_PATH, report)
    return report


def compiler_integration_status() -> dict[str, Any]:
    """Report whether portable candidates are visible to the shared compiler.

    Imported worker rows remain candidate-only.  The compiler consumes these
    three files on its next incremental build and records their counts/hashes
    in ``graph/manifest.json``; this check distinguishes an empty exchange
    queue from a compiled, non-empty queue without fabricating worker output.
    """
    paths = {
        "relationships": ROOT / "graph" / "candidates" / "portable_cloud_relationships.jsonl",
        "entities": ROOT / "graph" / "candidates" / "portable_cloud_entities.jsonl",
        "events": ROOT / "graph" / "candidates" / "portable_cloud_events.jsonl",
    }
    counts = {name: sum(1 for _ in _iter_jsonl(path)) for name, path in paths.items()}
    manifest_path = ROOT / "graph" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    compiled_counts = {
        "relationships": manifest.get("portable_cloud_relationship_candidate_count", 0),
        "entities": manifest.get("portable_cloud_entity_candidate_count", 0),
        "events": manifest.get("portable_cloud_event_candidate_count", 0),
    }
    files_are_bound = all(counts[name] == compiled_counts[name] for name in counts)
    imported_total = sum(counts.values())
    report = {
        "version": "portable-worker-compiler-integration-v1",
        "status": "compiled_candidate_rows_visible" if imported_total and files_are_bound else
                  "ready_no_imported_rows" if not imported_total else "awaiting_incremental_compile",
        "compiler": "pipeline.build / pipeline.build-incremental",
        "candidate_only_boundary": True,
        "accepted_graph_modified": False,
        "candidate_paths": {name: str(path.relative_to(ROOT)) for name, path in paths.items()},
        "imported_candidate_counts": counts,
        "compiled_manifest_counts": compiled_counts,
        "counts_bound_to_manifest": files_are_bound,
        "model_generated_rows_require_review": True,
        "limitations": [
            "No portable worker result rows are present in this local snapshot." if not imported_total else
            "Portable rows remain hypotheses until the existing review lifecycle approves them.",
            "This report does not promote or infer relationships from an empty exchange queue.",
        ],
    }
    write_json(COMPILER_INTEGRATION_REPORT_PATH, report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["export", "import", "compiler-status"])
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--output", default=None)
    parser.add_argument("--input", default=None)
    parser.add_argument("--allow-remote-corpus", action="store_true")
    parser.add_argument("--include-processed", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    if args.command == "export":
        result = export_tasks(limit=args.limit, output_path=args.output,
                              include_source_text=args.allow_remote_corpus,
                              allow_remote_corpus=args.allow_remote_corpus,
                              include_processed=args.include_processed)
    elif args.command == "import":
        if not args.input:
            parser.error("--input is required for import")
        result = import_results(result_path=args.input, task_manifest_path=args.output,
                                force=args.force)
    else:
        result = compiler_integration_status()
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
