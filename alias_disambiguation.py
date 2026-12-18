"""Targeted contextual disambiguation and unknown-entity registry generation.

This module operates on persisted unresolved mention IDs and their source
passages.  It never substitutes one alias globally: a rule must have a strong
contextual signal and no opposing signal, otherwise the mention remains in the
review queue.
"""
from __future__ import annotations

import json
import re
import time
from collections import Counter, defaultdict
from pathlib import Path

from registry_expansion import (REGISTRY_FILES, _file_fingerprint, _iter_jsonl,
                                canonical_key, normalize_match_surface, sha,
                                write_json, write_jsonl)


ROOT = Path(__file__).resolve().parent
GRAPH_REVIEW = ROOT / "graph" / "review"
REPORTS = ROOT / "reports"


RULES = {
    "absolute truth": {
        "candidates": {
            "entity:vedabase:concept/brahman": {
                "strong": [
                    r"\bimpersonal(?:ity)?\b", r"\bBrahman(?: realization| feature| effulgence)?\b",
                    r"\bBrahman(?: is|,| and)\b", r"\bmerging into Brahman\b",
                ],
                "opposing": [r"Supreme Personality of Godhead", r"\bBhagav(?:ān|an)\b", r"\bParamātmā\b"],
            },
            "entity:vedabase:concept/absolute-truth": {
                "strong": [
                    r"Supreme Personality of Godhead", r"\bBhagav(?:ān|an)\b", r"\bParamātmā\b",
                    r"personal form", r"three (?:principal )?features", r"ocean of personality",
                ],
                "opposing": [],
            },
        },
        "minimum_score": 1,
    },
    "meditation": {
        "candidates": {
            "entity:vedabase:practice/meditation": {
                "strong": [
                    r"\bdhyāna\b", r"\bmeditat(?:e|es|ed|ing|ion) on\b", r"\bin meditation\b",
                    r"\bmeditative\b", r"mind (?:fixed|concentrated)", r"\bāsana\b", r"\bbreath(?:ing)?\b",
                    r"\bsamādhi\b", r"\bconcentration\b",
                ],
                "opposing": [],
            },
            "entity:vedabase:concept/yoga": {
                "strong": [
                    r"\b(?:bhakti|karma|jñāna|aṣṭāṅga|haṭha|mystic)\s*-?yoga\b",
                    r"\byoga system\b", r"\bpath of yoga\b", r"discipline of yoga", r"union with",
                ],
                "opposing": [],
            },
        },
        "minimum_score": 1,
    },
    "renunciation": {
        "candidates": {
            "entity:vedabase:practice/renunciation": {
                "strong": [
                    r"\bsannyāsa\b", r"\bsannyasa\b", r"renounced order", r"accept(?:s|ing)? renunciation",
                    r"take(?:s|ing)? renunciation", r"path of renunciation", r"practice of renunciation",
                ],
                "opposing": [],
            },
            "entity:vedabase:concept/renunciation": {
                "strong": [
                    r"knowledge and renunciation", r"jñāna.{0,30}renunciation", r"vairāgya.{0,30}renunciation",
                    r"qualities?.{0,30}renunciation", r"opulences?.{0,30}renunciation", r"renunciation based on",
                ],
                "opposing": [],
            },
        },
        "minimum_score": 1,
    },
    "kuruksetra": {
        "candidates": {
            "entity:vedabase:event/battle-of-kuruksetra": {
                "strong": [
                    r"Battle of Kurukṣetra", r"battlefield", r"\bbattle\b", r"\bwar\b", r"\barm(?:y|ies)\b",
                    r"\bfight(?:ing)?\b", r"\bchariot\b",
                ],
                "opposing": [],
            },
            "entity:vedabase:place/kuruksetra": {
                "strong": [
                    r"solar eclipse", r"pilgrimage", r"place of", r"land of", r"came to Kurukṣetra",
                    r"went to Kurukṣetra", r"at Kurukṣetra", r"in Kurukṣetra", r"field of Kurukṣetra",
                ],
                "opposing": [r"Battle of Kurukṣetra", r"battlefield"],
            },
        },
        "minimum_score": 1,
    },
}


def _load_target_passages(mentions: list[dict]) -> dict[str, dict]:
    wanted = {row["passage_id"] for row in mentions}
    passages = {}
    for row in _iter_jsonl(ROOT / "corpus" / "passages.jsonl"):
        if row.get("id") in wanted:
            passages[row["id"]] = row
    return passages


def _context(passage: dict, mention: dict, radius: int = 280) -> tuple[str, list[int]]:
    content = passage.get("content", "")
    start, end = mention.get("span", [-1, -1])
    left = max(0, start - radius)
    right = min(len(content), end + radius)
    return content[left:right], [left, right]


def _resolve_one(mention: dict, passage: dict) -> dict | None:
    alias = mention.get("normalized", "")
    rule = RULES.get(alias)
    if rule is None:
        return None
    context, context_span = _context(passage, mention)
    scores: dict[str, int] = {}
    matched: dict[str, list[str]] = {}
    opposing_matches: dict[str, list[str]] = {}
    for candidate_id, definition in rule["candidates"].items():
        hits = []
        for expression in definition.get("strong", []):
            if re.search(expression, context, re.IGNORECASE):
                hits.append(expression)
        opposing = [expression for expression in definition.get("opposing", [])
                    if re.search(expression, context, re.IGNORECASE)]
        scores[candidate_id] = len(hits) - len(opposing)
        matched[candidate_id] = hits
        opposing_matches[candidate_id] = opposing
    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    if not ranked or ranked[0][1] < rule.get("minimum_score", 1):
        return None
    top_score = ranked[0][1]
    tied = [candidate_id for candidate_id, score in ranked if score == top_score]
    if len(tied) != 1:
        return None
    candidate_id = tied[0]
    # An explicit opposing feature is a hard abstention.  This prevents a
    # generic strong token (for example “Brahman”) from overriding a passage
    # that explicitly discusses Bhagavān/Paramātmā, and keeps place/event
    # conflicts unresolved when both frames are present.
    if opposing_matches.get(candidate_id):
        return None
    # For the two deliberately broad theological concepts, one weak mention is
    # not enough.  Require a named feature or explicit contextual phrase.
    if alias == "absolute truth" and not matched[candidate_id]:
        return None
    quote_start, quote_end = mention.get("span", [-1, -1])
    evidence = {
        "passage_id": passage.get("id"), "source_url": passage.get("url"),
        "section_type": passage.get("section_type"), "text_sha256": passage.get("text_sha256"),
        "span": [quote_start, quote_end], "quote": passage.get("content", "")[quote_start:quote_end],
        "context_span": context_span, "context_quote": context,
    }
    return {
        **mention,
        "entity_id": candidate_id,
        "resolution": "contextual_rule_v1",
        "resolution_rule": f"{alias}:{candidate_id.rsplit('/', 1)[-1]}",
        "resolution_evidence": {"matched_patterns": matched[candidate_id],
                                 "opposing_patterns": opposing_matches[candidate_id],
                                 "scores": scores, "evidence": evidence},
        "status": "resolved",
    }


def _write_alias_conflicts(mentions: list[dict]) -> list[dict]:
    grouped: dict[str, dict] = {}
    for row in mentions:
        alias = row.get("normalized")
        bucket = grouped.setdefault(alias, {"alias": alias, "normalized_alias": normalize_match_surface(alias),
                                            "candidate_entity_ids": sorted(row.get("candidate_entity_ids", [])),
                                            "mention_count": 0, "passage_count": set(), "resolved_count": 0,
                                            "unresolved_count": 0})
        bucket["mention_count"] += 1
        bucket["passage_count"].add(row.get("passage_id"))
        bucket["resolved_count"] += int(row.get("status") == "resolved")
        bucket["unresolved_count"] += int(row.get("status") != "resolved")
    result = []
    for row in grouped.values():
        row["passage_count"] = len(row["passage_count"])
        row["resolution_policy"] = "contextual_only; retain mixed or weak evidence unresolved"
        result.append(row)
    return sorted(result, key=lambda row: row["alias"])


def _generate_unknown_artifacts() -> dict:
    """Materialize corpus-backed unknown candidates from persisted discovery evidence."""
    accepted_ids = {row.get("id") for row in _iter_jsonl(REGISTRY_FILES["accepted"])}
    semantic = [row for row in _iter_jsonl(REGISTRY_FILES["semantic"])
                if row.get("id") not in accepted_ids and row.get("supporting_source_mentions")]
    candidate_entities = []
    candidate_aliases = []
    unknown_ids = set()
    for row in semantic:
        candidate_id = row.get("id")
        unknown_ids.add(candidate_id)
        entity = {"id": candidate_id, "canonical_name": row.get("canonical_name"),
                  "type": row.get("type"), "aliases": row.get("aliases", []),
                  "discovery_methods": row.get("discovery_methods", []),
                  "supporting_source_mentions": row.get("supporting_source_mentions", []),
                  "verification_status": row.get("verification_status"),
                  "candidate_state": "unknown_candidate", "source_registry": "registry/semantic_candidates.jsonl"}
        candidate_entities.append(entity)
        for alias in row.get("aliases", []):
            candidate_aliases.append({"id": "candidate-alias:" + sha(candidate_id + ":" + alias)[:24],
                                      "candidate_id": candidate_id, "alias": alias,
                                      "normalized_alias": normalize_match_surface(alias),
                                      "source_mentions": [e.get("passage_id") for e in row.get("supporting_source_mentions", [])]})
    unknown_mentions = []
    for evidence in _iter_jsonl(REGISTRY_FILES["evidence"]):
        if evidence.get("candidate_id") in unknown_ids:
            unknown_mentions.append({"id": "unknown-mention:" + sha(evidence.get("id", ""))[:24],
                                     "candidate_id": evidence.get("candidate_id"),
                                     "passage_id": evidence.get("passage_id"),
                                     "source_url": evidence.get("source_url"),
                                     "section_type": evidence.get("section_type"),
                                     "span": evidence.get("span"), "quote": evidence.get("quote"),
                                     "text_sha256": evidence.get("text_sha256"),
                                     "discovery_method": "persisted_registry_evidence"})
    write_jsonl(ROOT / "registry" / "candidate_entities.jsonl", candidate_entities)
    write_jsonl(ROOT / "registry" / "candidate_aliases.jsonl", candidate_aliases)
    write_jsonl(GRAPH_REVIEW / "unknown_mentions.jsonl", unknown_mentions)
    return {"candidate_entities": len(candidate_entities), "candidate_aliases": len(candidate_aliases),
            "unknown_mentions": len(unknown_mentions), "unknown_entity_ids": len(unknown_ids)}


def _evaluate_disambiguation(resolved: list[dict], unresolved: list[dict], passages: dict[str, dict],
                             source_mentions: list[dict]) -> dict:
    """Validate resolution records without claiming theological correctness.

    This gate checks that every resolution points to one of the candidates and
    that its stored source span, quote, context and text hash are reproducible.
    A scholarly correctness label is intentionally left null until a reviewer
    adjudicates a representative sample.
    """
    evidence_valid = 0
    candidate_valid = 0
    evidence_failures = []
    for row in resolved:
        passage = passages.get(row.get("passage_id"))
        evidence = row.get("resolution_evidence", {}).get("evidence", {})
        span = evidence.get("span", [])
        valid = bool(passage and len(span) == 2 and 0 <= span[0] <= span[1] <= len(passage.get("content", "")) and
                     passage["content"][span[0]:span[1]] == evidence.get("quote") and
                     passage.get("text_sha256") == evidence.get("text_sha256"))
        context_span = evidence.get("context_span", [])
        context_valid = bool(passage and len(context_span) == 2 and 0 <= context_span[0] <= context_span[1] <=
                             len(passage.get("content", "")) and
                             passage["content"][context_span[0]:context_span[1]] == evidence.get("context_quote"))
        candidate_valid_row = row.get("entity_id") in set(row.get("candidate_entity_ids", []))
        candidate_valid += int(candidate_valid_row)
        if valid and context_valid:
            evidence_valid += 1
        elif len(evidence_failures) < 20:
            evidence_failures.append({"mention_id": row.get("id"), "evidence_valid": valid,
                                      "context_valid": context_valid})
    current_alias_counts = dict(Counter(row.get("normalized") for row in source_mentions))
    return {
        "source_mentions": len(source_mentions),
        "resolved_mentions": len(resolved),
        "remaining_unresolved_mentions": len(unresolved),
        "resolved_by_alias": dict(Counter(row.get("normalized") for row in resolved)),
        "unresolved_by_alias": dict(Counter(row.get("normalized") for row in unresolved)),
        "resolution_rule_counts": dict(Counter(row.get("resolution_rule") for row in resolved)),
        "resolution_evidence_records": len(resolved),
        "resolution_evidence_valid": evidence_valid,
        "resolution_evidence_invalid": len(resolved) - evidence_valid,
        "candidate_id_valid": candidate_valid,
        "candidate_id_invalid": len(resolved) - candidate_valid,
        "automated_integrity_failures": len(evidence_failures),
        "evidence_failure_samples": evidence_failures,
        "semantic_correctness_reviewed": False,
        "incorrect_resolutions_detected": None,
        "user_reported_snapshot": {
            "unresolved_mentions": 3255,
            "affected_passages": 2386,
            "affected_books": 17,
            "alias_counts": {"absolute truth": 1561, "meditation": 851,
                             "renunciation": 508, "kuruksetra": 335},
            "note": "Earlier snapshot supplied in execution directive; current cache lineage is reported separately."
        },
        "current_cache_snapshot": {"alias_counts": current_alias_counts},
        "status": "integrity_validated_semantic_review_pending",
        "limitations": [
            "Automated span and candidate checks do not establish theological correctness.",
            "Incorrect resolution count remains null until an adjudicated evaluation set is reviewed."
        ],
    }


def run_disambiguation() -> dict:
    started = time.perf_counter()
    cache_source = ROOT / "cache" / "extraction" / "entity_mentions.jsonl"
    if cache_source.exists():
        source_path = cache_source
        source_mentions = [mention for record in _iter_jsonl(source_path)
                           for mention in record.get("unresolved", [])]
    else:
        source_path = GRAPH_REVIEW / "unresolved_mentions.jsonl"
        source_mentions = list(_iter_jsonl(source_path))
    passages = _load_target_passages(source_mentions)
    resolved = []
    unresolved = []
    by_alias = Counter()
    rule_counts = Counter()
    for mention in source_mentions:
        passage = passages.get(mention.get("passage_id"))
        updated = _resolve_one(mention, passage) if passage else None
        if updated:
            resolved.append(updated)
            by_alias[mention.get("normalized")] += 1
            rule_counts[updated["resolution_rule"]] += 1
        else:
            unresolved.append({**mention, "resolution": "contextual_rule_v1_abstained",
                               "resolution_reason": "weak_or_mixed_context" if passage else "passage_missing"})
    write_jsonl(GRAPH_REVIEW / "disambiguated_mentions.jsonl", resolved)
    write_jsonl(GRAPH_REVIEW / "remaining_unresolved_mentions.jsonl", unresolved)
    conflicts = _write_alias_conflicts(resolved + unresolved)
    write_jsonl(GRAPH_REVIEW / "alias_conflicts.jsonl", conflicts)
    discovery = _generate_unknown_artifacts()
    evaluation = _evaluate_disambiguation(resolved, unresolved, passages, source_mentions)
    rules_report = {"version": "contextual-alias-rules-v1.1-opposing-abstention", "rules": RULES,
                    "policy": "Only a unique strong contextual winner is resolved; ties and weak contexts abstain."}
    write_json(REPORTS / "disambiguation_rules.json", rules_report)
    report = {"source_path": str(source_path.relative_to(ROOT)), "source_mentions": len(source_mentions), "target_passages": len(passages),
              "source_books": len({row.get("passage_id", "").split(":")[2] for row in source_mentions}),
              "source_alias_counts": dict(Counter(row.get("normalized") for row in source_mentions)),
              "resolved_mentions": len(resolved), "remaining_unresolved_mentions": len(unresolved),
              "resolved_by_alias": dict(by_alias), "rule_counts": dict(rule_counts),
              "alias_conflict_count": len(conflicts), "unknown_discovery": discovery,
              "processing_seconds": round(time.perf_counter() - started, 3),
              "cache_utilization": "targeted_persisted_unresolved_ids_and_registry_evidence; no corpus rescan",
              "status": "targeted_disambiguation_complete",
              "limitations": ["Rules are deterministic engineering rules, not scholarly validation.",
                              "Mentions with mixed or insufficient context remain unresolved."]}
    write_json(REPORTS / "entity_discovery_report.json", report)
    write_json(REPORTS / "disambiguation_evaluation.json", evaluation)
    write_json(GRAPH_REVIEW / "disambiguation_checkpoint.json", {
        "checkpoint_version": "contextual-disambiguation-v1",
        "source_path": str(source_path.relative_to(ROOT)),
        "source_fingerprint": _file_fingerprint(source_path),
        "accepted_registry_fingerprint": _file_fingerprint(REGISTRY_FILES["accepted"]),
        "rules_fingerprint": _file_fingerprint(REPORTS / "disambiguation_rules.json"),
        "outputs": {
            "resolved": _file_fingerprint(GRAPH_REVIEW / "disambiguated_mentions.jsonl"),
            "remaining_unresolved": _file_fingerprint(GRAPH_REVIEW / "remaining_unresolved_mentions.jsonl"),
            "alias_conflicts": _file_fingerprint(GRAPH_REVIEW / "alias_conflicts.jsonl"),
            "unknown_mentions": _file_fingerprint(GRAPH_REVIEW / "unknown_mentions.jsonl"),
        },
        "counts": {"source_mentions": len(source_mentions), "resolved_mentions": len(resolved),
                   "remaining_unresolved_mentions": len(unresolved), "target_passages": len(passages)},
        "status": "complete_targeted_no_corpus_rescan",
    })
    return report


if __name__ == "__main__":
    print(json.dumps(run_disambiguation(), ensure_ascii=True))
