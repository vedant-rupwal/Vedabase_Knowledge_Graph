"""Profile local ingestion of existing ChatGPT readings without extraction.

This benchmark deliberately performs no authoritative writes, graph compile,
remote inference or semantic re-reading.  It reuses the production validator,
bulk materializer and candidate persistence code against temporary files so
the 10/100/500-row timings are comparable and recoverable artifacts remain
untouched.
"""
from __future__ import annotations

import json
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

import chatgpt_recovery_import as recovery
import task_exchange
from groq_semantic import SemanticMaterializationContext
from pipeline import write_json


ROOT = Path(__file__).resolve().parent
DEFAULT_READINGS = ROOT / "data" / "ChatGPT" / "chatgpt_next_500_recovered_source_readings.jsonl"
DEFAULT_MANIFEST = ROOT / "data" / "ChatGPT" / "chatgpt_next_500_reconstructed_manifest.jsonl"
REPORT_PATH = ROOT / "reports" / "chatgpt_ingestion_benchmark.json"


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines()
            if line.strip()]


def _profile_batch(rows: list[dict[str, Any]], manifest_by_task: dict[str, dict[str, Any]],
                  passages: dict[str, dict[str, Any]], existing_triplets: set[tuple[str, str, str]],
                  source_batch_label: str) -> dict[str, Any]:
    timings: dict[str, float] = {}
    started = time.perf_counter()

    t = time.perf_counter()
    selected = list(rows)
    timings["task_selection"] = time.perf_counter() - t

    t = time.perf_counter()
    serialized = json.dumps({"readings": selected,
                             "manifest": [manifest_by_task.get(str(row.get("task_id") or row.get("id")), {})
                                          for row in selected]}, ensure_ascii=False, sort_keys=True)
    timings["result_serialization"] = time.perf_counter() - t

    t = time.perf_counter()
    normalized_inputs: list[dict[str, Any]] = []
    validation_errors: list[dict[str, Any]] = []
    for row in selected:
        task_id = str(row.get("task_id") or row.get("id"))
        task = manifest_by_task[task_id]
        passage = passages[row["passage_id"]]
        valid, errors, normalized = task_exchange.validate_result(row, task, passage)
        if valid:
            normalized_inputs.append({"passage_id": passage["id"], "model_result": normalized})
        else:
            validation_errors.append({"task_id": task_id, "errors": errors})
    timings["evidence_validation"] = time.perf_counter() - t

    t = time.perf_counter()
    context = SemanticMaterializationContext()
    relation_rows, entity_rows, event_rows = context.materialize(
        normalized_inputs,
        {item["passage_id"]: passages[item["passage_id"]] for item in normalized_inputs},
    )
    timings["entity_resolution_and_materialization"] = time.perf_counter() - t

    t = time.perf_counter()
    new_triplets = set()
    for row in relation_rows:
        key = (str(row.get("subject")), str(row.get("predicate")), str(row.get("object")))
        new_triplets.add(key)
    novel_triplets = new_triplets - existing_triplets
    timings["novelty_comparison"] = time.perf_counter() - t

    with tempfile.TemporaryDirectory(prefix="kg-ingestion-benchmark-") as temp_dir:
        temp_root = Path(temp_dir)
        persistence_started = time.perf_counter()
        candidate_outputs: dict[str, int] = {}
        for name, values in (
            ("relationships", relation_rows), ("entities", entity_rows), ("events", event_rows)):
            source = ROOT / "graph" / "candidates" / f"in_agent_semantic_{name}.jsonl"
            target = temp_root / source.name
            if source.exists():
                shutil.copyfile(source, target)
            candidate_outputs[name] = task_exchange._append_unique(target, values, key="id")
        timings["candidate_persistence"] = time.perf_counter() - persistence_started

        checkpoint_started = time.perf_counter()
        write_json(temp_root / f"checkpoint_{source_batch_label}.json", {
            "batch": source_batch_label,
            "passages": [row.get("passage_id") for row in selected],
            "source_hashes": {row.get("passage_id"): row.get("source_hash") for row in selected},
            "candidate_only": True,
        })
        timings["checkpoint_update"] = time.perf_counter() - checkpoint_started

    timings["retry_overhead"] = 0.0
    timings["ai_interpretation"] = 0.0
    timings["graph_compilation"] = None
    timings["regression_testing"] = None
    elapsed = time.perf_counter() - started
    return {
        "batch_size": len(selected),
        "records_seen": len(selected),
        "records_validated": len(normalized_inputs),
        "validation_rejected": len(validation_errors),
        "candidate_rows": {
            "relationships": len(relation_rows), "entities": len(entity_rows), "events": len(event_rows)},
        "candidate_rows_added_in_temp": candidate_outputs,
        "new_triplets": len(new_triplets),
        "novel_triplets_against_existing": len(novel_triplets),
        "materializer_initializations": context.materializer_initialization_count,
        "materializer_calls": context.materializer_call_count,
        "registry_loads": context.registry_load_count,
        "timings_seconds": {key: None if value is None else round(value, 6)
                            for key, value in timings.items()},
        "elapsed_seconds_excluding_source_load": round(elapsed, 6),
        "passages_per_minute_excluding_source_load": round(len(selected) / max(elapsed, 1e-9) * 60, 2),
    }


def run(readings_path: Path = DEFAULT_READINGS, manifest_path: Path = DEFAULT_MANIFEST) -> dict[str, Any]:
    overall_started = time.perf_counter()
    readings = _read_jsonl(readings_path)
    manifests = _read_jsonl(manifest_path)
    manifest_by_task = {str(row.get("task_id") or row.get("id")): row for row in manifests}

    source_started = time.perf_counter()
    passages = task_exchange._load_passages()
    source_load_seconds = time.perf_counter() - source_started
    existing_triplets: set[tuple[str, str, str]] = set()
    for path in (
        ROOT / "graph" / "candidates" / "in_agent_semantic_relationships.jsonl",
        ROOT / "graph" / "candidates" / "semantic_relationships.jsonl",
    ):
        if not path.exists():
            continue
        for row in _read_jsonl(path):
            if row.get("subject") and row.get("predicate") and row.get("object"):
                existing_triplets.add((str(row["subject"]), str(row["predicate"]), str(row["object"])))

    batches = {}
    for size in (10, 100, 500):
        batches[str(size)] = _profile_batch(
            readings[:size], manifest_by_task, passages, existing_triplets, f"{size}")
    benchmark_500_operations = {
        "source_loading": source_load_seconds,
        **{key: value for key, value in batches["500"]["timings_seconds"].items()
           if value is not None},
    }
    top_three = sorted(benchmark_500_operations.items(), key=lambda item: item[1], reverse=True)[:3]
    actual_import = {}
    actual_import_report = ROOT / "reports" / "chatgpt_next500_import.json"
    if actual_import_report.exists():
        try:
            actual = json.loads(actual_import_report.read_text(encoding="utf-8"))
            actual_batch = (actual.get("batches") or [{}])[0]
            actual_import = {
                "runtime_seconds": actual_batch.get("import_report", {}).get("runtime_seconds"),
                "records_validated": actual_batch.get("import_report", {}).get("profile", {}).get("records_validated"),
                "profile": actual_batch.get("import_report", {}).get("profile"),
            }
        except (OSError, json.JSONDecodeError, IndexError, TypeError):
            actual_import = {}
    report = {
        "version": "chatgpt-ingestion-benchmark-v1",
        "status": "complete",
        "source_readings": str(readings_path.relative_to(ROOT)).replace("\\", "/"),
        "source_manifest": str(manifest_path.relative_to(ROOT)).replace("\\", "/"),
        "source_loading": {
            "passage_count": len(passages),
            "seconds": round(source_load_seconds, 6),
            "loaded_once_for_all_batch_sizes": True,
        },
        "batches": batches,
        "top_three_expensive_operations_for_500": [
            {"operation": name, "seconds": round(seconds, 6)}
            for name, seconds in top_three
        ],
        "actual_500_row_import": actual_import,
        "not_run_by_design": {
            "ai_interpretation": "0 seconds; existing ChatGPT readings only",
            "graph_compilation": "not run; accepted graph and full compiler untouched",
            "regression_testing": "not run in benchmark; targeted tests are separate",
            "remote_inference": "not used",
        },
        "authority": {
            "writes_to_authoritative_graph": False,
            "writes_to_task_ledger": False,
            "temporary_candidate_persistence_only": True,
            "automatic_promotion": False,
        },
        "overall_runtime_seconds": round(time.perf_counter() - overall_started, 6),
    }
    write_json(REPORT_PATH, report)
    return report


if __name__ == "__main__":
    report = run()
    print(json.dumps({
        "status": report["status"],
        "source_loading_seconds": report["source_loading"]["seconds"],
        "batches": {key: value["elapsed_seconds_excluding_source_load"]
                    for key, value in report["batches"].items()},
    }, sort_keys=True))
