"""Bounded, independently reviewed contextual-vs-deterministic evaluation.

This module creates a small source-linked comparison set from completed Phase 6
readings.  It never promotes candidates or edits the graph.  Reviewers label the
actual contextual and deterministic claims against the exact frozen passage;
unlabeled or ambiguous claims are retained explicitly rather than treated as
errors.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

from phase5_semantic_engine import DB_PATH, Phase5SemanticEngine
from phase5b_visvarupa import PHASE6_CONTEXT_CONFIG, PHASE6_MANIFEST_ROOT, ROOT, VisvarupaSQLiteAdapter, _now, _tokens


EVALUATION_ROOT = ROOT / "cache" / "semantic_phase5" / "phase6_evaluation"
EVALUATION_PACKAGE = EVALUATION_ROOT / "phase6_contextual_vs_deterministic.jsonl"
EVALUATION_PACKAGE_REPORT = ROOT / "reports" / "phase6_evaluation_package.json"
EVALUATION_REPORT = ROOT / "reports" / "phase6_semantic_comparison.json"


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            value = json.loads(line)
            if isinstance(value, dict):
                rows.append(value)
    return rows


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def _write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    tmp.replace(path)


def _load_completed_contextual(prefix: str) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    manifests: dict[str, dict[str, Any]] = {}
    for path in sorted(PHASE6_MANIFEST_ROOT.glob(f"{prefix}_*.json")):
        try:
            package = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for item in package.get("passages", []) if isinstance(package, dict) else []:
            if isinstance(item, dict) and item.get("task_id"):
                manifests[str(item["task_id"])] = item
    results: dict[str, dict[str, Any]] = {}
    result_root = ROOT / "cache" / "semantic_phase5" / "phase6_agent_results"
    for path in sorted(result_root.glob(f"{prefix}_*.jsonl")):
        for row in _read_jsonl(path):
            task_id = str(row.get("task_id") or "")
            if task_id and task_id in manifests and task_id not in results:
                results[task_id] = row
    return manifests, results


def prepare(*, sample_size: int = 20, batch_prefix: str = "phase6_batch_500") -> dict[str, Any]:
    """Create a stratified comparison package from already completed readings."""
    manifests, results = _load_completed_contextual(batch_prefix)
    grouped: dict[str, list[tuple[str, dict[str, Any], dict[str, Any]]]] = defaultdict(list)
    for task_id, row in results.items():
        manifest = manifests.get(task_id)
        if not manifest:
            continue
        extraction = row.get("extraction") if isinstance(row.get("extraction"), dict) else row
        score = (5 * len(extraction.get("relationships") or []) + 4 * len(extraction.get("events") or [])
                 + 3 * len(extraction.get("teachings") or []) + len(extraction.get("entities") or []))
        grouped[str(manifest.get("work_id") or "unknown")].append((task_id, manifest, row | {"_score": score}))
    works = sorted(grouped)
    if not works:
        raise RuntimeError("no_completed_contextual_results_for_evaluation")
    per_work = max(1, int(sample_size) // len(works))
    selected: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
    for work in works:
        values = sorted(grouped[work], key=lambda value: (-int(value[2].get("_score", 0)), value[0]))
        selected.extend(values[:per_work])
    if len(selected) < sample_size:
        remaining = [value for work in works for value in sorted(grouped[work], key=lambda value: value[0]) if value not in selected]
        selected.extend(remaining[:max(0, sample_size - len(selected))])
    selected = selected[:sample_size]

    adapter = VisvarupaSQLiteAdapter()
    deterministic = Phase5SemanticEngine(DB_PATH)
    deterministic._session_context()
    passages = adapter.get_passages([manifest["passage_id"] for _, manifest, _ in selected])
    rows: list[dict[str, Any]] = []
    for index, (task_id, manifest, contextual_row) in enumerate(selected):
        passage_id = str(manifest["passage_id"])
        passage = passages[passage_id]
        det = deterministic.extract_one(passage)
        target = manifest.get("target") if isinstance(manifest.get("target"), dict) else {}
        text = str(target.get("text") or passage.get("content") or "")
        source_hash = str(manifest.get("source_hash") or passage.get("text_sha256") or "")
        evaluation_id = "phase6-eval:" + hashlib.sha256(f"{batch_prefix}:{task_id}".encode()).hexdigest()[:24]
        rows.append({
            "evaluation_id": evaluation_id,
            "task_id": task_id,
            "passage_id": passage_id,
            "source_hash": source_hash,
            "work_id": manifest.get("work_id"),
            "reference": manifest.get("reference"),
            "section_type": manifest.get("section_type"),
            "target_text": text,
            "context_token_count": manifest.get("context_token_count"),
            "window_token_count": manifest.get("window_token_count"),
            "contextual_extraction": contextual_row.get("extraction") if isinstance(contextual_row.get("extraction"), dict) else contextual_row,
            "deterministic_extraction": det.get("extraction", {}),
            "reviewer_id": f"phase6-independent-reviewer-{index % 3 + 1}",
            "review_status": "awaiting_independent_adjudication",
            "candidate_only": True,
        })
    _write_jsonl(EVALUATION_PACKAGE, rows)
    review_packages: dict[str, str] = {}
    for reviewer_id in sorted({str(row["reviewer_id"]) for row in rows}):
        reviewer_rows = [row for row in rows if row["reviewer_id"] == reviewer_id]
        reviewer_path = EVALUATION_ROOT / (re.sub(r"[^A-Za-z0-9_.-]+", "_", reviewer_id) + "_package.jsonl")
        _write_jsonl(reviewer_path, reviewer_rows)
        review_packages[reviewer_id] = str(reviewer_path.relative_to(ROOT)).replace("\\", "/")
    report = {
        "schema_version": "phase6-evaluation-package-v1",
        "status": "ready_for_independent_adjudication",
        "source_batch_prefix": batch_prefix,
        "sample_size": len(rows),
        "work_distribution": dict(Counter(row.get("work_id") for row in rows)),
        "reviewer_assignments": dict(Counter(row["reviewer_id"] for row in rows)),
        "review_packages": review_packages,
        "candidate_only": True,
        "deterministic_provider": "deterministic_contextual_provider_v1",
        "contextual_provider": PHASE6_CONTEXT_CONFIG.provider_id,
        "package": str(EVALUATION_PACKAGE.relative_to(ROOT)).replace("\\", "/"),
        "instructions": "Review only the assigned rows. Verify each claim against target_text and exact evidence spans. Label candidate items as supported, not_supported or ambiguous; list missed source-supported claims when known. Do not promote or edit graph files.",
        "generated_at": _now(),
    }
    _write_json(EVALUATION_PACKAGE_REPORT, report)
    return report


def _candidate_labels(row: dict[str, Any], key: str) -> list[dict[str, Any]]:
    value = row.get(key)
    return value if isinstance(value, list) else []


def reconcile(*, review_paths: Iterable[Path | str] | None = None) -> dict[str, Any]:
    """Validate independent reviewer rows and compute transparent comparisons."""
    package_rows = {row["evaluation_id"]: row for row in _read_jsonl(EVALUATION_PACKAGE)}
    if review_paths is None:
        review_paths = sorted(EVALUATION_ROOT.glob("review_*.jsonl"))
    reviews: list[dict[str, Any]] = []
    malformed = 0
    invalid_labels = 0
    duplicate_ids: list[str] = []
    seen: set[str] = set()
    for path_value in review_paths:
        path = Path(path_value)
        if not path.is_absolute():
            path = ROOT / path
        for row in _read_jsonl(path):
            evaluation_id = str(row.get("evaluation_id") or "")
            if evaluation_id not in package_rows or evaluation_id in seen:
                malformed += 1
                if evaluation_id in seen:
                    duplicate_ids.append(evaluation_id)
                continue
            source_hash = str(row.get("source_hash") or "")
            if source_hash != str(package_rows[evaluation_id].get("source_hash") or ""):
                malformed += 1
                continue
            valid_review = True
            package_row = package_rows[evaluation_id]
            for label_key, extraction_key, field in (
                ("contextual_entity_labels", "contextual_extraction", "entities"),
                ("deterministic_entity_labels", "deterministic_extraction", "entities"),
                ("contextual_relationship_labels", "contextual_extraction", "relationships"),
                ("deterministic_relationship_labels", "deterministic_extraction", "relationships"),
                ("contextual_event_labels", "contextual_extraction", "events"),
                ("deterministic_event_labels", "deterministic_extraction", "events"),
            ):
                extraction = package_row.get(extraction_key) if isinstance(package_row.get(extraction_key), dict) else {}
                candidates = extraction.get(field) if isinstance(extraction.get(field), list) else []
                for label in row.get(label_key) or []:
                    index = label.get("candidate_index") if isinstance(label, dict) else None
                    status = label.get("status") if isinstance(label, dict) else None
                    if not isinstance(index, int) or not 0 <= index < len(candidates) or status not in {"supported", "entailed", "not_supported", "ambiguous"}:
                        valid_review = False
                        invalid_labels += 1
            if not valid_review:
                malformed += 1
                continue
            seen.add(evaluation_id)
            reviews.append(row)

    metrics: dict[str, dict[str, int | float | None]] = {}
    for label_key, label_name in (("contextual_relationship_labels", "contextual_relationships"),
                                  ("deterministic_relationship_labels", "deterministic_relationships"),
                                  ("contextual_entity_labels", "contextual_entities"),
                                  ("deterministic_entity_labels", "deterministic_entities"),
                                  ("contextual_event_labels", "contextual_events"),
                                  ("deterministic_event_labels", "deterministic_events")):
        counts = Counter()
        for review in reviews:
            for item in _candidate_labels(review, label_key):
                status = str(item.get("status") or "ambiguous")
                counts[status] += 1
        labeled = counts["supported"] + counts["entailed"] + counts["not_supported"]
        tp = counts["supported"] + counts["entailed"]
        metrics[label_name] = {
            "supported": tp,
            "not_supported": counts["not_supported"],
            "ambiguous": counts["ambiguous"],
            "labeled": labeled,
            "precision_among_labeled": (tp / labeled) if labeled else None,
            "recall": None,
            "recall_note": "An exhaustive expected-claim universe was not asserted; reviewers' missed_claims remain qualitative unless explicitly enumerated.",
        }
    reviewer_ids = sorted({str(row.get("reviewer_id") or "") for row in reviews if row.get("reviewer_id")})
    if reviews and len(reviews) == len(package_rows):
        adjudication_status = "independent_agent_adjudication_complete"
    elif reviews:
        adjudication_status = "partial_independent_adjudication"
    else:
        adjudication_status = "awaiting_independent_adjudication"
    report = {
        "schema_version": "phase6-semantic-comparison-v1",
        "status": adjudication_status,
        "package_rows": len(package_rows),
        "review_rows": len(reviews),
        "unreviewed_rows": len(set(package_rows) - seen),
        "malformed_or_mismatched_rows": malformed,
        "invalid_candidate_labels": invalid_labels,
        "duplicate_evaluation_ids": sorted(set(duplicate_ids)),
        "independent_reviewer_ids": reviewer_ids,
        "qualified_reviewed": False,
        "candidate_only": True,
        "metrics": metrics,
        "comparison_basis": "actual contextual and deterministic candidate arrays paired to the same frozen source passage; labels are independent agent adjudications, not qualified theological review",
        "limitations": [
            "Recall remains null without an exhaustive, independently established expected-claim universe.",
            "Agent adjudication is a development signal and does not authorize graph promotion.",
            "Exact evidence validity is separately enforced by the Phase 6 importer; semantic entailment still requires qualified review.",
        ],
        "generated_at": _now(),
    }
    _write_json(EVALUATION_REPORT, report)
    return report


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("prepare", "reconcile"))
    parser.add_argument("--sample-size", type=int, default=20)
    parser.add_argument("--batch-prefix", default="phase6_batch_500")
    args = parser.parse_args()
    result = prepare(sample_size=args.sample_size, batch_prefix=args.batch_prefix) if args.command == "prepare" else reconcile()
    print(json.dumps(result, ensure_ascii=False, indent=2))
