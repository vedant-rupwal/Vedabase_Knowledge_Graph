"""Reconcile historical provisional semantic relationships with current inputs.

This module is deliberately conservative.  It compares a previously published
relationship set with the current deterministic candidate snapshot, evidence,
entity registry and review ledger.  It never imports an upstream assertion and
never promotes a row whose current evidence or ontology checks fail.
"""
from __future__ import annotations

import json
import os
from collections import Counter, defaultdict
from pathlib import Path

from registry_expansion import REGISTRY_FILES, _file_fingerprint, _iter_jsonl, sha, write_json, write_jsonl
from semantic_relationships import (
    APPROVED_RELATIONSHIPS_PATH,
    RELATIONSHIP_DECISIONS_PATH,
    _approved_for_snapshot,
    _candidate_dependency,
    _candidate_snapshot_hash,
    _review_eligibility,
)


ROOT = Path(__file__).resolve().parent
REPORT_PATH = ROOT / "reports" / "historical_relationship_reconciliation.json"
DETAIL_PATH = ROOT / "graph" / "review" / "historical_relationship_reconciliation.jsonl"
SEMANTIC_PREDICATES = {"PARENT_OF", "DEVOTEE_OF", "TEACHER_OF", "DISCIPLE_OF"}
CLASSIFICATIONS = {
    "supported_eligible",
    "evidence_changed",
    "endpoint_changed",
    "ontology_invalid",
    "missing_current_candidate",
    "publication_or_migration_defect",
}


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return list(_iter_jsonl(path))


def _historical_snapshot() -> tuple[Path | None, str]:
    """Find the validated 29-edge snapshot recorded by clean-compare."""
    compare_path = ROOT / "reports" / "graph_clean_compare.json"
    if compare_path.exists():
        try:
            report = json.loads(compare_path.read_text(encoding="utf-8"))
            rollback = ((report.get("clean_result") or {}).get("publication") or {}).get("rollback_path")
            if rollback:
                candidate = Path(str(rollback).replace("\\", os.sep))
                if not candidate.is_absolute():
                    candidate = ROOT / candidate
                accepted = candidate / "review" / "accepted_relationships.jsonl"
                if accepted.exists() and sum(1 for _ in accepted.open(encoding="utf-8")) == 29:
                    return candidate, "graph_clean_compare.rollback_path"
        except (OSError, ValueError, json.JSONDecodeError):
            pass
    candidates: list[Path] = []
    previous = ROOT / "graph" / ".previous"
    if previous.exists():
        for directory in previous.iterdir():
            accepted = directory / "review" / "accepted_relationships.jsonl"
            if accepted.exists():
                try:
                    if sum(1 for _ in accepted.open(encoding="utf-8")) == 29:
                        candidates.append(directory)
                except OSError:
                    continue
    if candidates:
        return max(candidates, key=lambda path: path.stat().st_mtime), "rollback_scan_count_29"
    return None, "not_found"


def _evidence_check(candidate: dict, passage_by_id: dict[str, dict]) -> tuple[bool, str | None]:
    evidence = candidate.get("evidence") or {}
    passage_id = candidate.get("source_passage_id") or evidence.get("passage_id")
    passage = passage_by_id.get(passage_id)
    if not passage:
        return False, "source_passage_missing"
    if evidence.get("text_sha256") != passage.get("text_sha256"):
        return False, "source_hash_mismatch"
    span = evidence.get("span")
    if not isinstance(span, list) or len(span) != 2 or not all(isinstance(value, int) for value in span):
        return False, "evidence_span_invalid"
    if span[0] < 0 or span[1] < span[0] or passage.get("content", "")[span[0]:span[1]] != evidence.get("quote"):
        return False, "evidence_span_mismatch"
    return True, None


def _graph_semantic_keys() -> set[tuple[str, str, str]]:
    return _snapshot_semantic_keys(ROOT / "graph")


def _snapshot_semantic_keys(snapshot: Path) -> set[tuple[str, str, str]]:
    path = snapshot / "assertions.jsonl"
    keys: set[tuple[str, str, str]] = set()
    for row in _read_jsonl(path):
        if row.get("predicate") in SEMANTIC_PREDICATES:
            keys.add((row.get("subject"), row.get("predicate"), row.get("object")))
    return keys


def _pre_repair_snapshot(current_candidate_hash: str | None) -> Path | None:
    """Locate the retained snapshot that published zero semantic edges."""
    previous = ROOT / "graph" / ".previous"
    matches: list[Path] = []
    if not previous.exists():
        return None
    for directory in previous.iterdir():
        manifest_path = directory / "manifest.json"
        if not manifest_path.exists():
            continue
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            continue
        if manifest.get("semantic_relationship_accepted_count") != 0:
            continue
        if current_candidate_hash and manifest.get("semantic_relationships_sha256") != current_candidate_hash:
            continue
        if (directory / "assertions.jsonl").exists():
            matches.append(directory)
    return max(matches, key=lambda path: path.stat().st_mtime) if matches else None


def reconcile(*, restore: bool = True, historical_path: Path | None = None) -> dict:
    """Reconcile and, by default, materialize only currently valid approvals."""
    historical_dir, historical_source = (historical_path, "explicit") if historical_path else _historical_snapshot()
    historical_file = historical_dir / "review" / "accepted_relationships.jsonl" if historical_dir else None
    historical = _read_jsonl(historical_file) if historical_file else []
    candidate_path = ROOT / "graph" / "candidates" / "semantic_relationships.jsonl"
    candidates = _read_jsonl(candidate_path)
    decisions = _read_jsonl(RELATIONSHIP_DECISIONS_PATH)
    passage_by_id = {row.get("id"): row for row in _read_jsonl(ROOT / "corpus" / "passages.jsonl")}
    entity_types = {
        row.get("id"): row.get("entity_type", row.get("type"))
        for row in _read_jsonl(REGISTRY_FILES["accepted"])
    }
    candidate_by_id = {row.get("id"): row for row in candidates}
    candidate_by_triplet: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for row in candidates:
        candidate_by_triplet[(row.get("subject"), row.get("predicate"), row.get("object"))].append(row)
    latest: dict[str, dict] = {}
    for decision in decisions:
        if decision.get("candidate_id"):
            latest[decision["candidate_id"]] = decision
    graph_before = _graph_semantic_keys()
    current_hash = _candidate_snapshot_hash(candidate_path)
    pre_repair_dir = _pre_repair_snapshot(current_hash)
    pre_repair_keys = _snapshot_semantic_keys(pre_repair_dir) if pre_repair_dir else set()
    detail: list[dict] = []
    classes = Counter()
    restore_candidates: list[dict] = []
    for historical_row in historical:
        historical_triplet = (
            historical_row.get("subject"),
            historical_row.get("predicate"),
            historical_row.get("object"),
        )
        candidate = candidate_by_id.get(historical_row.get("candidate_id"))
        if candidate is None:
            triplet_matches = candidate_by_triplet.get(historical_triplet, [])
            candidate = next((row for row in triplet_matches
                              if row.get("source_passage_id") == historical_row.get("source_passage_id")
                              and (row.get("evidence") or {}).get("text_sha256") ==
                              (historical_row.get("evidence") or {}).get("text_sha256")), None)
            if candidate is None and triplet_matches:
                candidate = triplet_matches[0]
        classification = "missing_current_candidate"
        reason = "candidate_id_and_triplet_not_found"
        decision = None
        evidence_valid = False
        eligibility_reason = None
        endpoint_same = False
        current_dependency_sha256 = None
        historical_evidence = historical_row.get("evidence") or {}
        if candidate is not None:
            endpoint_same = (candidate.get("subject"), candidate.get("object")) == (
                historical_row.get("subject"), historical_row.get("object"))
            current_evidence = candidate.get("evidence") or {}
            historical_evidence_same = all(
                current_evidence.get(key) == historical_evidence.get(key)
                for key in ("passage_id", "text_sha256", "span", "quote")
            )
            evidence_valid, evidence_reason = _evidence_check(candidate, passage_by_id)
            eligible, _score, eligibility_reason = _review_eligibility(candidate, entity_types, passage_by_id)
            current_dependency_sha256 = _candidate_dependency(candidate, passage_by_id, entity_types).get("dependency_sha256")
            decision = latest.get(candidate.get("id"))
            if not endpoint_same:
                classification, reason = "endpoint_changed", "current_candidate_endpoint_differs"
            elif not historical_evidence_same or not evidence_valid:
                classification, reason = "evidence_changed", evidence_reason or "historical_evidence_differs"
            elif not eligible:
                classification, reason = "ontology_invalid", eligibility_reason or "current_review_policy_rejected"
            elif decision and decision.get("decision") == "accept_provisional":
                classification, reason = "supported_eligible", "current_candidate_and_approval_revalidated"
            elif decision and decision.get("decision") in {"reject", "rejected"}:
                classification, reason = "ontology_invalid", "current_review_ledger_rejected_candidate"
            else:
                classification, reason = "publication_or_migration_defect", "valid_candidate_lacks_current_acceptance"
            if classification in {"supported_eligible", "publication_or_migration_defect"} and eligible and evidence_valid:
                restore_candidates.append(candidate)
        classes[classification] += 1
        detail.append({
            "historical_assertion_id": historical_row.get("id"),
            "historical_candidate_id": historical_row.get("candidate_id"),
            "current_candidate_id": candidate.get("id") if candidate else None,
            "subject": historical_row.get("subject"),
            "predicate": historical_row.get("predicate"),
            "object": historical_row.get("object"),
            "source_passage_id": historical_row.get("source_passage_id"),
            "classification": classification,
            "reason": reason,
            "evidence_valid": evidence_valid,
            "endpoint_same": endpoint_same,
            "current_decision": decision.get("decision") if decision else None,
            "historical_dependency_sha256": (historical_row.get("approval_dependency") or {}).get("dependency_sha256"),
            "current_dependency_sha256": current_dependency_sha256,
            "currently_published": historical_triplet in graph_before,
            "eligible_under_current_policy": classification in {"supported_eligible", "publication_or_migration_defect"},
        })
    appended_decisions: list[dict] = []
    if restore:
        for candidate in restore_candidates:
            candidate_id = candidate.get("id")
            current_decision = latest.get(candidate_id)
            if current_decision and current_decision.get("decision") in {"accept_provisional", "reject", "rejected"}:
                continue
            dependency = _candidate_dependency(candidate, passage_by_id, entity_types)
            decision_id = "relationship-decision:" + sha("historical-recovery:" + str(candidate_id) + str(current_hash))[:24]
            if any(row.get("id") == decision_id for row in decisions):
                continue
            row = {
                "id": decision_id,
                "candidate_id": candidate_id,
                "candidate_snapshot_sha256": current_hash,
                "candidate_snapshot_path": str(candidate_path.relative_to(ROOT)),
                "decision": "accept_provisional",
                "review_status": "provisionally_accepted",
                "human_reviewed": False,
                "reviewer": "historical_relationship_reconciliation_v1",
                "verification_method": "historical_approval_current_evidence_ontology_revalidation",
                "reason": "historical provisional approval restored after current revalidation; not scholarly approval",
                "candidate": candidate,
                "source_passage_id": candidate.get("source_passage_id"),
                "source_text_sha256": (candidate.get("evidence") or {}).get("text_sha256"),
                "subject": candidate.get("subject"),
                "object": candidate.get("object"),
                "predicate": candidate.get("predicate"),
                "evidence": candidate.get("evidence"),
                "qualifiers": candidate.get("qualifiers"),
                "approval_dependency": dependency,
            }
            decisions.append(row)
            latest[candidate_id] = row
            appended_decisions.append(row)
        if appended_decisions:
            write_jsonl(RELATIONSHIP_DECISIONS_PATH, decisions)
        approved, approval_meta = _approved_for_snapshot(candidates, decisions, current_hash, entity_types, passage_by_id)
        write_jsonl(APPROVED_RELATIONSHIPS_PATH, approved)
    else:
        approved = _read_jsonl(APPROVED_RELATIONSHIPS_PATH)
        approval_meta = {"approved_count": len(approved)}
    # The dependency deliberately excludes unrelated passages.  Check every
    # currently eligible historical candidate rather than relying on one sample.
    unrelated_passage = {"id": "passage:reconciliation:unrelated", "text_sha256": "unrelated", "content": "Unrelated addition."}
    unchanged = 0
    for candidate in restore_candidates:
        before = _candidate_dependency(candidate, passage_by_id, entity_types)["dependency_sha256"]
        augmented = dict(passage_by_id)
        augmented[unrelated_passage["id"]] = unrelated_passage
        after = _candidate_dependency(candidate, augmented, entity_types)["dependency_sha256"]
        unchanged += int(before == after)
    eligible_rows = [row for row in detail if row["classification"] in {"supported_eligible", "publication_or_migration_defect"}]
    report = {
        "version": "historical-relationship-reconciliation-v1",
        "status": "reconciled_and_materialized" if historical_file else "historical_snapshot_not_found",
        "historical_snapshot": str(historical_dir.relative_to(ROOT)) if historical_dir else None,
        "historical_snapshot_source": historical_source,
        "historical_rows": len(historical),
        "current_candidate_count": len(candidates),
        "current_review_decision_count": len(decisions),
        "classification_counts": dict(classes),
        "historical_rows_currently_published_before": sum(row["currently_published"] for row in detail),
        "historical_rows_eligible": len(eligible_rows),
        "historical_rows_materialized_after": sum(
            (row["subject"], row["predicate"], row["object"]) in {
                (item.get("subject"), item.get("predicate"), item.get("object")) for item in approved
            } for row in eligible_rows
        ),
        "appended_recovery_decisions": len(appended_decisions),
        "published_graph_semantic_edges_before": len(graph_before),
        "published_graph_semantic_edges_after_expected": len({
            (item.get("subject"), item.get("predicate"), item.get("object")) for item in approved
        }),
        "pre_repair_snapshot": str(pre_repair_dir.relative_to(ROOT)) if pre_repair_dir else None,
        "pre_repair_published_graph_semantic_edges": len(pre_repair_keys),
        "historical_rows_missing_from_pre_repair_snapshot": sum(
            (row["subject"], row["predicate"], row["object"]) not in pre_repair_keys
            for row in detail
        ) if pre_repair_dir else None,
        "unrelated_addition_dependency_checks": len(restore_candidates),
        "unrelated_addition_dependency_unchanged": unchanged,
        "unrelated_additions_do_not_remove_valid_approvals": unchanged == len(restore_candidates),
        "candidate_snapshot_sha256": current_hash,
        "candidate_snapshot_path": str(candidate_path.relative_to(ROOT)),
        "approved_path": str(APPROVED_RELATIONSHIPS_PATH.relative_to(ROOT)),
        "decision_path": str(RELATIONSHIP_DECISIONS_PATH.relative_to(ROOT)),
        "details_path": str(DETAIL_PATH.relative_to(ROOT)),
        "approval_materialization": approval_meta,
        "limitations": [
            "Rows remain machine-verified provisional and are not scholarly approval.",
            "Only current candidates with exact source evidence and current ontology eligibility can be restored.",
            "Model-generated candidates and upstream relationships are not imported by this reconciliation.",
        ],
    }
    write_jsonl(DETAIL_PATH, detail)
    write_json(REPORT_PATH, report)
    return report


if __name__ == "__main__":
    print(json.dumps(reconcile(), ensure_ascii=True))
