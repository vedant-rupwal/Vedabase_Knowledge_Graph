"""Produce reproducible graph outcome and semantic traversal reports.

This module is deliberately read-only with respect to the graph: it summarizes
the currently published snapshot and candidate semantic artifacts without
promoting any pending assertion.  The reports make structural growth and
semantic progress distinguishable.
"""
from __future__ import annotations

import json
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _iter_jsonl(path: Path):
    if not path.exists():
        return
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSONL at {path}:{line_number}: {exc}") from exc


def _read_json(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _classify_predicate(predicate: str | None) -> str:
    if predicate in {"PART_OF", "BELONGS_TO_WORK"}:
        return "structural"
    if predicate == "REFERS_TO":
        return "bibliographic"
    if predicate == "SPOKEN_BY":
        return "mention_attribution"
    if predicate in {
        "REFERENCES_VERSE", "EXPLAINS_CONCEPT", "DESCRIBES_PRACTICE",
        "PARENT_OF", "CHILD_OF", "SIBLING_OF", "SPOUSE_OF", "DISCIPLE_OF",
        "TEACHER_OF", "INSTRUCTS", "DEVOTEE_OF", "MANIFESTATION_OF",
        "PARTICIPATES_IN", "OCCURRED_AT", "CAUSES", "RECEIVES_BOON",
        "RECEIVES_CURSE",
    }:
        return "substantive_semantic"
    return "other"


def _evidence_required_complete(row: dict) -> bool:
    evidence = row.get("evidence") or {}
    predicate = row.get("predicate")
    if not row.get("source_passage_id") or evidence.get("passage_id") != row.get("source_passage_id"):
        return False
    if predicate in {"PART_OF", "BELONGS_TO_WORK"}:
        return all(evidence.get(field) not in (None, "") for field in
                   ("passage_id", "section_type", "edition_id", "text_sha256", "locator"))
    required = ("passage_id", "section_type", "text_sha256", "span", "quote")
    return all(evidence.get(field) not in (None, "") for field in required)


def _exact_span_quote_present(row: dict) -> bool:
    evidence = row.get("evidence") or {}
    return bool(evidence.get("quote") is not None
                and isinstance(evidence.get("span"), list)
                and len(evidence["span"]) == 2)


def _load_passage_work_map() -> dict[str, str]:
    # Passage IDs are bounded by the corpus size (58k), so this map is small
    # enough for reporting and avoids loading the graph into memory.
    return {
        row["id"]: row.get("work_id")
        for row in _iter_jsonl(ROOT / "corpus" / "passages.jsonl")
        if row.get("id")
    }


def _traversal_demo(rows: list[dict], max_depth: int = 2) -> dict:
    """Find a real multi-hop path in candidate semantic rows.

    Only resolved endpoints are traversed.  Every hop carries its own source
    passage and exact evidence, and the result remains explicitly candidate
    status.  The selection is deterministic by sorted assertion IDs.
    """
    usable = [
        row for row in rows
        if row.get("subject") and row.get("object")
        and row.get("review_status") == "pending_review"
        and row.get("predicate") not in {"EXPLAINS_CONCEPT", "DESCRIBES_PRACTICE"}
    ]
    # Prefer a path whose endpoints are explicit personality entities when the
    # pilot contains one.  This avoids presenting a fragile lineage-to-person
    # co-occurrence as the primary demonstration while retaining every row in
    # the candidate artifact for review.
    personality_rows = [
        row for row in usable
        if ":personality/" in str(row.get("subject"))
        and ":personality/" in str(row.get("object"))
    ]
    if personality_rows:
        usable = personality_rows
    usable.sort(key=lambda row: row.get("id", ""))
    adjacency: dict[str, list[dict]] = defaultdict(list)
    for row in usable:
        adjacency[row["subject"]].append(row)

    paths: list[list[dict]] = []

    def search(start: str, path: list[dict], seen: set[str]):
        if len(path) >= max_depth:
            paths.append(path)
            return
        current = path[-1]["object"] if path else start
        for edge in adjacency.get(current, []):
            target = edge["object"]
            if target in seen:
                continue
            search(start, path + [edge], seen | {target})

    for start in sorted(adjacency):
        search(start, [], {start})

    def path_score(path: list[dict]):
        score = 0
        for edge in path:
            phrase = str((edge.get("evidence") or {}).get("relation_phrase", "")).casefold()
            quote = str((edge.get("evidence") or {}).get("quote", "")).casefold()
            if any(term in phrase for term in ("father of", "mother of", "disciple of", "spiritual master of")):
                score += 3
            elif "son of" in phrase or "daughter of" in phrase:
                score += 1
            if "and others" in quote or "sons of" in quote:
                score -= 4
            if ":personality/" in str(edge.get("subject")) and ":personality/" in str(edge.get("object")):
                score += 1
        return score

    selected = max(paths, key=lambda path: (path_score(path), tuple(edge.get("id", "") for edge in path))) if paths else None

    if not selected:
        return {
            "status": "no_two_hop_candidate_path",
            "review_status": "pending_review",
            "paths": [],
            "basis": "candidate semantic assertions only",
        }

    return {
        "status": "candidate_path_found",
        "review_status": "pending_review",
        "basis": "candidate semantic assertions only; no accepted semantic edges",
        "path": {
            "start": selected[0]["subject"],
            "end": selected[-1]["object"],
            "hops": [
                {
                    "subject": edge.get("subject"),
                    "predicate": edge.get("predicate"),
                    "object": edge.get("object"),
                    "assertion_id": edge.get("id"),
                    "source_passage_id": edge.get("source_passage_id"),
                    "evidence": edge.get("evidence"),
                    "verification_status": edge.get("verification_status"),
                    "review_status": edge.get("review_status"),
                }
                for edge in selected
            ],
        },
    }


def _accepted_traversal(rows: list[dict], max_depth: int = 2) -> dict:
    """Find a bounded path using only published semantic assertions.

    Provisional edges are deliberately retained in the result with their
    machine-review status; they are not relabeled as scholarly verification.
    """
    allowed_statuses = {"accepted", "verified", "provisionally_accepted"}
    usable = [
        row for row in rows
        if row.get("subject") and row.get("object")
        and row.get("review_status") in allowed_statuses
        and _classify_predicate(row.get("predicate")) == "substantive_semantic"
    ]
    usable.sort(key=lambda row: row.get("id", ""))
    adjacency: dict[str, list[dict]] = defaultdict(list)
    for row in usable:
        adjacency[row["subject"]].append(row)
    paths: list[list[dict]] = []

    def search(start: str, path: list[dict], seen: set[str]):
        if len(path) >= max_depth:
            paths.append(path)
            return
        current = path[-1]["object"] if path else start
        for edge in adjacency.get(current, []):
            target = edge["object"]
            if target in seen:
                continue
            search(start, path + [edge], seen | {target})

    for start in sorted(adjacency):
        search(start, [], {start})
    if not paths:
        return {
            "status": "no_two_hop_accepted_semantic_path",
            "basis": "published semantic assertions only",
            "paths": [],
        }

    def path_score(path: list[dict]):
        score = 0
        for edge in path:
            predicate = edge.get("predicate")
            score += {"DISCIPLE_OF": 4, "TEACHER_OF": 4, "PARENT_OF": 3,
                      "DEVOTEE_OF": 2, "INSTRUCTS": 2}.get(predicate, 0)
            if ":personality/" in str(edge.get("subject")) and ":personality/" in str(edge.get("object")):
                score += 1
        return score

    selected = max(paths, key=lambda path: (path_score(path), tuple(edge.get("id", "") for edge in path)))
    return {
        "status": "published_semantic_path_found",
        "basis": "published semantic assertions only",
        "review_statuses": sorted({edge.get("review_status") for edge in selected}),
        "path": {
            "start": selected[0]["subject"],
            "end": selected[-1]["object"],
            "hops": [
                {
                    "subject": edge.get("subject"),
                    "predicate": edge.get("predicate"),
                    "object": edge.get("object"),
                    "assertion_id": edge.get("id"),
                    "source_passage_id": edge.get("source_passage_id"),
                    "evidence": edge.get("evidence"),
                    "verification_status": edge.get("verification_status"),
                    "review_status": edge.get("review_status"),
                }
                for edge in selected
            ],
        },
    }


def build_report() -> dict:
    started = time.perf_counter()
    graph_path = ROOT / "graph" / "assertions.jsonl"
    candidate_path = ROOT / "graph" / "candidates" / "assertions.jsonl"
    pilot_path = ROOT / "graph" / "candidates" / "semantic_pilot_assertions.jsonl"
    passage_work = _load_passage_work_map()

    accepted_predicates = Counter()
    accepted_methods = Counter()
    accepted_evidence_classes = Counter()
    accepted_categories = Counter()
    accepted_review_statuses = Counter()
    accepted_verification_statuses = Counter()
    accepted_semantic_by_status = Counter()
    accepted_by_work = Counter()
    accepted_evidence_complete = 0
    accepted_exact_span_quote = 0
    accepted_count = 0
    accepted_semantic = []
    for row in _iter_jsonl(graph_path):
        accepted_count += 1
        predicate = row.get("predicate")
        accepted_predicates[predicate] += 1
        accepted_methods[row.get("extraction_method")] += 1
        accepted_evidence_classes[row.get("evidence_class")] += 1
        accepted_categories[_classify_predicate(predicate)] += 1
        accepted_review_statuses[row.get("review_status") or "unspecified"] += 1
        accepted_verification_statuses[row.get("verification_status") or "unspecified"] += 1
        if _evidence_required_complete(row):
            accepted_evidence_complete += 1
        if _exact_span_quote_present(row):
            accepted_exact_span_quote += 1
        work_id = passage_work.get(row.get("source_passage_id"))
        if work_id:
            accepted_by_work[work_id] += 1
        if _classify_predicate(predicate) == "substantive_semantic":
            accepted_semantic.append(row)
            accepted_semantic_by_status[row.get("review_status") or "unspecified"] += 1

    candidate_predicates = Counter()
    candidate_methods = Counter()
    candidate_categories = Counter()
    candidate_triplets = Counter()
    candidate_count = 0
    for row in _iter_jsonl(candidate_path):
        candidate_count += 1
        candidate_predicates[row.get("predicate")] += 1
        candidate_methods[row.get("extraction_method")] += 1
        candidate_categories[_classify_predicate(row.get("predicate"))] += 1
        candidate_triplets[(row.get("subject"), row.get("predicate"), row.get("object"))] += 1

    pilot_rows = list(_iter_jsonl(pilot_path))
    pilot_valid = sum(bool((row.get("evidence_validation") or {}).get("valid")) for row in pilot_rows)
    semantic_pilot = _read_json(ROOT / "reports" / "semantic_pilot.json", {})
    validation = _read_json(ROOT / "reports" / "graph_validation.json", {})
    manifest = _read_json(ROOT / "graph" / "manifest.json", {})
    publication = _read_json(ROOT / "graph" / "publication.json", {})
    speaker_audit = _read_json(ROOT / "reports" / "speaker_attribution_audit.json", {})
    relationship_evaluation = _read_json(ROOT / "reports" / "semantic_relationship_evaluation.json", {})
    semantic_evaluation = _read_json(ROOT / "reports" / "semantic_evaluation.json", {})
    relationship_review = _read_json(ROOT / "reports" / "relationship_review.json", {})
    historical_reconciliation = _read_json(ROOT / "reports" / "historical_relationship_reconciliation.json", {})
    local_model_pilot = _read_json(ROOT / "reports" / "local_model_semantic_pilot.json", {})
    local_model_history = _read_json(ROOT / "reports" / "local_model_semantic_pilot_history.json", {})
    hybrid_pilot = _read_json(ROOT / "reports" / "semantic_hybrid_pilot.json", {})
    excerpt_audit = _read_json(ROOT / "reports" / "semantic_relationship_excerpt_audit.json", {})
    open_world_relationships = _read_json(ROOT / "reports" / "open_world_relationships.json", {})
    open_world_model_pilot = _read_json(ROOT / "reports" / "open_world_local_model_pilot.json", {})
    contextual_reclassification = _read_json(ROOT / "reports" / "contextual_reclassification.json", {})
    groq_status = _read_json(ROOT / "reports" / "groq_provider_status.json", {})
    groq_batch = _read_json(ROOT / "reports" / "groq_semantic_batch.json", {})
    groq_reconciliation = _read_json(ROOT / "reports" / "groq_live_pilot_reconciliation.json", {})
    groq_benchmark = _read_json(ROOT / "reports" / "groq_benchmark.json", {})
    hf_space_status = _read_json(ROOT / "reports" / "hf_space_provider_status.json", {})
    hf_space_batch = _read_json(ROOT / "reports" / "hf_space_semantic_batch.json", {})
    hf_space_eligibility = _read_json(ROOT / "reports" / "hf_space_eligibility.json", {})
    hf_space_benchmark = _read_json(ROOT / "reports" / "hf_space_benchmark.json", {})
    hf_space_connectivity = _read_json(ROOT / "reports" / "hf_space_connectivity.json", {})
    in_agent_report = _read_json(ROOT / "reports" / "in_agent_semantic_production.json", {})
    in_agent_history = list(_iter_jsonl(ROOT / "reports" / "in_agent_semantic_runs.jsonl"))
    task_exchange_export = _read_json(ROOT / "reports" / "task_exchange_export.json", {})
    task_exchange_import = _read_json(ROOT / "reports" / "task_exchange_import.json", {})
    registry_manifest = _read_json(ROOT / "registry" / "manifest.json", {})
    seed_discovery_incremental = _read_json(ROOT / "reports" / "seed_discovery_incremental.json", {})
    seed_classification = _read_json(ROOT / "reports" / "seed_classification.json", {})
    seed_merge_repair = _read_json(ROOT / "registry" / "incremental_merge_count_repair.json", {})
    seed_candidate_evaluation = _read_json(ROOT / "reports" / "candidate_evaluation_summary.json", {})
    event_count = sum(1 for _ in _iter_jsonl(ROOT / "graph" / "events.jsonl"))

    report = {
        "version": "semantic-graph-outcomes-v1",
        "status": "published_snapshot_summary",
        "generated_runtime_seconds": round(time.perf_counter() - started, 3),
        "graph_manifest": manifest,
        "publication": publication,
        "validation": validation,
        "accepted_graph": {
            "assertion_count": accepted_count,
            "predicate_counts": dict(accepted_predicates),
            "extraction_method_counts": dict(accepted_methods),
            "evidence_class_counts": dict(accepted_evidence_classes),
            "relationship_class_counts": dict(accepted_categories),
            "review_status_counts": dict(accepted_review_statuses),
            "verification_status_counts": dict(accepted_verification_statuses),
            "substantive_semantic_assertions": len(accepted_semantic),
            "substantive_semantic_by_review_status": dict(accepted_semantic_by_status),
            "evidence_required_fields_complete_count": accepted_evidence_complete,
            "evidence_complete_rate": round(accepted_evidence_complete / accepted_count, 6) if accepted_count else 0,
            "exact_span_quote_count": accepted_exact_span_quote,
            "exact_span_quote_rate": round(accepted_exact_span_quote / accepted_count, 6) if accepted_count else 0,
            "assertions_by_work": dict(accepted_by_work),
        },
        "candidate_graph": {
            "assertion_count": candidate_count,
            "predicate_counts": dict(candidate_predicates),
            "extraction_method_counts": dict(candidate_methods),
            "relationship_class_counts": dict(candidate_categories),
            "open_world_relationship_candidates": manifest.get("open_world_relationship_candidate_count", open_world_relationships.get("open_world_relationship_candidates", 0)),
            "open_world_entity_candidates": manifest.get("open_world_entity_candidate_count", open_world_relationships.get("open_world_entity_candidates", 0)),
            "unique_subject_predicate_object_triplets": len(candidate_triplets),
            "multiple_evidence_support_rows": sum(max(0, count - 1) for count in candidate_triplets.values()),
            "groq_model_relationship_candidates": manifest.get("groq_model_relationship_candidate_count", groq_batch.get("relationship_candidates", 0)),
            "groq_model_entity_candidates": manifest.get("groq_model_entity_candidate_count", groq_batch.get("entity_candidates", 0)),
            "groq_model_event_candidates": manifest.get("groq_model_event_candidate_count", groq_batch.get("event_candidates", 0)),
            "hf_space_model_relationship_candidates": manifest.get("hf_space_model_relationship_candidate_count", hf_space_batch.get("relationship_candidates", 0)),
            "hf_space_model_entity_candidates": manifest.get("hf_space_model_entity_candidate_count", hf_space_batch.get("entity_candidates", 0)),
            "hf_space_model_event_candidates": manifest.get("hf_space_model_event_candidate_count", hf_space_batch.get("event_candidates", 0)),
            "portable_cloud_relationship_candidates": manifest.get("portable_cloud_relationship_candidate_count", task_exchange_import.get("counts", {}).get("relationships", 0)),
            "portable_cloud_entity_candidates": manifest.get("portable_cloud_entity_candidate_count", task_exchange_import.get("counts", {}).get("entities", 0)),
            "portable_cloud_event_candidates": manifest.get("portable_cloud_event_candidate_count", task_exchange_import.get("counts", {}).get("events", 0)),
            "in_agent_relationship_candidates": manifest.get("in_agent_relationship_candidate_count", 0),
            "in_agent_entity_candidates": manifest.get("in_agent_entity_candidate_count", 0),
            "in_agent_event_candidates": manifest.get("in_agent_event_candidate_count", 0),
        },
        "seed_registry": {
            "accepted_count": registry_manifest.get("accepted_count", 0),
            "candidate_count": registry_manifest.get("normalized_candidate_count", 0),
            "unresolved_count": registry_manifest.get("unresolved_count", 0),
            "candidate_type_counts": (registry_manifest.get("last_operation", {}).get("candidate_type_counts", {})
                                      or seed_classification.get("type_counts", {})),
            "classification": seed_classification,
            "merge_count_repair": seed_merge_repair,
            "candidate_evaluation": seed_candidate_evaluation,
            "incremental_discovery": seed_discovery_incremental,
        },
        "semantic_pilot": {
            "candidate_rows": len(pilot_rows),
            "evidence_valid_rows": pilot_valid,
            "report": semantic_pilot,
        },
        "semantic_relationship_engine": {
            "candidate_evaluation": relationship_evaluation,
            "semantic_evaluation": semantic_evaluation,
            "review": relationship_review,
            "historical_relationship_reconciliation": historical_reconciliation,
            "local_model_pilot": local_model_pilot,
            "local_model_history": local_model_history,
            "hybrid_pilot": hybrid_pilot,
            "excerpt_audit_reconciliation": excerpt_audit,
            "open_world_relationships": open_world_relationships,
            "open_world_local_model_pilot": open_world_model_pilot,
            "contextual_reclassification": contextual_reclassification,
            "groq_provider_status": groq_status,
            "groq_semantic_batch": groq_batch,
            "groq_live_pilot_reconciliation": groq_reconciliation,
            "groq_benchmark": groq_benchmark,
            "hf_space_provider_status": hf_space_status,
            "hf_space_semantic_batch": hf_space_batch,
            "hf_space_eligibility": hf_space_eligibility,
            "hf_space_benchmark": hf_space_benchmark,
            "hf_space_connectivity": hf_space_connectivity,
            "in_agent_semantic_production": in_agent_report,
            "in_agent_semantic_run_history": in_agent_history,
        },
        "events": {
            "candidate_event_count": event_count,
            "accepted_event_assertions": 0,
            "review_status": "pending_review",
        },
        "speaker_attribution": speaker_audit,
        "traversal": _traversal_demo(pilot_rows),
        "accepted_semantic_traversal": _accepted_traversal(accepted_semantic),
        "interpretation": {
            "accepted_semantic_edges_are_zero": len(accepted_semantic) == 0,
            "published_semantic_edges_are_provisional_or_verified": True,
            "provisional_edges_are_not_scholarly_verification": any(
                row.get("review_status") == "provisionally_accepted" for row in accepted_semantic
            ),
            "structural_and_bibliographic_counts_must_not_be_reported_as_semantic_coverage": True,
            "candidate_relationships_require_independent_review_before_promotion": True,
        },
    }
    baseline = {
        "baseline_version": "graph-manifest-v2-ontology-engine",
        "status": "validated_baseline",
        "accepted_assertion_count": accepted_count,
        "candidate_assertion_count": candidate_count,
        "entity_count": manifest.get("entity_count"),
        "mention_count": manifest.get("mention_count"),
        "unresolved_mention_count": manifest.get("unresolved_mention_count"),
        "assertions_by_predicate": dict(accepted_predicates),
        "assertions_by_extraction_method": dict(accepted_methods),
        "assertions_by_evidence_class": dict(accepted_evidence_classes),
        "relationship_groups": dict(accepted_categories),
        "review_status_counts": dict(accepted_review_statuses),
        "verification_status_counts": dict(accepted_verification_statuses),
        "substantive_semantic_by_review_status": dict(accepted_semantic_by_status),
        "evidence_required_fields_complete": accepted_evidence_complete,
        "exact_span_quote_count": accepted_exact_span_quote,
        "source_corpus_sha256": manifest.get("passages_sha256"),
        "graph_manifest": manifest,
        "publication": publication,
        "validation_result": {
            key: validation.get(key)
            for key in ("status", "passages_checked", "entities_checked", "assertions_checked",
                        "valid_assertions", "invalid_assertions", "corpus_sha256", "publication")
        },
        "semantic_pilot": semantic_pilot,
        "semantic_relationship_review": relationship_review,
        "local_model_pilot": local_model_pilot,
        "local_model_history": local_model_history,
        "semantic_hybrid_pilot": hybrid_pilot,
        "semantic_relationship_excerpt_audit": excerpt_audit,
        "open_world_relationships": open_world_relationships,
        "open_world_local_model_pilot": open_world_model_pilot,
        "contextual_reclassification": contextual_reclassification,
        "seed_registry": registry_manifest,
        "seed_discovery_incremental": seed_discovery_incremental,
        "seed_classification": seed_classification,
        "seed_merge_count_repair": seed_merge_repair,
        "seed_candidate_evaluation": seed_candidate_evaluation,
        "groq_provider_status": groq_status,
        "groq_semantic_batch": groq_batch,
        "groq_live_pilot_reconciliation": groq_reconciliation,
        "groq_benchmark": groq_benchmark,
        "hf_space_provider_status": hf_space_status,
        "hf_space_semantic_batch": hf_space_batch,
        "hf_space_eligibility": hf_space_eligibility,
        "hf_space_benchmark": hf_space_benchmark,
        "hf_space_connectivity": hf_space_connectivity,
    }
    groq_checkpoint = _read_json(ROOT / "cache" / "groq" / "checkpoint.json", {})
    task_exchange_export = _read_json(ROOT / "reports" / "task_exchange_export.json", {})
    task_exchange_import = _read_json(ROOT / "reports" / "task_exchange_import.json", {})
    semantic_snapshot = {
        "version": "semantic-snapshot-v1",
        "status": "current_local_snapshot",
        "generated_runtime_seconds": round(time.perf_counter() - started, 3),
        "canonical_source": {
            "passages": manifest.get("passage_count", validation.get("passages_checked")),
            "passages_checked": validation.get("passages_checked"),
            "source_corpus_sha256": manifest.get("passages_sha256"),
            "rights_policy": manifest.get("rights_policy"),
        },
        "published_graph": {
            "entities": manifest.get("entity_count"),
            "accepted_assertions": accepted_count,
            "accepted_structural_assertions": accepted_categories.get("structural", 0),
            "accepted_bibliographic_assertions": accepted_categories.get("bibliographic", 0),
            "accepted_mention_attribution_assertions": accepted_categories.get("mention_attribution", 0),
            "accepted_substantive_semantic_assertions": len(accepted_semantic),
            "validation_status": validation.get("status"),
            "validation_failures": validation.get("failure_count"),
        },
        "candidate_semantics": {
            "strict_relationship_candidates": manifest.get("semantic_relationship_candidate_count", 0),
            "open_world_relationship_candidates": manifest.get("open_world_relationship_candidate_count", 0),
            "open_world_entity_candidates": manifest.get("open_world_entity_candidate_count", 0),
            "deterministic_event_candidates": event_count,
            "in_agent_relationship_candidates": manifest.get("in_agent_relationship_candidate_count", 0),
            "in_agent_entity_candidates": manifest.get("in_agent_entity_candidate_count", 0),
            "in_agent_event_candidates": manifest.get("in_agent_event_candidate_count", 0),
            "in_agent_run_count": len(in_agent_history),
            "in_agent_source_read_passages": sum(row.get("passage_count", 0) for row in in_agent_history),
            "unresolved_mentions": manifest.get("unresolved_mention_count"),
            "unique_subject_predicate_object_triplets": len(candidate_triplets),
            "multiple_evidence_support_rows": sum(max(0, count - 1) for count in candidate_triplets.values()),
            "multiple_evidence_occurrences": sum(
                max(1, len(row.get("supporting_evidence") or []))
                for row in accepted_semantic
            ),
        },
        "groq": {
            "status": groq_status.get("status"),
            "model": groq_status.get("model"),
            "prompt_version": groq_status.get("prompt_version"),
            "request_count_lifetime": groq_checkpoint.get("request_count", 0),
            "total_tokens_lifetime": groq_checkpoint.get("total_tokens", 0),
            "current_run": groq_checkpoint.get("current_run", {}),
            "generated_relationship_candidates": groq_batch.get("relationship_candidates", 0),
            "generated_entity_candidates": groq_batch.get("entity_candidates", 0),
            "generated_event_candidates": groq_batch.get("event_candidates", 0),
            "reconciled_live_pilot_relationship_candidates": groq_reconciliation.get("relationship_candidates", 0),
            "reconciled_live_pilot_structurally_valid": groq_reconciliation.get("structurally_valid_relationship_candidates", 0),
            "reconciled_live_pilot_missing_passage_rows": groq_reconciliation.get("missing_passage_rows", 0),
            "external_transmission": bool(groq_batch.get("external_transmission", False) or
                                           groq_reconciliation.get("external_transmission", False)),
        },
        "portable_task_exchange": {
            "export": task_exchange_export,
            "import": task_exchange_import,
        },
        "quality": {
            "semantic_evaluation_status": semantic_evaluation.get("status"),
            "semantic_metrics": semantic_evaluation.get("metrics"),
            "qualified_human_reviewed": bool(
                relationship_review.get("human_reviewed") or semantic_evaluation.get("qualified_reviewed")
            ),
        },
        "promotion_boundary": "model and portable-worker outputs remain candidate-only; no automatic promotion",
        "seed_registry": {
            "accepted_count": registry_manifest.get("accepted_count", 0),
            "candidate_count": registry_manifest.get("normalized_candidate_count", 0),
            "unresolved_count": registry_manifest.get("unresolved_count", 0),
            "candidate_type_counts": (registry_manifest.get("last_operation", {}).get("candidate_type_counts", {})
                                      or seed_classification.get("type_counts", {})),
            "incremental_discovery": seed_discovery_incremental,
            "classification": seed_classification,
            "merge_count_repair": seed_merge_repair,
            "candidate_evaluation": seed_candidate_evaluation,
        },
    }
    (ROOT / "reports").mkdir(parents=True, exist_ok=True)
    (ROOT / "reports" / "semantic_graph_outcomes.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (ROOT / "reports" / "semantic_pilot_traversal.json").write_text(
        json.dumps(report["traversal"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (ROOT / "reports" / "accepted_semantic_traversal.json").write_text(
        json.dumps(report["accepted_semantic_traversal"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (ROOT / "reports" / "graph_baseline_current.json").write_text(
        json.dumps(baseline, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (ROOT / "reports" / "current_semantic_snapshot.json").write_text(
        json.dumps(semantic_snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


if __name__ == "__main__":
    # Keep the CLI usable on Windows consoles whose legacy code page cannot
    # encode IAST text; the persisted report remains UTF-8/Unicode.
    print(json.dumps(build_report(), ensure_ascii=True, indent=2))
