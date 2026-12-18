"""Write a compact production checkpoint from authoritative local artifacts."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

import task_exchange
from pipeline import write_json


ROOT = Path(__file__).resolve().parent
DEFAULT_OUTPUT = ROOT / "reports" / "semantic_production_checkpoint.json"


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines()
            if line.strip()]


def checkpoint(output_path: Path = DEFAULT_OUTPUT) -> dict[str, Any]:
    passages = task_exchange._load_passages()
    task_rows = _read_jsonl(ROOT / "cache" / "in_agent_semantic" / "task_ledger.jsonl")
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in task_rows:
        groups.setdefault(str(row.get("passage_id")), []).append(row)
    result_rows = _read_jsonl(task_exchange.RESULT_LEDGER_PATH)
    valid_result_ids = {str(row.get("task_id")) for row in result_rows
                        if row.get("task_id")
                        and row.get("validation_status") == "valid"
                        and row.get("execution_status") in task_exchange.COMPLETED_RESULT_STATUSES}
    assignment_rows = _read_jsonl(ROOT / "data" / "ChatGPT" / "chatgpt_assignment_ledger.jsonl")
    assignment_passages = {str(row.get("passage_id")) for row in assignment_rows
                           if row.get("passage_id")}
    assignment_hash_mismatches = sum(
        1 for row in assignment_rows
        if row.get("passage_id") not in passages
        or row.get("source_hash") != task_exchange._passage_hash(passages[row["passage_id"]])
    )
    queue_path = ROOT / "discovery_queue.json"
    queue = json.loads(queue_path.read_text(encoding="utf-8")) if queue_path.exists() else {}
    crawl_checkpoint_path = ROOT / "corpus" / "checkpoint.json"
    crawl_checkpoint = (json.loads(crawl_checkpoint_path.read_text(encoding="utf-8"))
                        if crawl_checkpoint_path.exists() else {})
    identity_report_path = ROOT / "reports" / "contextual_identity_review_groups.json"
    identity_report = (json.loads(identity_report_path.read_text(encoding="utf-8"))
                       if identity_report_path.exists() else {})
    graph_validation_path = ROOT / "reports" / "graph_validation.json"
    graph_validation = (json.loads(graph_validation_path.read_text(encoding="utf-8"))
                        if graph_validation_path.exists() else {})
    graph_publication = graph_validation.get("publication") or {}
    # Validation has emitted both the legacy single status
    # ``passed_published_snapshot`` and the current two-part status
    # (``status: passed`` plus ``publication.status: published_validated_snapshot``).
    # Treat both forms as authoritative so a fresh validated snapshot is never
    # reported as ``not_available`` merely because the validator version changed.
    validation_passed = (
        graph_validation.get("status") == "passed_published_snapshot"
        or (
            graph_validation.get("status") == "passed"
            and graph_publication.get("status") == "published_validated_snapshot"
        )
    )
    if validation_passed:
        accepted_graph_compilation: dict[str, Any] = {
            "status": graph_validation.get("status"),
            "snapshot_id": graph_publication.get("snapshot_id"),
            "corpus_sha256": graph_validation.get("corpus_sha256"),
            "passages_checked": graph_validation.get("passages_checked", 0),
            "assertions_checked": graph_validation.get("assertions_checked", 0),
            "valid_assertions": graph_validation.get("valid_assertions", 0),
            "invalid_assertions": graph_validation.get("invalid_assertions", 0),
        }
    else:
        accepted_graph_compilation = {
            "status": "not_available",
            "snapshot_id": graph_publication.get("snapshot_id"),
            "corpus_sha256": graph_validation.get("corpus_sha256"),
        }
    target = 5000
    completed_groups = sum(bool(group) and all(row.get("status") == "completed" for row in group)
                           for group in groups.values())
    report = {
        "version": "semantic-production-checkpoint-v1",
        "status": "checkpointed",
        "milestone": {"target_distinct_validated_source_readings": target,
                       "current_completed_passage_groups": completed_groups,
                       "remaining_to_target": max(0, target - completed_groups)},
        "corpus": {"passages_current": len(passages),
                   "crawl_checkpoint": crawl_checkpoint,
                   "queue_stats": queue.get("stats", {})},
        "task_ledger": {"rows": len(task_rows),
                        "distinct_passage_groups": len(groups),
                        "status_counts": dict(Counter(str(row.get("status")) for row in task_rows)),
                        "completed_passage_groups": completed_groups},
        "result_ledger": {"rows": len(result_rows),
                          "valid_completed_unique_tasks": len(valid_result_ids)},
        "chatgpt_assignments": {"ledger_rows": len(assignment_rows),
                                "distinct_passages": len(assignment_passages),
                                "assignment_ids": sorted({str(row.get("assignment_id"))
                                                           for row in assignment_rows
                                                           if row.get("assignment_id")} ),
                                "source_hash_mismatches": assignment_hash_mismatches,
                                "remote_processing_authorized": False},
        "identity_review": identity_report,
        "accepted_graph_compilation": accepted_graph_compilation,
        "promotion_authorized": False,
    }
    write_json(output_path, report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    args = parser.parse_args()
    path = Path(args.output)
    if not path.is_absolute():
        path = ROOT / path
    report = checkpoint(path)
    print(json.dumps({"status": report["status"],
                      "completed_passage_groups": report["milestone"]["current_completed_passage_groups"],
                      "remaining_to_target": report["milestone"]["remaining_to_target"],
                      "corpus_passages": report["corpus"]["passages_current"]}, sort_keys=True))


if __name__ == "__main__":
    main()
