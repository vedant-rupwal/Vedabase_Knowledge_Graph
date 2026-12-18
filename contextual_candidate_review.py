"""Deterministic contextual review queue for high-value registry candidates.

This module is deliberately a review-stage operation.  It consumes the
classified candidate registry and the deduplicated evidence ledger; it does
not scan the corpus, change candidate classifications, or promote anything.
The rules use persisted evidence context (section type, discovery method,
source breadth, aliases, and upstream provenance) to surface identity/type
risks before a human or local model review.  Exact source spans are copied
through unchanged and checked against ``evidence_normalized.jsonl``.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
import unicodedata
from collections import Counter
from pathlib import Path

from registry_expansion import (REGISTRY_FILES, _file_fingerprint, _iter_jsonl,
                                refresh_registry_manifest, write_json, write_jsonl)


ROOT = Path(__file__).resolve().parent
INPUT_PATH = REGISTRY_FILES["classified"]
EVIDENCE_PATH = REGISTRY_FILES["evidence_normalized"]
ACCEPTED_PATH = REGISTRY_FILES["accepted"]
APPROVALS_PATH = REGISTRY_FILES["promotion_approvals"]
OUTPUT_PATH = REGISTRY_FILES["contextual_reviews"]
REPORT_PATH = ROOT / "reports" / "contextual_candidate_review.json"
CHECKPOINT_PATH = ROOT / "registry" / "contextual_candidate_review_checkpoint.json"
RULE_VERSION = "deterministic-contextual-candidate-review-v1"
DEFAULT_BATCH_SIZE = 50


def _sha(value: str | bytes) -> str:
    if isinstance(value, str):
        value = value.encode("utf-8")
    return hashlib.sha256(value).hexdigest()


def _normalize(value: str | None) -> str:
    value = unicodedata.normalize("NFKD", value or "").casefold()
    value = "".join(char for char in value if not unicodedata.combining(char))
    return "".join(char for char in value if char.isalnum())


# These are audit rules, not accepted-graph assertions.  They are keyed by
# normalized corpus/upstream labels so future candidate IDs can be reviewed in
# the same way without copying upstream theological claims.
RISK_RULES = {
    "goloka": {
        "proposed_entity_type": "Place",
        "alternative_interpretations": ["PhilosophicalConcept", "SacredRealm", "Personality"],
        "identity_conflicts": ["Upstream Viśvarūpa candidate is typed Personality; corpus mentions are place/realm terminology and require source review."],
        "classification_rationale": [
            "Corpus evidence is concentrated in explicit-definition purport spans.",
            "A proper-personality interpretation is not established by the persisted mention spans alone.",
        ],
        "rule": "goloka_realm_vs_personality",
    },
    "vedamtas": {
        "proposed_entity_type": "PhilosophicalConcept",
        "alternative_interpretations": ["Term", "Lineage", "Work"],
        "identity_conflicts": ["The upstream Vedāṃtas candidate is typed Lineage, while corpus spans use Vedānta as a term/concept; the spelling and identity must not be collapsed automatically."],
        "classification_rationale": [
            "The upstream alias registry supplies a Lineage candidate, but it does not supply corpus-independent authority for that identity.",
            "Corpus evidence must be reviewed for whether each occurrence denotes a school/lineage, a philosophical term, or a work reference.",
        ],
        "rule": "vedantas_lineage_vs_corpus_term",
    },
    "vedanta": {
        "proposed_entity_type": "PhilosophicalConcept",
        "alternative_interpretations": ["Term", "Lineage", "Work"],
        "identity_conflicts": ["Vedānta surface forms are shared by term, concept, work and upstream-lineage candidates."],
        "classification_rationale": [
            "The selected evidence includes multiple section types and candidate identities for the same normalized form.",
            "No global alias merge is permitted without passage-level review.",
        ],
        "rule": "vedanta_contextual_identity",
    },
    "parva": {
        "proposed_entity_type": "Term",
        "alternative_interpretations": ["Personality", "Place", "Work", "Event"],
        "identity_conflicts": ["The upstream candidate is typed Personality, but parva is also a recurring scriptural/section term and appears in compounds."],
        "classification_rationale": [
            "The corpus candidate has broad multi-book coverage but no persisted evidence that uniquely identifies a personality.",
            "Compounds and generic section terminology require contextual separation from named individuals.",
        ],
        "rule": "parva_generic_term_vs_personality",
    },
    "bandhu": {
        "proposed_entity_type": "Term",
        "alternative_interpretations": ["Personality", "Lineage", "RelationshipTerm"],
        "identity_conflicts": ["Bandhu forms occur as Sanskrit lexical forms and as an upstream Personality candidate."],
        "classification_rationale": [
            "Persisted spans include synonym-section and grammatical variants, which are insufficient to establish a unique person identity.",
            "The candidate must remain separate from relationship semantics until passage context is adjudicated.",
        ],
        "rule": "bandhu_lexeme_vs_personality",
    },
    "astaka": {
        "proposed_entity_type": "Term",
        "alternative_interpretations": ["Personality", "Work", "SpiritualPractice", "PhilosophicalConcept"],
        "identity_conflicts": ["Aṣṭaka is represented as a Personality upstream, while corpus evidence also supports a poetic/form term and named works."],
        "classification_rationale": [
            "The same surface form occurs in synonym and purport/translation contexts.",
            "The evidence does not justify treating every Aṣṭaka occurrence as one personality.",
        ],
        "rule": "astaka_form_vs_personality",
    },
    "mitra": {
        "proposed_entity_type": "Unresolved",
        "alternative_interpretations": ["Personality", "Term", "Deity", "RelationshipTerm"],
        "identity_conflicts": ["Mitra is a highly ambiguous surface form with grammatical variants and possible proper-name readings."],
        "classification_rationale": [
            "Persisted evidence contains both synonym/lexical and narrative/commentary contexts.",
            "No global substitution is safe; retain an unresolved identity until local context is reviewed.",
        ],
        "rule": "mitra_contextual_ambiguity",
    },
    "lava": {
        "proposed_entity_type": "Unresolved",
        "alternative_interpretations": ["Personality", "Term", "Place"],
        "identity_conflicts": ["Lava can be a proper name or a lexical surface form; capitalization and nearby narrative context are required."],
        "classification_rationale": [
            "The persisted evidence mixes purport and synonym sections across books.",
            "Frequency and upstream typing are not sufficient to resolve the identity.",
        ],
        "rule": "lava_proper_name_vs_lexeme",
    },
}


def _load_approved_candidate_ids() -> set[str]:
    if not APPROVALS_PATH.exists():
        return set()
    return {row.get("candidate_id") for row in _iter_jsonl(APPROVALS_PATH) if row.get("candidate_id")}


def _load_evidence_index() -> dict[tuple, str]:
    """Index persisted normalized evidence without opening canonical passages."""
    index = {}
    if not EVIDENCE_PATH.exists():
        return index
    for row in _iter_jsonl(EVIDENCE_PATH):
        key = (row.get("candidate_id"), row.get("passage_id"),
               tuple(row.get("span") or []), row.get("quote"), row.get("text_sha256"))
        index[key] = row.get("id")
    return index


def _evidence_rows(candidate: dict, evidence_index: dict[tuple, str]) -> tuple[list[dict], list[dict]]:
    valid = []
    invalid = []
    for mention in candidate.get("supporting_source_mentions") or []:
        copied = dict(mention)
        key = (candidate.get("id"), mention.get("passage_id"),
               tuple(mention.get("span") or []), mention.get("quote"), mention.get("text_sha256"))
        evidence_id = evidence_index.get(key)
        copied["evidence_id"] = evidence_id
        copied["validation_status"] = "valid_persisted_span" if evidence_id else "not_found_in_normalized_ledger"
        (valid if evidence_id else invalid).append(copied)
    return valid, invalid


def _risk_for(candidate: dict) -> dict | None:
    name = _normalize(candidate.get("canonical_name"))
    if name in RISK_RULES:
        return RISK_RULES[name]
    # The upstream spelling Vedāṃtas normalizes to vedamtas.  Keep the
    # near-form audit explicit, but do not turn every Vedānta candidate into a
    # lineage assertion.
    if name.startswith("vedanta") and candidate.get("type") == "Lineage":
        return RISK_RULES["vedamtas"]
    return None


def _context_features(candidate: dict) -> dict:
    mentions = candidate.get("supporting_source_mentions") or []
    return {
        "section_type_counts": dict(Counter(m.get("section_type") for m in mentions)),
        "method_counts": dict(Counter(m.get("method") for m in mentions)),
        "work_ids": sorted({m.get("work_id") for m in mentions if m.get("work_id")}),
        "source_passage_sample": sorted({m.get("passage_id") for m in mentions})[:8],
        "alias_count": candidate.get("alias_count", len(candidate.get("aliases") or [])),
        "book_count": candidate.get("book_count"),
        "distinct_passage_count": candidate.get("distinct_passage_count"),
        "evidence_count": candidate.get("evidence_count"),
        "upstream_provenance_present": bool(candidate.get("upstream_provenance")),
    }


def _review_record(candidate: dict, evidence_index: dict[tuple, str], queue_rank: int) -> dict:
    risk = _risk_for(candidate)
    valid, invalid = _evidence_rows(candidate, evidence_index)
    if risk:
        proposed_type = risk["proposed_entity_type"]
        alternatives = risk["alternative_interpretations"]
        conflicts = risk["identity_conflicts"]
        rationale = risk["classification_rationale"]
        rule = risk["rule"]
    else:
        proposed_type = candidate.get("type") or candidate.get("entity_type")
        alternatives = ["retain_current_type_pending_context_review"]
        conflicts = []
        rationale = [
            "Candidate is selected for a bounded source-backed review batch; no automatic type change is made.",
            "Ranking and frequency are used only for queue selection, not as theological evidence.",
        ]
        rule = "bounded_high_value_candidate_review"
    return {
        "id": "contextual-review:" + _sha(candidate.get("id", ""))[:24],
        "candidate_id": candidate.get("id"),
        "canonical_name": candidate.get("canonical_name"),
        "identity": {
            "candidate_id": candidate.get("id"),
            "canonical_name": candidate.get("canonical_name"),
            "identity_status": "candidate_identity_requires_context_review",
        },
        "original_entity_type": candidate.get("type") or candidate.get("entity_type"),
        "proposed_entity_type": proposed_type,
        "alternative_interpretations": alternatives,
        "aliases": list(candidate.get("aliases") or []),
        "validated_aliases": list(candidate.get("aliases") or []),
        "supporting_evidence": valid,
        "evidence_validation": {
            "method": "persisted_normalized_ledger_key_match",
            "valid_count": len(valid),
            "invalid_count": len(invalid),
            "invalid_records": invalid,
        },
        "identity_conflicts": conflicts,
        "classification_rationale": rationale,
        "context_features": _context_features(candidate),
        "original_classification": candidate.get("classification"),
        "original_promotion_recommendation": candidate.get("promotion_recommendation"),
        "upstream_provenance": candidate.get("upstream_provenance") or [],
        "discovery_methods": candidate.get("discovery_methods") or [],
        "recommendation": "review_required",
        "verification_status": "machine_contextual_review_provisional",
        "review_status": "pending_human_or_local_model_review",
        "human_reviewed": False,
        "context_method": RULE_VERSION,
        "rule_applied": rule,
        "queue_rank": queue_rank,
    }


def _dependencies(batch_size: int) -> dict:
    return {
        "classified_candidates_sha256": _file_fingerprint(INPUT_PATH),
        "evidence_normalized_sha256": _file_fingerprint(EVIDENCE_PATH),
        "accepted_sha256": _file_fingerprint(ACCEPTED_PATH),
        "promotion_approvals_sha256": _file_fingerprint(APPROVALS_PATH),
        "rule_version": RULE_VERSION,
        "batch_size": batch_size,
    }


def _checkpoint_reusable(dependencies: dict) -> bool:
    if not CHECKPOINT_PATH.exists() or not OUTPUT_PATH.exists():
        return False
    try:
        checkpoint = json.loads(CHECKPOINT_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return checkpoint.get("dependencies") == dependencies and checkpoint.get("output_sha256") == _file_fingerprint(OUTPUT_PATH)


def run(batch_size: int = DEFAULT_BATCH_SIZE, force: bool = False) -> dict:
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    started = time.perf_counter()
    dependencies = _dependencies(batch_size)
    if not force and _checkpoint_reusable(dependencies):
        report = json.loads(REPORT_PATH.read_text(encoding="utf-8")) if REPORT_PATH.exists() else {}
        report["status"] = "contextual_review_reused"
        report["runtime_seconds"] = round(time.perf_counter() - started, 3)
        return report

    approved_ids = _load_approved_candidate_ids()
    candidates = []
    for row in _iter_jsonl(INPUT_PATH):
        if not row.get("id") or row.get("id") in approved_ids:
            continue
        if row.get("status") not in (None, "candidate"):
            continue
        if row.get("classification") != "semantic_entity_candidate":
            continue
        if not (row.get("evidence_count") or 0) and not _risk_for(row):
            continue
        candidates.append(row)

    def sort_key(row: dict):
        risk = _risk_for(row)
        eligible = row.get("promotion_recommendation") == "eligible_auto_promotion"
        return (0 if risk else 1, 0 if eligible else 1,
                -(row.get("evidence_count") or 0), -(row.get("book_count") or 0),
                -(row.get("distinct_passage_count") or 0), row.get("id", ""))

    candidates.sort(key=sort_key)
    selected = candidates[:batch_size]
    evidence_index = _load_evidence_index()
    reviews = [_review_record(row, evidence_index, index + 1) for index, row in enumerate(selected)]
    write_jsonl(OUTPUT_PATH, reviews)
    output_sha = _file_fingerprint(OUTPUT_PATH)
    risk_rows = [row for row in reviews if row.get("rule_applied") != "bounded_high_value_candidate_review"]
    report = {
        "version": RULE_VERSION,
        "status": "contextual_review_complete",
        "input_path": str(INPUT_PATH.relative_to(ROOT)),
        "output_path": str(OUTPUT_PATH.relative_to(ROOT)),
        "batch_size": batch_size,
        "selected_candidates": len(reviews),
        "excluded_approved_candidate_ids": len(approved_ids),
        "risk_case_rows": len(risk_rows),
        "risk_case_names": sorted({row.get("canonical_name") for row in risk_rows}),
        "recommendation_counts": dict(Counter(row.get("recommendation") for row in reviews)),
        "original_type_counts": dict(Counter(row.get("original_entity_type") for row in reviews)),
        "proposed_type_counts": dict(Counter(row.get("proposed_entity_type") for row in reviews)),
        "evidence_records_in_review": sum(len(row.get("supporting_evidence") or []) for row in reviews),
        "evidence_validated_by_ledger": sum(row.get("evidence_validation", {}).get("valid_count", 0) for row in reviews),
        "evidence_not_found_in_ledger": sum(row.get("evidence_validation", {}).get("invalid_count", 0) for row in reviews),
        "local_model_evaluation": {
            "attempted": False,
            "method_used": RULE_VERSION,
            "status": "deterministic_contextual_method_only",
            "reason": "No local model is invoked; the queue is intentionally reproducible and review-only.",
        },
        "dependencies": dependencies,
        "output_sha256": output_sha,
        "runtime_seconds": round(time.perf_counter() - started, 3),
        "status_notes": [
            "No candidate classification or accepted registry record was modified.",
            "Upstream provenance is preserved as provenance only; no upstream assertion was imported.",
            "Ranking/frequency selected the bounded queue but did not determine acceptance.",
        ],
    }
    write_json(REPORT_PATH, report)
    write_json(CHECKPOINT_PATH, {
        "checkpoint_version": RULE_VERSION,
        "dependencies": dependencies,
        "selected_candidate_ids": [row.get("candidate_id") for row in reviews],
        "output_sha256": output_sha,
        "counts": {"selected_candidates": len(reviews), "risk_case_rows": len(risk_rows)},
        "status": "complete_review_queue_only",
    })
    refresh_registry_manifest({"operation": "contextual_candidate_review", "result": report})
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    print(json.dumps(run(batch_size=args.batch_size, force=args.force), ensure_ascii=True))
