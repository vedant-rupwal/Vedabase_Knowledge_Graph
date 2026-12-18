"""Audit the repository against the authoritative project goals.

The audit is deliberately evidence-based: it compares the current corpus,
published graph, inventory, validation reports, semantic evaluation and
reproducibility artifacts.  It never treats a progress note as proof of a
completed gate and never mutates graph data.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
GOALS_PATH = ROOT.parent / "goals.md"
DEFAULT_OUTPUT = ROOT / "reports" / "goals_compliance_audit.json"


def _read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return default


def _count_jsonl(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(1 for line in path.open(encoding="utf-8-sig") if line.strip())


def _sha256(path: Path) -> str | None:
    if not path.exists():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _gate(gate_id: str, requirement: str, status: str, evidence: Any,
          next_action: str | None = None) -> dict[str, Any]:
    row = {"id": gate_id, "requirement": requirement, "status": status,
           "evidence": evidence}
    if next_action:
        row["next_action"] = next_action
    return row


def audit(output_path: Path = DEFAULT_OUTPUT) -> dict[str, Any]:
    inventory = _read_json(ROOT / "inventory.json", {}) or {}
    corpus_checkpoint = _read_json(ROOT / "corpus" / "checkpoint.json", {}) or {}
    queue = _read_json(ROOT / "discovery_queue.json", {}) or {}
    graph_manifest = _read_json(ROOT / "graph" / "manifest.json", {}) or {}
    validation = _read_json(ROOT / "reports" / "graph_validation.json", {}) or {}
    coverage = _read_json(ROOT / "reports" / "coverage.json", {}) or {}
    evaluation = _read_json(ROOT / "reports" / "semantic_evaluation.json", {}) or {}
    clean_compare = _read_json(ROOT / "reports" / "graph_clean_compare.json", {}) or {}
    graph_snapshot = _read_json(ROOT / "reports" / "current_semantic_snapshot.json", {}) or {}
    export_manifest = _read_json(ROOT / "reports" / "graph_export_manifest.json", {}) or {}
    accepted_path = ROOT / "graph" / "assertions.jsonl"
    corpus_path = ROOT / "corpus" / "passages.jsonl"
    goals_text = GOALS_PATH.read_text(encoding="utf-8-sig") if GOALS_PATH.exists() else ""
    works = inventory.get("works") or []
    statuses = Counter(str(row.get("status")) for row in works)
    corpus_count = _count_jsonl(corpus_path)
    graph_passages = int(validation.get("passages_checked") or
                         graph_snapshot.get("canonical_source", {}).get("passages") or 0)
    corpus_hash = _sha256(corpus_path)
    graph_corpus_hash = str(validation.get("corpus_sha256") or
                            graph_snapshot.get("canonical_source", {}).get("source_corpus_sha256") or "")
    source_hash_match = bool(corpus_hash and corpus_hash == graph_corpus_hash)
    checkpoint_count_match = int(corpus_checkpoint.get("passage_count") or 0) == corpus_count
    canonical_snapshot_valid = (corpus_count > 0 and source_hash_match and
                                graph_passages == corpus_count and checkpoint_count_match and
                                str(validation.get("status") or "").startswith("passed") and
                                int((corpus_checkpoint.get("queue_stats") or {}).get("failed", 0) or 0) == 0)
    required_dirs = ["corpus", "graph", "registry", "reports", "tests"]
    conceptual_dirs = ["config", "ontology", "schemas", "pipeline", "docs"]
    gates = [
        _gate("phase0_repository_audit", "Actionable architecture and implementation tracker grounded in repository",
              "complete" if (ROOT / "IMPLEMENTATION_TRACKER.md").exists() and (ROOT / "README.md").exists()
              else "incomplete", {"tracker": (ROOT / "IMPLEMENTATION_TRACKER.md").exists(),
                                   "readme": (ROOT / "README.md").exists()}),
        _gate("inventory_catalog", "Reconciled complete authorized book inventory with explicit statuses",
              "incomplete" if not works or statuses.get("pending", 0) else "partial",
              {"works": len(works), "status_counts": dict(statuses),
               "navigation_pages": coverage.get("navigation_pages_discovered"),
               "works_fully_processed": coverage.get("works_fully_processed"),
               "chroma_missing_inventory_slugs": coverage.get("chroma_missing_inventory_slugs", [])},
              "Close the resumable source queue and mark each work outcome explicitly."),
        _gate("canonical_corpus", "Canonical passages preserve stable IDs, hashes, hierarchy and source metadata",
              "complete" if canonical_snapshot_valid else ("partial" if corpus_count else "incomplete"),
              {"passage_count": corpus_count, "checkpoint": corpus_checkpoint,
               "graph_snapshot_passage_count": graph_passages,
               "graph_source_hash_matches_current_corpus": source_hash_match,
               "checkpoint_passage_count_matches": checkpoint_count_match,
               "graph_validation_status": validation.get("status"),
               "queue_failed_pages": (corpus_checkpoint.get("queue_stats") or {}).get("failed", 0)},
              "Recompile after acquisition reaches a stable checkpoint and report malformed/missing records."),
        _gate("graph_hard_validation", "All accepted assertions pass schema, reference and evidence integrity gates",
              "complete" if validation.get("status", "").startswith("passed") and
              int(validation.get("failure_count", 1)) == 0 else "incomplete",
              {"validation_status": validation.get("status"),
               "assertions_checked": validation.get("assertions_checked"),
               "failure_count": validation.get("failure_count"),
               "invalid_assertions": validation.get("invalid_assertions")}),
        _gate("candidate_review_boundary", "Accepted, candidate and review artifacts remain separable",
              "complete" if (ROOT / "graph" / "candidates").exists() and
              (ROOT / "graph" / "review").exists() else "incomplete",
              {"candidate_dir": (ROOT / "graph" / "candidates").exists(),
               "review_dir": (ROOT / "graph" / "review").exists(),
               "candidate_assertions": graph_manifest.get("candidate_assertion_count"),
               "accepted_assertions": graph_manifest.get("assertion_count")}),
        _gate("semantic_evaluation", "Reviewed development/held-out semantic quality metrics exist",
              "incomplete" if not evaluation or not evaluation.get("passage_evaluation_independent")
              or not evaluation.get("human_reviewed") else "complete",
              {"status": evaluation.get("status"),
               "passage_evaluation_independent": evaluation.get("passage_evaluation_independent"),
               "human_reviewed": evaluation.get("human_reviewed"),
               "metrics": evaluation.get("metrics")},
              "Create independently annotated development and held-out sets and measure entity/link/relation/evidence metrics."),
        _gate("incremental_reproducibility", "Fixed-input incremental and clean builds are equivalent",
              "complete" if clean_compare.get("equivalent") is True else "incomplete",
              {"status": clean_compare.get("status"), "equivalent": clean_compare.get("equivalent"),
               "runtime_seconds": clean_compare.get("runtime_seconds")}),
        _gate("local_traversal", "Local tools expose evidence-backed traversal and evidence lookup",
              "complete" if all((ROOT / name).exists() for name in ("pipeline.py", "graph_outcomes.py"))
              else "incomplete", {"pipeline": (ROOT / "pipeline.py").exists(),
                                   "graph_outcomes": (ROOT / "graph_outcomes.py").exists()}),
        _gate("portable_export", "Portable versioned graph/export artifacts preserve provenance",
              "complete" if export_manifest.get("status") == "complete" and
              (ROOT / "docs" / "graph-export.md").exists() else
              ("partial" if (ROOT / "graph" / "manifest.json").exists() else "incomplete"),
              {"graph_manifest": (ROOT / "graph" / "manifest.json").exists(),
               "export_manifest": export_manifest.get("status"),
               "artifact_count": len(export_manifest.get("artifacts") or []),
               "manifest_version": graph_manifest.get("version"),
               "rights_policy": graph_manifest.get("rights_policy")}),
    ]
    gates.append(_gate(
        "goal_definition_of_done",
        "Standalone graph meets catalog, semantic review, quality and reproducibility gates",
        "incomplete" if any(g["status"] != "complete" for g in gates) else "complete",
        {"unmet_gate_ids": [g["id"] for g in gates if g["status"] != "complete"]},
        "Do not declare completion while source coverage and mandatory semantic review remain incomplete.",
    ))
    status_counts = Counter(g["status"] for g in gates)
    report = {
        "version": "goals-compliance-audit-v1",
        "status": "incomplete" if status_counts.get("incomplete") or status_counts.get("partial") else "complete",
        "goals_path": str(GOALS_PATH),
        "goals_sha256": _sha256(GOALS_PATH),
        "goals_bytes": len(goals_text.encode("utf-8")),
        "required_directories": {name: (ROOT / name).exists() for name in required_dirs},
        "conceptual_directories": {name: (ROOT / name).exists() for name in conceptual_dirs},
        "current_state": {
            "inventory_works": len(works),
            "inventory_status_counts": dict(statuses),
            "corpus_passages": corpus_count,
            "graph_passages_checked": graph_passages,
            "corpus_graph_hash_match": source_hash_match,
            "queue_stats": queue.get("stats", {}),
            "accepted_assertions": graph_manifest.get("assertion_count"),
            "candidate_assertions": graph_manifest.get("candidate_assertion_count"),
            "validation_failures": validation.get("failure_count"),
            "semantic_evaluation_status": evaluation.get("status"),
        },
        "gates": gates,
        "summary": {"gate_counts": dict(status_counts),
                    "complete_gate_count": status_counts.get("complete", 0),
                    "unmet_gate_count": sum(status_counts.get(k, 0) for k in ("incomplete", "partial"))},
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                           encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    args = parser.parse_args()
    path = Path(args.output)
    if not path.is_absolute():
        path = ROOT / path
    report = audit(path)
    print(json.dumps({"status": report["status"], "summary": report["summary"],
                      "output": str(path)}, ensure_ascii=True, sort_keys=True))


if __name__ == "__main__":
    main()
