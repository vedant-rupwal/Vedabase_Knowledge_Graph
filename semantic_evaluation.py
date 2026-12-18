"""Build and score a source-linked semantic evaluation intake.

This module deliberately does not manufacture a scholarly gold set.  It uses
the current snapshot-bound relationship decisions as provisional positive
labels, the earlier excerpt triage as explicitly preliminary negative labels,
and leaves a deterministic holdout unlabeled.  Qualified precision/recall
remain null until an independent reviewer adjudicates the records.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parent
CORPUS_PATH = ROOT / "corpus" / "passages.jsonl"
CANDIDATE_PATH = ROOT / "graph" / "candidates" / "semantic_relationships.jsonl"
DECISIONS_PATH = ROOT / "graph" / "review" / "relationship_review_decisions.jsonl"
AUDIT_PATH = ROOT / "graph" / "review" / "semantic_relationship_excerpt_audit_reconciliation.jsonl"
GOLD_PATH = ROOT / "reports" / "semantic_gold_set.jsonl"
REPORT_PATH = ROOT / "reports" / "semantic_evaluation.json"
PASSAGE_SET_PATH = ROOT / "reports" / "semantic_passage_evaluation_set.jsonl"
MENTION_CACHE_PATH = ROOT / "cache" / "extraction" / "entity_mentions.jsonl"
EVENT_PATH = ROOT / "graph" / "events.jsonl"


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def evidence_check(evidence: dict[str, Any] | None,
                   passages: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Verify a candidate's locator, source hash and exact quote locally."""
    evidence = evidence or {}
    passage_id = evidence.get("passage_id")
    passage = passages.get(passage_id)
    result: dict[str, Any] = {
        "passage_id": passage_id,
        "passage_present": bool(passage),
        "source_hash_matches": False,
        "span_valid": False,
        "quote_matches": False,
        "valid": False,
    }
    if not passage:
        return result
    content = str(passage.get("content") or "")
    expected_hash = evidence.get("text_sha256")
    actual_hash = passage.get("text_sha256") or sha256_text(content)
    result["source_hash_matches"] = not expected_hash or expected_hash == actual_hash
    span = evidence.get("span")
    quote = evidence.get("quote")
    if isinstance(span, list) and len(span) == 2 and all(isinstance(x, int) for x in span):
        start, end = span
        result["span_valid"] = 0 <= start <= end <= len(content)
        if result["span_valid"] and isinstance(quote, str):
            result["quote_matches"] = content[start:end] == quote
    result["valid"] = bool(result["source_hash_matches"] and
                             result["span_valid"] and result["quote_matches"])
    return result


def _candidate_key(row: dict[str, Any]) -> tuple[Any, ...]:
    return (row.get("subject"), row.get("predicate"), row.get("object"))


def _snapshot_hash(path: Path) -> str:
    return sha256_bytes(path.read_bytes()) if path.exists() else "missing"


def _load_passages() -> dict[str, dict[str, Any]]:
    return {row["id"]: row for row in read_jsonl(CORPUS_PATH) if row.get("id")}


def _passage_inventory(passages: dict[str, dict[str, Any]],
                       candidate_rows: list[dict[str, Any]],
                       accepted_rows: list[dict[str, Any]],
                       event_rows: list[dict[str, Any]],
                       mention_rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Create source-linked inventories for stable passage evaluation.

    These inventories are deliberately labelled provisional: they contain all
    currently observed deterministic/model candidates and mentions, but cannot
    establish that an unobserved relationship is absent.  A qualified reviewer
    can complete the arrays without changing passage selection.
    """
    inventory = {
        passage_id: {
            "passage_id": passage_id,
            "source_text_sha256": passage.get("text_sha256"),
            "work_id": passage.get("work_id"),
            "section_type": passage.get("section_type"),
            "expected_entity_inventory": [],
            "expected_relationship_inventory": [],
            "expected_event_inventory": [],
            "inventory_status": "provisional_source_linked_not_gold",
            "qualified_reviewed": False,
            "independent": False,
        }
        for passage_id, passage in passages.items()
    }
    for mention_row in mention_rows:
        passage_id = mention_row.get("passage_id")
        if passage_id in inventory:
            for mention in mention_row.get("mentions", []):
                inventory[passage_id]["expected_entity_inventory"].append({
                    "surface": mention.get("surface"), "span": mention.get("span"),
                    "entity_id": mention.get("entity_id"), "status": mention.get("status"),
                    "candidate_entity_ids": mention.get("candidate_entity_ids", []),
                    "inventory_source": "entity_mention_cache",
                })
    for row in candidate_rows + accepted_rows:
        passage_id = row.get("source_passage_id") or (row.get("evidence") or {}).get("passage_id")
        if passage_id in inventory:
            inventory[passage_id]["expected_relationship_inventory"].append({
                "id": row.get("id"), "subject": row.get("subject"),
                "predicate": row.get("predicate"), "object": row.get("object"),
                "evidence": row.get("evidence"), "inventory_source": "graph_candidate_or_assertion",
            })
    for row in event_rows:
        passage_id = row.get("source_passage_id") or (row.get("evidence") or {}).get("passage_id")
        if passage_id in inventory:
            inventory[passage_id]["expected_event_inventory"].append({
                "id": row.get("id"), "event_type": row.get("event_type"),
                "evidence": row.get("evidence"), "inventory_source": "event_candidate",
            })
    for row in inventory.values():
        row["expected_entity_inventory"] = sorted(row["expected_entity_inventory"], key=lambda item: json.dumps(item, ensure_ascii=False, sort_keys=True))
        row["expected_relationship_inventory"] = sorted(row["expected_relationship_inventory"], key=lambda item: json.dumps(item, ensure_ascii=False, sort_keys=True))
        row["expected_event_inventory"] = sorted(row["expected_event_inventory"], key=lambda item: json.dumps(item, ensure_ascii=False, sort_keys=True))
    return inventory


def _stable_passage_set(passages: dict[str, dict[str, Any]], inventories: dict[str, dict[str, Any]],
                        sample_size: int, *, force: bool = False) -> list[dict[str, Any]]:
    """Select a deterministic passage-level holdout independent of candidates."""
    existing = read_jsonl(PASSAGE_SET_PATH) if PASSAGE_SET_PATH.exists() and not force else []
    existing_ids = [row.get("passage_id") for row in existing if row.get("passage_id") in passages]
    selected_ids = existing_ids[:max(0, sample_size)]
    if len(selected_ids) < sample_size:
        remaining = [passage_id for passage_id in passages if passage_id not in set(selected_ids)]
        remaining.sort(key=lambda passage_id: sha256_text("passage-evaluation:" + passage_id))
        selected_ids.extend(remaining[:max(0, sample_size - len(selected_ids))])
    rows = []
    for passage_id in selected_ids:
        row = dict(inventories[passage_id])
        row["id"] = "evaluation-passage:" + sha256_text(passage_id)[:24]
        row["evaluation_split"] = "held_out" if int(sha256_text(passage_id)[0:2], 16) % 5 == 0 else "development"
        row["label_status"] = "awaiting_qualified_passage_annotation"
        rows.append(row)
    write_jsonl(PASSAGE_SET_PATH, rows)
    return rows


def _decision_examples(candidates: dict[str, dict[str, Any]],
                       decisions: list[dict[str, Any]],
                       snapshot_hash: str) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    for decision in decisions:
        if decision.get("candidate_snapshot_sha256") != snapshot_hash:
            continue
        if decision.get("decision") != "accept_provisional":
            continue
        candidate_id = decision.get("candidate_id")
        candidate = candidates.get(candidate_id)
        if not candidate:
            continue
        selected.append({
            "id": "gold:" + sha256_text("positive:" + candidate_id)[:24],
            "candidate_id": candidate_id,
            "candidate_snapshot_sha256": snapshot_hash,
            "label": "supports_candidate",
            "label_status": "provisional_source_inspection",
            "qualified_reviewed": False,
            "human_reviewed": False,
            "independent": False,
            "adjudication_method": "deterministic_source_inspection_v1",
            "evaluation_basis": "current_snapshot_provisional_acceptance",
            "record": candidate,
        })
    return selected


def _preliminary_negative_examples(candidates: dict[str, dict[str, Any]],
                                   audit_rows: list[dict[str, Any]],
                                   snapshot_hash: str) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in audit_rows:
        candidate_id = row.get("candidate_id")
        if row.get("triage") != "reject_as_written" or not row.get("candidate_present_current_snapshot"):
            continue
        candidate = candidates.get(candidate_id)
        if not candidate or candidate_id in seen:
            continue
        seen.add(candidate_id)
        selected.append({
            "id": "gold:" + sha256_text("negative:" + candidate_id)[:24],
            "candidate_id": candidate_id,
            "candidate_snapshot_sha256": snapshot_hash,
            "label": "reject_as_written",
            "label_status": "preliminary_excerpt_triage",
            "qualified_reviewed": False,
            "human_reviewed": False,
            "independent": False,
            "adjudication_method": "assistant_excerpt_only_preliminary_triage",
            "evaluation_basis": "historical_audit_reconciled_by_stable_candidate_id",
            "record": candidate,
        })
    return selected


def _holdout_examples(candidates: dict[str, dict[str, Any]],
                      labeled_ids: set[str], snapshot_hash: str,
                      limit: int) -> list[dict[str, Any]]:
    rows = [row for cid, row in sorted(candidates.items()) if cid not in labeled_ids]
    rows = rows[:max(0, limit)]
    return [{
        "id": "gold:" + sha256_text("holdout:" + row["id"])[:24],
        "candidate_id": row["id"],
        "candidate_snapshot_sha256": snapshot_hash,
        "label": None,
        "label_status": "awaiting_qualified_review",
        "qualified_reviewed": False,
        "human_reviewed": False,
        "independent": False,
        "adjudication_method": None,
        "evaluation_basis": "deterministic_stratified_holdout",
        "record": row,
    } for row in rows]


def _assign_splits(rows: list[dict[str, Any]]) -> None:
    """Assign stable development/held-out partitions without random state."""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[row["label_status"]].append(row)
    for group in grouped.values():
        group.sort(key=lambda row: row["id"])
        heldout_start = max(1, int(len(group) * 0.8)) if len(group) > 1 else len(group)
        for index, row in enumerate(group):
            row["evaluation_split"] = "held_out" if index >= heldout_start else "development"


def evaluate_records(rows: list[dict[str, Any]],
                     passages: dict[str, dict[str, Any]]) -> dict[str, Any]:
    counts = Counter()
    by_predicate: dict[str, Counter] = defaultdict(Counter)
    by_section: dict[str, Counter] = defaultdict(Counter)
    tp = fp = fn = 0
    for row in rows:
        record = row.get("record") or {}
        check = evidence_check(record.get("evidence"), passages)
        row["evidence_check"] = check
        counts["total"] += 1
        counts["evidence_valid"] += int(check["valid"])
        label = row.get("label")
        if label is None:
            counts["unlabeled"] += 1
        elif label == "supports_candidate":
            counts["preliminary_positive"] += 1
            tp += 1
        elif label == "reject_as_written":
            counts["preliminary_negative"] += 1
            fp += 1
        section = (record.get("evidence") or {}).get("section_type") or "unknown"
        predicate = record.get("predicate") or "unknown"
        by_section[section]["total"] += 1
        by_section[section]["evidence_valid"] += int(check["valid"])
        by_predicate[predicate]["total"] += 1
        by_predicate[predicate]["evidence_valid"] += int(check["valid"])
    labeled = tp + fp
    preliminary_precision = tp / labeled if labeled else None
    # There is no exhaustive positive universe in this intake, so recall is not
    # estimated even when every selected positive has a matching prediction.
    return {
        "counts": dict(counts),
        "preliminary_label_agreement": {
            "precision": preliminary_precision,
            "recall": None,
            "f1": None,
            "interpretation": "selection-biased preliminary agreement; not a quality estimate",
        },
        "evidence_support_accuracy": (counts["evidence_valid"] / counts["total"]
                                       if counts["total"] else None),
        "by_predicate": {key: dict(value) for key, value in sorted(by_predicate.items())},
        "by_section_type": {key: dict(value) for key, value in sorted(by_section.items())},
        "qualified_precision": None,
        "qualified_recall": None,
        "qualified_f1": None,
    }


def _coverage_matrix(rows: list[dict[str, Any]],
                     passages: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Report whether the requested semantic-evaluation surfaces are present.

    Counts are coverage signals, not quality claims.  The label state is kept
    explicit so a large unlabeled sample cannot be mistaken for a reviewed
    benchmark.
    """
    work_ids: set[str] = set()
    source_passages: set[str] = set()
    section_counts: Counter[str] = Counter()
    negated = 0
    for row in rows:
        record = row.get("record") or {}
        evidence = record.get("evidence") or {}
        passage_id = evidence.get("passage_id") or record.get("source_passage_id")
        if passage_id:
            source_passages.add(passage_id)
            passage = passages.get(passage_id)
            if passage and passage.get("work_id"):
                work_ids.add(passage["work_id"])
        section_counts[evidence.get("section_type") or "unknown"] += 1
        if (record.get("qualifiers") or {}).get("negated") is True:
            negated += 1
    accepted_assertions = read_jsonl(ROOT / "graph" / "assertions.jsonl")
    unresolved = read_jsonl(ROOT / "graph" / "review" / "unresolved_mentions.jsonl")
    events = read_jsonl(ROOT / "graph" / "events.jsonl")
    speaker = sum(row.get("predicate") == "SPOKEN_BY" for row in accepted_assertions)
    references = sum(row.get("predicate") == "REFERS_TO" for row in accepted_assertions)
    return {
        "books": {"source_books_in_intake": len(work_ids), "label_status": "provisional_or_unlabeled"},
        "section_types": {key: {"count": value, "label_status": "provisional_or_unlabeled"}
                          for key, value in sorted(section_counts.items())},
        "ambiguous_entity_mentions": {
            "available_for_review": len(unresolved), "labeled_in_this_intake": 0,
            "label_status": "awaiting_qualified_review",
        },
        "negation_or_modality": {
            "explicit_negated_relation_candidates": negated,
            "label_status": "awaiting_qualified_review",
        },
        "speaker_attribution": {
            "accepted_structural_examples_available": speaker,
            "labeled_in_this_intake": 0,
            "label_status": "awaiting_qualified_review",
        },
        "cross_references": {
            "accepted_reference_examples_available": references,
            "labeled_in_this_intake": 0,
            "label_status": "awaiting_qualified_review",
        },
        "events": {
            "candidate_events_available": len(events),
            "labeled_in_this_intake": 0,
            "label_status": "awaiting_qualified_review",
        },
        "multi_passage_relationship_context": {
            "distinct_source_passages_in_intake": len(source_passages),
            "label_status": "provisional_or_unlabeled",
        },
    }


def run(sample_size: int = 100, force: bool = False) -> dict[str, Any]:
    candidates_rows = read_jsonl(CANDIDATE_PATH)
    candidates = {row["id"]: row for row in candidates_rows if row.get("id")}
    snapshot_hash = _snapshot_hash(CANDIDATE_PATH)
    passages = _load_passages()
    decisions = read_jsonl(DECISIONS_PATH)
    audit_rows = read_jsonl(AUDIT_PATH)
    accepted_assertions = read_jsonl(ROOT / "graph" / "assertions.jsonl")
    event_rows = read_jsonl(EVENT_PATH)
    mention_rows = read_jsonl(MENTION_CACHE_PATH)
    inventories = _passage_inventory(passages, candidates_rows, accepted_assertions, event_rows, mention_rows)
    passage_evaluation_rows = _stable_passage_set(passages, inventories, sample_size, force=force)

    positives = _decision_examples(candidates, decisions, snapshot_hash)
    negatives = _preliminary_negative_examples(candidates, audit_rows, snapshot_hash)
    # Reserve one fifth for preliminary labels and leave the remainder as a
    # deterministic holdout.  Never duplicate a candidate across partitions.
    positive_limit = min(len(positives), max(1, sample_size // 5))
    negative_limit = min(len(negatives), max(1, sample_size // 5))
    positives = sorted(positives, key=lambda row: row["id"])[:positive_limit]
    negatives = sorted(negatives, key=lambda row: row["id"])[:negative_limit]
    labeled_ids = {row["candidate_id"] for row in positives + negatives}
    holdout_limit = max(0, sample_size - len(positives) - len(negatives))
    holdouts = _holdout_examples(candidates, labeled_ids, snapshot_hash, holdout_limit)
    rows = positives + negatives + holdouts
    _assign_splits(rows)
    metrics = evaluate_records(rows, passages)
    metrics["passage_level_evaluation"] = {
        "passages": len(passage_evaluation_rows),
        "structured_output_compliance": None,
        "entity_precision": None, "entity_recall": None,
        "relationship_precision": None, "relationship_recall": None,
        "exact_evidence_validity": None, "endpoint_identity_accuracy": None,
        "negation_modality_accuracy": None, "event_extraction_correctness": None,
        "label_status": "awaiting_qualified_passage_annotation",
        "interpretation": "inventory coverage only; no independent precision/recall claim",
    }
    coverage_matrix = _coverage_matrix(rows, passages)
    source_hash = _snapshot_hash(CORPUS_PATH)
    report = {
        "version": "semantic-evaluation-v2",
        "status": "provisional_unadjudicated",
        "sample_size_requested": sample_size,
        "sample_size_created": len(rows),
        "candidate_snapshot_sha256": snapshot_hash,
        "source_corpus_sha256": source_hash,
        "candidate_count_current_snapshot": len(candidates),
        "gold_set_path": str(GOLD_PATH.relative_to(ROOT)),
        "passage_evaluation_set_path": str(PASSAGE_SET_PATH.relative_to(ROOT)),
        "passage_evaluation_set_size": len(passage_evaluation_rows),
        "passage_evaluation_independent": False,
        "passage_inventory_status": "provisional_source_linked_not_gold",
        "human_reviewed": False,
        "qualified_reviewed": False,
        "independent": False,
        "metrics": metrics,
        "coverage_matrix": coverage_matrix,
        "limitations": [
            "Provisional positives come from the deterministic source-inspection review ledger.",
            "Preliminary negatives come from assistant excerpt triage and are not qualified labels.",
            "The holdout is intentionally unlabeled; qualified precision/recall/F1 remain null.",
            "Evidence validity is an automated locator/hash check, not theological entailment.",
            "Passage-level inventories are complete only for currently observed source-linked artifacts; qualified annotation is required to establish exhaustive expected entities and relationships and to measure recall.",
        ],
    }
    write_jsonl(GOLD_PATH, rows)
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
