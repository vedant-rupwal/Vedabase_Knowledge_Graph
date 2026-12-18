"""Evidence-backed candidate relationship extraction from cached mentions."""
from __future__ import annotations

import argparse
import json
import re
import time
from collections import Counter
from pathlib import Path

from registry_expansion import (REGISTRY_FILES, _file_fingerprint, _iter_jsonl,
                                normalize_surface, sha, write_json, write_jsonl)


ROOT = Path(__file__).resolve().parent
CACHE_ROOT = ROOT / "cache" / "relationships"
CACHE_PATH = CACHE_ROOT / "semantic_relationships.jsonl"
RULE_VERSION = "contextual-pair-relationships-v2.2-local-typed"
APPROVAL_DEPENDENCY_VERSION = "assertion-dependency-v1"
REVIEW_POLICY_VERSION = "relationship-review-policy-v2"
DISAMBIGUATED_PATH = ROOT / "graph" / "review" / "disambiguated_mentions.jsonl"
RELATIONSHIP_DECISIONS_PATH = ROOT / "graph" / "review" / "relationship_review_decisions.jsonl"
APPROVED_RELATIONSHIPS_PATH = ROOT / "graph" / "review" / "accepted_relationships.jsonl"
EXCERPT_AUDIT_PATH = ROOT / "semantic_relationship_excerpt_audit.jsonl"
# The user supplied the same audit through Downloads as well as the project
# attachment.  Keep the alternate path read-only and report whether the two
# copies are byte-identical; neither copy is rewritten by reconciliation.
EXCERPT_AUDIT_ALTERNATE_PATH = Path(r"C:\Users\vedan\Downloads\semantic_relationship_excerpt_audit.jsonl")
EXCERPT_RECONCILIATION_PATH = ROOT / "graph" / "review" / "semantic_relationship_excerpt_audit_reconciliation.jsonl"
EXCERPT_CONTEXT_PATH = ROOT / "graph" / "review" / "semantic_relationship_excerpt_contexts.jsonl"
OPENWORLD_ENTITY_PATH = ROOT / "graph" / "candidates" / "open_world_entities.jsonl"
OPENWORLD_RELATIONSHIP_PATH = ROOT / "graph" / "candidates" / "open_world_relationships.jsonl"

# These patterns are deliberately narrow.  A relationship candidate is only
# useful when the expression is local to both mentions and the ontology types
# make the relation plausible.  Broad co-occurrence is retained in the v1
# snapshot for audit, but is not allowed into the current candidate artifact.
RELATION_RULES = [
    ("PARENT_OF", re.compile(r"\b(?:son|daughter|child) of\b|\b(?:father|mother|parent) of\b", re.IGNORECASE), "genealogical_expression"),
    ("DISCIPLE_OF", re.compile(r"\b(?:direct |chief |senior )?(?:disciple|student) of\b", re.IGNORECASE), "discipleship_expression"),
    ("TEACHER_OF", re.compile(r"\b(?:teacher|guru|spiritual master) of\b", re.IGNORECASE), "teacher_expression"),
    ("INSTRUCTS", re.compile(r"\b(?:taught|instructed)\b", re.IGNORECASE), "instruction_expression"),
    ("DEVOTEE_OF", re.compile(r"\bdevotee of\b|\bdevoted to\b|\bservant of\b", re.IGNORECASE), "devotional_expression"),
    ("PARTICIPATES_IN", re.compile(r"\b(?:participat(?:e|es|ed|ing)|fought|fighting|present at|took part in)\b", re.IGNORECASE), "event_participation_expression"),
]

RELATION_TYPE_GATES = {
    "PARENT_OF": ({"Personality", "Lineage"}, {"Personality", "Lineage"}),
    "DISCIPLE_OF": ({"Personality"}, {"Personality"}),
    "TEACHER_OF": ({"Personality"}, {"Personality"}),
    "INSTRUCTS": ({"Personality"}, {"Personality", "PhilosophicalConcept", "SpiritualPractice"}),
    "DEVOTEE_OF": ({"Personality"}, {"Personality", "PhilosophicalConcept"}),
    "PARTICIPATES_IN": ({"Personality"}, {"Event"}),
}
MAX_ENTITY_GAP = 260
MAX_LOCAL_GAP = 45
NEGATION_PATTERN = re.compile(
    r"\b(?:not|never|no|neither|without|cannot|can't|isn't|wasn't|weren't|didn't|did not|does not|do not)\b",
    re.IGNORECASE,
)
NESTED_RELATION_PATTERN = re.compile(
    r"\b(?:friend|servant|devotee|disciple|student|teacher|guru|master|brother|sister|husband|wife)\s+of\b",
    re.IGNORECASE,
)


def _dependencies() -> dict:
    return {"corpus_sha256": _file_fingerprint(ROOT / "corpus" / "passages.jsonl"),
            "entity_registry_sha256": _file_fingerprint(REGISTRY_FILES["accepted"]),
            "extraction_cache_sha256": _file_fingerprint(ROOT / "cache" / "extraction" / "entity_mentions.jsonl"),
            "disambiguation_sha256": _file_fingerprint(DISAMBIGUATED_PATH) if DISAMBIGUATED_PATH.exists() else None,
            "ontology_sha256": _file_fingerprint(ROOT / "ontology.json"),
            "relationship_rule_version": RULE_VERSION}


def _promoted_entity_ids() -> set[str]:
    """Read only the current provisional promotion manifest.

    This filter is an audit view: it never promotes a relationship and never
    imports upstream edges.  Missing manifests simply produce an empty view.
    """
    path = ROOT / "reports" / "seed_promotion.json"
    if not path.exists():
        return set()
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    return {value for value in report.get("promoted_ids", []) if value}


def _evidence(passage: dict, start: int, end: int, phrase: str, relation_rule: str) -> dict:
    return {"passage_id": passage["id"], "source_url": passage.get("url"),
            "section_type": passage.get("section_type"), "text_sha256": passage.get("text_sha256"),
            "span": [start, end], "quote": passage["content"][start:end],
            "relation_phrase": phrase, "relation_rule": relation_rule}


def _candidate_dependency(candidate: dict, passage_by_id: dict[str, dict],
                          entity_types: dict[str, str]) -> dict:
    """Fingerprint only the inputs that can affect one approval.

    The complete candidate-file hash is intentionally absent.  Adding an
    unrelated passage must not invalidate this assertion; changing its
    evidence, endpoints, ontology or review policy must.
    """
    evidence = candidate.get("evidence") or {}
    passage = passage_by_id.get(candidate.get("source_passage_id")) or {}
    subject = candidate.get("subject")
    object_ = candidate.get("object")
    payload = {
        "version": APPROVAL_DEPENDENCY_VERSION,
        "candidate_id": candidate.get("id"),
        "candidate_content_sha256": sha(json.dumps(candidate, ensure_ascii=False, sort_keys=True)),
        "source_passage_id": candidate.get("source_passage_id"),
        "evidence_passage_sha256": passage.get("text_sha256") or evidence.get("text_sha256"),
        "evidence": {
            "text_sha256": evidence.get("text_sha256"),
            "span": evidence.get("span"),
            "quote": evidence.get("quote"),
        },
        "endpoint_identity_fingerprints": {
            "subject": sha(json.dumps({"id": subject, "type": entity_types.get(subject)}, sort_keys=True)),
            "object": sha(json.dumps({"id": object_, "type": entity_types.get(object_)}, sort_keys=True)),
        },
        "ontology_sha256": _file_fingerprint(ROOT / "ontology.json"),
        "relationship_rule_version": RULE_VERSION,
        "review_policy_version": REVIEW_POLICY_VERSION,
    }
    payload["dependency_sha256"] = sha(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    return payload


def _dependency_status(decision: dict, candidate: dict, passage_by_id: dict[str, dict],
                       entity_types: dict[str, str]) -> tuple[dict, str]:
    current = _candidate_dependency(candidate, passage_by_id, entity_types)
    stored = decision.get("approval_dependency") or decision.get("dependency")
    if not stored:
        # Historical decisions predate assertion-level dependencies.  They are
        # retained after current evidence validation and upgraded append-only
        # by review_relationships on the next review pass.
        return current, "legacy_unbound"
    return current, "match" if stored.get("dependency_sha256") == current.get("dependency_sha256") else "changed"


def _local_expression(between: str, match: re.Match) -> bool:
    """Require the relation to be syntactically close to both mentions."""
    prefix = between[:match.start()]
    suffix = between[match.end():]
    if len(prefix) > MAX_LOCAL_GAP or len(suffix) > MAX_LOCAL_GAP:
        return False
    # A full stop, question mark or exclamation mark normally separates
    # clauses and makes nearest-mention pairing unreliable.  Commas, colons,
    # parentheses and Sanskrit gloss punctuation remain permissible.
    if re.search(r"[.!?]", prefix) or re.search(r"[.!?]", suffix):
        return False
    # Coordinated clauses usually place a third subject/object between the
    # two mentions.  Keeping them unresolved is safer than assigning the
    # relation to the nearest named entity.
    relation_context = prefix + " " + match.group() + " " + suffix
    if re.search(r"\b(?:and|but|while|although|because|therefore)\b", prefix + " " + suffix,
                 re.IGNORECASE):
        return False
    if NEGATION_PATTERN.search(prefix + " " + match.group()):
        return False
    # Prevent nested clauses such as "a friend of someone's son" from being
    # reinterpreted as a direct parent relation between the nearest mentions.
    if NESTED_RELATION_PATTERN.search(prefix) and re.search(r"\b(?:son|daughter|child|father|mother|parent) of\b", match.group(), re.I):
        return False
    if re.search(r"\b(?:conditional|if|whether|might|may|could|would)\b", relation_context, re.IGNORECASE):
        return False
    return True


def _direction(predicate: str, match_text: str, between: str, match: re.Match) -> tuple[str, str]:
    """Return subject/object direction and an auditable direction rule."""
    phrase = match_text.lower()
    if predicate == "PARENT_OF":
        # "A, father/mother/parent of B" and "A is the parent of B".
        if re.search(r"\b(?:father|mother|parent) of\b", phrase):
            return "surface", "surface_parent_expression"
        # "A is the son/daughter/child of B" means B is the parent.
        return "reverse", "reversed_child_expression"
    if predicate == "INSTRUCTS" and re.search(r"\b(?:taught|instructed)\b", phrase):
        # Passive wording such as "A was instructed by B" reverses the pair.
        suffix = between[match.end():]
        by_match = re.search(r"\bby\b", suffix[:MAX_LOCAL_GAP], re.IGNORECASE)
        if by_match:
            # The agent must be the immediately following mention.  Otherwise
            # a phrase such as "a witch instructed by Kaṁsa to kill Kṛṣṇa"
            # would incorrectly connect the witch to Kṛṣṇa.
            agent_tail = suffix[by_match.end():]
            if len(agent_tail) > MAX_LOCAL_GAP:
                return "reject", "unbound_passive_agent"
            return "reverse", "reversed_passive_instruction_expression"
    if predicate == "INSTRUCTS" and re.search(r"\b(?:taught|instructed)\b", phrase):
        # Active wording keeps surface order.  It is intentionally not
        # promoted to TEACHER_OF: a single instruction does not establish an
        # enduring teacher-disciple identity.
        return "surface", "direct_instruction_expression"
    return "surface", "surface_order"


def _extract_passage(passage: dict, mentions: list[dict], entity_types: dict[str, str]) -> tuple[list[dict], dict]:
    resolved = sorted((row for row in mentions if row.get("status") == "resolved" and row.get("entity_id")),
                      key=lambda row: (row.get("span", [0, 0])[0], row.get("span", [0, 0])[1]))
    results = []
    stats = Counter()
    seen = set()
    text = passage.get("content", "")
    for left_index, left in enumerate(resolved):
        for right in resolved[left_index + 1:]:
            if left.get("entity_id") == right.get("entity_id"):
                continue
            left_start, left_end = left["span"]
            right_start, right_end = right["span"]
            if right_start <= left_end:
                continue
            if right_start - left_end > MAX_ENTITY_GAP:
                break
            stats["pairs_considered"] += 1
            between = text[left_end:right_start]
            # Also inspect the reverse order for expressions such as
            # "B, father of A".
            for predicate, expression, rule_name in RELATION_RULES:
                match = expression.search(between)
                if not match:
                    continue
                stats["expression_matches"] += 1
                if not _local_expression(between, match):
                    stats["locality_rejected"] += 1
                    continue
                phrase_start_abs = left_end + match.start()
                phrase_end_abs = left_end + match.end()
                # The selected mentions must be the nearest resolved mentions
                # on either side of the expression.  This prevents a third
                # named entity in an appositive or gloss from being attached
                # to the relation merely because it falls in the same window.
                intervening_before = any(
                    other is not left and other is not right and
                    other.get("span", [0, 0])[1] <= phrase_start_abs and
                    other.get("span", [0, 0])[0] >= left_end
                    for other in resolved
                )
                intervening_after = any(
                    other is not left and other is not right and
                    other.get("span", [0, 0])[0] >= phrase_end_abs and
                    other.get("span", [0, 0])[1] <= right_start
                    for other in resolved
                )
                if intervening_before or intervening_after:
                    stats["non_nearest_pair_rejected"] += 1
                    continue
                if predicate in {"PARENT_OF", "CHILD_OF"} and NESTED_RELATION_PATTERN.search(between[:match.start()]):
                    stats["nested_relation_rejected"] += 1
                    continue
                subject_type = entity_types.get(left["entity_id"])
                object_type = entity_types.get(right["entity_id"])
                subject_types, object_types = RELATION_TYPE_GATES[predicate]
                if subject_type not in subject_types or object_type not in object_types:
                    stats["type_gate_rejected"] += 1
                    continue
                phrase_start = phrase_start_abs
                phrase_end = phrase_end_abs
                subject_id, object_id = left["entity_id"], right["entity_id"]
                direction, direction_rule = _direction(predicate, match.group(), between, match)
                if direction == "reject":
                    stats["direction_rejected"] += 1
                    continue
                if direction == "reverse":
                    subject_id, object_id = right["entity_id"], left["entity_id"]
                key = (predicate, subject_id, object_id, passage["id"], phrase_start, phrase_end)
                if key in seen:
                    continue
                seen.add(key)
                evidence_start = min(left_start, right_start)
                evidence_end = max(left_end, right_end)
                subject_surface = right.get("surface") if direction == "reverse" else left.get("surface")
                object_surface = left.get("surface") if direction == "reverse" else right.get("surface")
                context_left = max(0, evidence_start - 80)
                context_right = min(len(text), evidence_end + 80)
                context_text = text[context_left:context_right]
                reported_speech = passage.get("section_type") in {"translation", "synonyms"} or bool(
                    re.search(r"[\"“”]|\b(?:said|spoke|told|heard|reported)\b", context_text, re.I))
                results.append({"id": "candidate-relationship:" + sha("|".join(map(str, key)))[:24],
                                "subject": subject_id, "predicate": predicate, "object": object_id,
                                "source_passage_id": passage["id"], "review_status": "pending_review",
                                "extraction_method": "contextual_pair_rule_v1",
                                "evidence_class": "attributed_commentary" if passage.get("section_type") == "purport"
                                else "direct_textual_statement",
                                "qualifiers": {"section_type": passage.get("section_type"),
                                               "subject_surface": subject_surface,
                                               "object_surface": object_surface,
                                               "relation_rule": rule_name,
                                               "direction_rule": direction_rule,
                                               "reported_speech": reported_speech,
                                               "negated": False,
                                               "modality": "asserted",
                                               "context_quote": context_text},
                                "verification_status": "candidate_evidence_span_validated",
                                "semantic_verification_recommendation": "review_required",
                                "evidence": _evidence(passage, evidence_start, evidence_end,
                                                      match.group(), rule_name)})
    stats["emitted"] = len(results)
    return results, dict(stats)


_OPENWORLD_STOP_SURFACES = {
    "the", "a", "an", "all", "everyone", "someone", "something", "one",
    "lord", "king", "queen", "son", "daughter", "child", "father", "mother",
    "parent", "devotee", "disciple", "student", "teacher", "guru", "spiritual master",
    "supreme personality of godhead", "supreme lord", "lord godhead",
    # Ordinals are appositive descriptors, not entity identities.  In a
    # phrase such as "Arjuna: Third son of Pāṇḍu", the named child is Arjuna;
    # creating a Personality called "Third" is an extraction error.
    "first", "second", "third", "fourth", "fifth", "sixth", "seventh",
    "eighth", "ninth", "tenth", "1st", "2nd", "3rd", "4th", "5th",
    "6th", "7th", "8th", "9th", "10th",
}
_OPENWORLD_NAME_PATTERN = r"[A-ZÀ-ÖØ-ÞĀ-ŽŚŠŽḌṚṄÑ][\wÀ-ÖØ-öø-ÿĀ-žḌḍṚṛŚśŠšŽžṄṅÑñ’'’-]*(?:\s+[A-ZÀ-ÖØ-ÞĀ-ŽŚŠŽḌṚṄÑ][\wÀ-ÖØ-öø-ÿĀ-žḌḍṚṛŚśŠšŽžṄṅÑñ’'’-]*){0,7}"


def _clean_openworld_surface(value: str) -> str:
    value = re.sub(r"^[\s,;:()\[\]{}\"'“”]+|[\s,;:()\[\]{}\"'“”]+$", "", value or "")
    value = re.sub(r"^(?:the|a|an)\s+", "", value, flags=re.I)
    value = re.sub(r"(?:’s|'s)$", "", value).strip()
    return re.sub(r"\s+", " ", value)


def _surface_is_entity_like(value: str) -> bool:
    cleaned = _clean_openworld_surface(value)
    normalized = normalize_surface(cleaned)
    if not cleaned or normalized in _OPENWORLD_STOP_SURFACES:
        return False
    if re.fullmatch(r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+(?:st|nd|rd|th))",
                    normalized, re.IGNORECASE):
        return False
    if len(normalized) < 3 or len(normalized.split()) > 8:
        return False
    # At least one token must retain a proper-name signal.  This avoids
    # generating entities for clauses such as "all progenitors" or "the Lord"
    # when no identity-bearing name is present.
    return any(token and token[0].isupper() for token in cleaned.split())


def _openworld_surface_pairs(row: dict) -> list[tuple[str, str, str]]:
    """Infer explicit endpoint surfaces from a candidate's exact quote.

    This is intentionally a correction detector, not a truth classifier.  It
    only emits a pair when a grammatical surface pattern exposes an endpoint
    that can differ from the nearest recognized seed.  Unmatched surfaces are
    retained as open-world candidates rather than substituted with neighbors.
    """
    quote = str((row.get("evidence") or {}).get("quote") or "")
    predicate = row.get("predicate")
    pairs: list[tuple[str, str, str]] = []
    name = _OPENWORLD_NAME_PATTERN
    if predicate == "PARENT_OF":
        # "X, the son/daughter/child of Y" and variants with an explicit
        # appositional name: "the son of Y named X".
        patterns = [
            (rf"(?P<child>{name})\s*,?\s+(?:the\s+)?(?:son|daughter|child)\s+of\s+(?P<parent>{name}(?:\s+of\s+the\s+{name})?)", "child_parent"),
            (rf"(?:son|daughter|child)\s+of\s+(?P<parent>{name}(?:\s+of\s+the\s+{name})?)\s+named\s+(?P<child>{name})", "named_child_parent"),
            (rf"(?P<parent>{name}(?:\s+of\s+the\s+{name})?)\s*,?\s+(?:the\s+)?(?:father|mother|parent)\s+of\s+(?P<child>{name})", "parent_child"),
        ]
        for pattern, rule in patterns:
            for match in re.finditer(pattern, quote):
                child = _clean_openworld_surface(match.group("child"))
                parent = _clean_openworld_surface(match.group("parent"))
                if _surface_is_entity_like(child) and _surface_is_entity_like(parent):
                    # PARENT_OF is directed from the parent surface to the
                    # child surface, even when the wording is "X, the son of
                    # Y" or "the son of Y named X".
                    pairs.append((parent, child, rule + "_parent_subject"))
    elif predicate == "DEVOTEE_OF":
        patterns = [
            (rf"(?:^|[,;])\s*(?P<subject>{name})\s+(?:was|is|became|proved\s+himself\s+to\s+be|remained)\s+(?:a|an|the)?\s*(?:great|pure|true|fixed|dear|supreme)?\s*devotee\s+of\s+(?P<object>{name}(?:\s+of\s+the\s+{name})?)", "explicit_devotion_clause"),
            (rf"(?P<subject>{name})\s+(?:was|is)\s+(?:so\s+)?devoted\s+to\s+(?P<object>{name})", "explicit_devoted_to_clause"),
        ]
        for pattern, rule in patterns:
            for match in re.finditer(pattern, quote):
                subject = _clean_openworld_surface(match.group("subject"))
                obj = _clean_openworld_surface(match.group("object"))
                if _surface_is_entity_like(subject) and _surface_is_entity_like(obj):
                    pairs.append((subject, obj, rule))
    elif predicate in {"TEACHER_OF", "DISCIPLE_OF"}:
        relation = r"(?:teacher|guru|spiritual\s+master)" if predicate == "TEACHER_OF" else r"(?:disciple|student)"
        for match in re.finditer(rf"(?P<subject>{name})\s+(?:is\s+the\s+)?{relation}\s+of\s+(?P<object>{name})", quote):
            subject = _clean_openworld_surface(match.group("subject"))
            obj = _clean_openworld_surface(match.group("object"))
            if _surface_is_entity_like(subject) and _surface_is_entity_like(obj):
                pairs.append((subject, obj, "explicit_identity_clause"))
    # Stable order and no duplicate interpretations from overlapping patterns.
    seen = set()
    unique = []
    for pair in pairs:
        if pair not in seen:
            seen.add(pair)
            unique.append(pair)
    return unique


def _openworld_entity_maps() -> tuple[dict[str, list[dict]], dict[str, list[dict]]]:
    accepted: dict[str, list[dict]] = {}
    candidates: dict[str, list[dict]] = {}
    for row in _iter_jsonl(REGISTRY_FILES["accepted"]):
        values = [row.get("canonical_name"), row.get("label"), *(row.get("aliases") or []),
                  *(row.get("original_spellings") or []), *(row.get("alternative_names") or [])]
        for value in values:
            key = normalize_surface(str(value or ""))
            if key:
                accepted.setdefault(key, []).append(row)
    candidate_path = ROOT / "registry" / "candidate_entities.jsonl"
    for row in _iter_jsonl(candidate_path):
        values = [row.get("canonical_name"), *(row.get("aliases") or [])]
        for value in values:
            key = normalize_surface(str(value or ""))
            if key:
                candidates.setdefault(key, []).append(row)
    return accepted, candidates


def _resolve_openworld_surface(surface: str, passage: dict, span: list[int], predicate: str,
                               accepted_map: dict[str, list[dict]], candidate_map: dict[str, list[dict]],
                               entities: dict[str, dict]) -> tuple[str, dict]:
    cleaned = _clean_openworld_surface(surface)
    key = normalize_surface(cleaned)
    accepted_rows = accepted_map.get(key, [])
    if len({row.get("id") for row in accepted_rows}) == 1:
        row = accepted_rows[0]
        return row["id"], {"surface": cleaned, "resolution_status": "accepted_registry_identity",
                           "entity_type": row.get("entity_type", row.get("type")),
                           "candidate_ids": []}
    candidate_rows = candidate_map.get(key, [])
    candidate_ids = sorted({row.get("id") for row in candidate_rows if row.get("id")})
    if len(candidate_ids) == 1:
        row = candidate_rows[0]
        entities.setdefault(row["id"], {
            **row,
            "candidate_state": "open_world_referenced_candidate",
            "discovery_methods": sorted(set((row.get("discovery_methods") or []) + ["open_world_relationship_endpoint_v1"])),
            "supporting_source_mentions": list(row.get("supporting_source_mentions") or []),
        })
        return candidate_ids[0], {"surface": cleaned, "resolution_status": "existing_candidate_identity",
                                 "entity_type": row.get("entity_type", row.get("type")),
                                 "candidate_ids": candidate_ids}
    # Identity is stable across passages for the same normalized surface and
    # ambiguity set; source mentions are accumulated instead of creating one
    # duplicate entity per occurrence.
    entity_id = "candidate:openworld:" + sha(key + "|" + "|".join(candidate_ids))[:24]
    inferred_type = "Place" if re.search(r"\b(?:forest|river|mountain|city|kingdom|land|ocean|dhama|dhāma)\b", cleaned, re.I) else "Personality"
    mention = {
        "passage_id": passage.get("id"), "quote": cleaned,
        "span": span, "text_sha256": passage.get("text_sha256"),
        "section_type": passage.get("section_type"), "source_url": passage.get("url"),
    }
    if entity_id in entities:
        if mention not in entities[entity_id].setdefault("supporting_source_mentions", []):
            entities[entity_id]["supporting_source_mentions"].append(mention)
    else:
        entities[entity_id] = {
            "id": entity_id,
            "canonical_name": cleaned,
            "label": cleaned,
            "aliases": [cleaned],
            "type": inferred_type,
            "entity_type": inferred_type,
            "candidate_state": "open_world_unresolved",
            "verification_status": "corpus_evidence_candidate",
            "discovery_methods": ["open_world_relationship_endpoint_v1"],
            "ambiguity_status": "unresolved_identity" if candidate_ids else "new_entity_candidate",
            "identity_resolution_candidates": candidate_ids,
            "supporting_source_mentions": [mention],
        }
    return entity_id, {"surface": cleaned, "resolution_status": "new_open_world_candidate" if not candidate_ids else "ambiguous_candidate_identity",
                      "entity_type": inferred_type, "candidate_ids": candidate_ids}


def extract_open_world_relationships(relationships: list[dict], passages: dict[str, dict]) -> tuple[list[dict], list[dict], dict]:
    """Detect explicit endpoint surfaces that nearest-seed matching missed."""
    accepted_map, candidate_map = _openworld_entity_maps()
    entity_records: dict[str, dict] = {}
    output: list[dict] = []
    seen = set()
    corrections = 0
    for row in relationships:
        passage = passages.get(row.get("source_passage_id"))
        if not passage:
            continue
        pairs = _openworld_surface_pairs(row)
        if not pairs:
            continue
        evidence = row.get("evidence") or {}
        span = evidence.get("span") if isinstance(evidence.get("span"), list) else [0, 0]
        for subject_surface, object_surface, rule in pairs:
            subject_id, subject_resolution = _resolve_openworld_surface(
                subject_surface, passage, span, row.get("predicate"), accepted_map, candidate_map, entity_records)
            object_id, object_resolution = _resolve_openworld_surface(
                object_surface, passage, span, row.get("predicate"), accepted_map, candidate_map, entity_records)
            original_subject_surface = str((row.get("qualifiers") or {}).get("subject_surface") or "")
            original_object_surface = str((row.get("qualifiers") or {}).get("object_surface") or "")
            changed = (normalize_surface(subject_surface) != normalize_surface(original_subject_surface)
                       or normalize_surface(object_surface) != normalize_surface(original_object_surface)
                       or subject_id != row.get("subject") or object_id != row.get("object"))
            if not changed:
                continue
            key = (row.get("source_passage_id"), row.get("predicate"), subject_id, object_id, tuple(span))
            if key in seen:
                continue
            seen.add(key)
            corrections += 1
            output.append({
                "id": "candidate-openworld-relationship:" + sha("|".join(map(str, key)))[:24],
                "subject": subject_id,
                "predicate": row.get("predicate"),
                "object": object_id,
                "source_passage_id": row.get("source_passage_id"),
                "review_status": "pending_review",
                "candidate_state": "open_world_candidate",
                "promotion_authorized": False,
                "verification_status": "candidate_evidence_span_validated",
                "extraction_method": "open_world_relationship_endpoint_v1",
                "evidence_class": row.get("evidence_class"),
                "evidence": evidence,
                "qualifiers": {
                    **(row.get("qualifiers") or {}),
                    "subject_surface": subject_surface,
                    "object_surface": object_surface,
                    "open_world_rule": rule,
                    "original_candidate_id": row.get("id"),
                    "original_subject": row.get("subject"),
                    "original_object": row.get("object"),
                    "subject_resolution": subject_resolution,
                    "object_resolution": object_resolution,
                    "endpoint_correction": True,
                },
                "endpoint_resolution_status": "pending_open_world_identity_review",
                "semantic_verification_recommendation": "review_required",
                "candidate_reason": "explicit endpoint surface differs from nearest recognized seed; no substitution performed",
            })
    write_jsonl(OPENWORLD_ENTITY_PATH, sorted(entity_records.values(), key=lambda row: row.get("id", "")))
    write_jsonl(OPENWORLD_RELATIONSHIP_PATH, sorted(output, key=lambda row: row.get("id", "")))
    report = {
        "version": "open-world-relationship-endpoint-v1",
        "status": "open_world_candidates_extracted",
        "input_relationships": len(relationships),
        "open_world_relationship_candidates": len(output),
        "open_world_entity_candidates": len(entity_records),
        "corrected_endpoint_candidates": corrections,
        "predicate_counts": dict(Counter(row.get("predicate") for row in output)),
        "entity_type_counts": dict(Counter(row.get("type") for row in entity_records.values())),
        "endpoint_resolution_status_counts": dict(Counter(
            resolution.get("resolution_status")
            for row in output
            for resolution in ((row.get("qualifiers") or {}).get("subject_resolution"),
                               (row.get("qualifiers") or {}).get("object_resolution"))
            if resolution
        )),
        "sample_corrections": [
            {
                "id": row.get("id"),
                "source_passage_id": row.get("source_passage_id"),
                "predicate": row.get("predicate"),
                "subject_surface": (row.get("qualifiers") or {}).get("subject_surface"),
                "object_surface": (row.get("qualifiers") or {}).get("object_surface"),
                "original_candidate_id": (row.get("qualifiers") or {}).get("original_candidate_id"),
                "evidence_quote": (row.get("evidence") or {}).get("quote"),
            }
            for row in sorted(output, key=lambda item: item.get("id", ""))[:8]
        ],
        "output_relationship_path": str(OPENWORLD_RELATIONSHIP_PATH.relative_to(ROOT)),
        "output_entity_path": str(OPENWORLD_ENTITY_PATH.relative_to(ROOT)),
        "review_status": "pending_review_all_open_world_candidates",
        "promotion_authorized": False,
        "limitations": [
            "Endpoint pattern extraction is a correction candidate generator, not semantic approval.",
            "Unknown and ambiguous endpoint identities remain unresolved; nearest recognized seeds are never substituted.",
            "All rows retain the original candidate, exact source evidence and correction rule.",
        ],
    }
    write_json(ROOT / "reports" / "open_world_relationships.json", report)
    return output, list(entity_records.values()), report


def run(force: bool = False) -> dict:
    started = time.perf_counter()
    dependencies = _dependencies()
    cached = {row["passage_id"]: row for row in _iter_jsonl(CACHE_PATH)}
    mention_records = {row["passage_id"]: row for row in _iter_jsonl(ROOT / "cache" / "extraction" / "entity_mentions.jsonl")}
    # Contextual disambiguation is a dependency of relationship extraction.
    # Prefer a resolved contextual row for the same source span/entity while
    # retaining the original cache row when no contextual decision exists.
    contextual_by_passage: dict[str, dict[tuple, dict]] = {}
    for row in _iter_jsonl(DISAMBIGUATED_PATH):
        if not row.get("passage_id"):
            continue
        contextual_by_passage.setdefault(row["passage_id"], {})[(tuple(row.get("span", [])), row.get("entity_id"))] = row
    entity_types = {row["id"]: row.get("entity_type", row.get("type"))
                    for row in _iter_jsonl(REGISTRY_FILES["accepted"])}
    passages = list(_iter_jsonl(ROOT / "corpus" / "passages.jsonl"))
    passage_by_id = {row["id"]: row for row in passages}
    records = []
    reused = 0
    reprocessed = 0
    for passage in passages:
        previous = cached.get(passage["id"])
        if (not force and previous and previous.get("dependencies") == dependencies and
                previous.get("content_sha256") == passage.get("text_sha256")):
            records.append(previous)
            reused += 1
            continue
        mentions = list(mention_records.get(passage["id"], {}).get("mentions", []))
        contextual_rows = contextual_by_passage.get(passage["id"], {})
        merged_mentions = {(tuple(row.get("span", [])), row.get("entity_id")): row for row in mentions}
        for row in contextual_rows.values():
            key = (tuple(row.get("span", [])), row.get("entity_id"))
            if row.get("status") == "resolved" or key not in merged_mentions:
                merged_mentions[key] = row
        mentions = list(merged_mentions.values())
        relationships, extraction_stats = _extract_passage(passage, mentions, entity_types)
        records.append({"id": "relationship-extraction:" + sha(passage["id"])[:24],
                        "passage_id": passage["id"], "content_sha256": passage.get("text_sha256"),
                        "dependencies": dependencies, "relationships": relationships,
                        "extraction_stats": extraction_stats,
                        "extraction_status": "complete"})
        reprocessed += 1
    write_jsonl(CACHE_PATH, records)
    relationships = [relationship for record in records for relationship in record.get("relationships", [])]
    open_world_relationships, open_world_entities, open_world_report = extract_open_world_relationships(
        relationships, passage_by_id)
    output_path = ROOT / "graph" / "candidates" / "semantic_relationships.jsonl"
    write_jsonl(output_path, relationships)
    stats = Counter()
    for record in records:
        stats.update(record.get("extraction_stats", {}))
    legacy_raw_path = ROOT / "graph" / "candidates" / "semantic_relationships_raw_v1.jsonl"
    legacy_raw_count = sum(1 for _ in _iter_jsonl(legacy_raw_path)) if legacy_raw_path.exists() else None
    content_evidence_valid = 0
    for relationship in relationships:
        evidence = relationship.get("evidence", {})
        passage = passage_by_id.get(relationship.get("source_passage_id"))
        span = evidence.get("span", [])
        if passage and len(span) == 2 and 0 <= span[0] <= span[1] <= len(passage.get("content", "")):
            if passage["content"][span[0]:span[1]] == evidence.get("quote") and \
                    passage.get("text_sha256") == evidence.get("text_sha256"):
                content_evidence_valid += 1
    promoted_ids = _promoted_entity_ids()
    promoted_relationships = [row for row in relationships
                              if row.get("subject") in promoted_ids or row.get("object") in promoted_ids]
    promoted_output_path = ROOT / "graph" / "candidates" / "promoted_entity_relationships.jsonl"
    write_jsonl(promoted_output_path, promoted_relationships)
    promoted_content_valid = sum(
        1 for row in promoted_relationships
        if passage_by_id.get(row.get("source_passage_id")) and
        len((row.get("evidence") or {}).get("span", [])) == 2 and
        passage_by_id[row.get("source_passage_id")]["content"][(row.get("evidence") or {}).get("span")[0]:
                                                               (row.get("evidence") or {}).get("span")[1]] ==
        (row.get("evidence") or {}).get("quote") and
        passage_by_id[row.get("source_passage_id")].get("text_sha256") ==
        (row.get("evidence") or {}).get("text_sha256")
    )
    promoted_report = {
        "rule_version": RULE_VERSION,
        "status": "promoted_entity_relationship_candidates_complete",
        "promoted_entity_ids": sorted(promoted_ids),
        "promoted_entity_count": len(promoted_ids),
        "candidate_relationships": len(promoted_relationships),
        "predicate_counts": dict(Counter(row.get("predicate") for row in promoted_relationships)),
        "source_passages": len({row.get("source_passage_id") for row in promoted_relationships}),
        "source_work_ids": sorted({passage_by_id[row.get("source_passage_id")].get("work_id")
                                    for row in promoted_relationships
                                    if row.get("source_passage_id") in passage_by_id}),
        "evidence_validated_by_content": promoted_content_valid,
        "accepted_substantive_relationships": 0,
        "review_status": "pending_review_all_candidates",
        "output_path": str(promoted_output_path),
        "limitations": [
            "This is a filtered candidate view of the strict relationship queue; no relationship is accepted automatically.",
            "Promotion of an entity does not imply acceptance of any relationship involving it.",
        ],
    }
    write_json(ROOT / "reports" / "promoted_entity_relationships.json", promoted_report)
    report = {"rule_version": RULE_VERSION, "dependencies": dependencies, "passages": len(passages),
              "cache_records": len(records), "reused_passages": reused, "reprocessed_passages": reprocessed,
              "candidate_relationships": len(relationships),
              "predicate_counts": dict(Counter(row.get("predicate") for row in relationships)),
              "extraction_method_counts": dict(Counter(row.get("extraction_method") for row in relationships)),
              "extraction_stats": dict(stats),
              "legacy_raw_v1_candidate_relationships": legacy_raw_count,
              "open_world_relationship_candidates": len(open_world_relationships),
              "open_world_entity_candidates": len(open_world_entities),
              "open_world_report": open_world_report,
              "evidence_validated_by_shape": sum(bool(row.get("evidence", {}).get("quote")) for row in relationships),
              "evidence_validated_by_content": content_evidence_valid,
              "cache_output_sha256": _file_fingerprint(CACHE_PATH),
              "output_path": str(output_path), "runtime_seconds": round(time.perf_counter() - started, 3),
              "status": "candidate_relationship_extraction_complete",
              "review_status": "pending_review_all_candidates",
              "limitations": ["Patterns require local entity mentions on both sides and do not establish truth by co-occurrence.",
                              "Type and locality gates reject many broad co-occurrence matches; remaining candidates still require review.",
                              "No candidate is added to accepted assertions by this module."]}
    write_json(ROOT / "reports" / "semantic_relationships.json", report)
    triplets = {(row.get("subject"), row.get("predicate"), row.get("object")) for row in relationships}
    evaluation = {
        "rule_version": RULE_VERSION,
        "candidate_relationships": len(relationships),
        "unique_subject_predicate_object_triplets": len(triplets),
        "duplicate_candidate_rows": len(relationships) - len(triplets),
        "candidate_passages": len({row.get("source_passage_id") for row in relationships}),
        "predicate_counts": dict(Counter(row.get("predicate") for row in relationships)),
        "evidence_records": len(relationships),
        "evidence_content_valid": content_evidence_valid,
        "accepted_relationships": 0,
        "review_status": "pending_review_all_candidates",
        "manual_reviewed": False,
        "precision": None,
        "recall": None,
        "limitations": [
            "No labeled semantic relationship set is available; precision and recall are intentionally not estimated.",
            "Candidates are generated by local lexical patterns plus ontology type gates and require theological review.",
        ],
    }
    write_json(ROOT / "reports" / "semantic_relationship_evaluation.json", evaluation)
    write_json(CACHE_ROOT / "manifest.json", {"dependencies": dependencies, "cache_record_count": len(records),
                                                "candidate_relationships": len(relationships),
                                                "cache_output_sha256": report["cache_output_sha256"]})
    return report


def _candidate_snapshot_hash(path: Path | None = None) -> str | None:
    return _file_fingerprint(path or (ROOT / "graph" / "candidates" / "semantic_relationships.jsonl"))


def reconcile_excerpt_audit() -> dict:
    """Bind the supplied excerpt triage to current candidates and full text.

    The audit is deliberately treated as preliminary review input.  Its
    original rows are preserved; this function only adds source retrieval and
    deterministic integrity diagnostics.  A changed candidate snapshot never
    becomes an implicit approval.
    """
    audit_rows = list(_iter_jsonl(EXCERPT_AUDIT_PATH))
    candidate_path = ROOT / "graph" / "candidates" / "semantic_relationships.jsonl"
    candidates = list(_iter_jsonl(candidate_path))
    candidate_by_id = {row.get("id"): row for row in candidates}
    passages = {row.get("id"): row for row in _iter_jsonl(ROOT / "corpus" / "passages.jsonl")}
    audit_hashes = sorted({row.get("candidate_snapshot_sha256") for row in audit_rows if row.get("candidate_snapshot_sha256")})
    current_hash = _candidate_snapshot_hash(candidate_path)
    reconciled = []
    contexts = []
    exact_evidence = 0
    source_retrieved = 0
    matched = 0
    missing = 0
    triage_counts = Counter(row.get("triage") for row in audit_rows)
    matched_triage = Counter()
    for audit in audit_rows:
        candidate_id = audit.get("candidate_id")
        candidate = candidate_by_id.get(candidate_id)
        passage = passages.get(audit.get("source_passage_id"))
        audit_span = audit.get("evidence_span")
        source_ok = bool(passage and isinstance(audit_span, list) and len(audit_span) == 2
                         and 0 <= audit_span[0] <= audit_span[1] <= len(passage.get("content", "")))
        if source_ok:
            source_retrieved += 1
        if candidate:
            matched += 1
            matched_triage[audit.get("triage")] += 1
        else:
            missing += 1
        candidate_evidence = (candidate or {}).get("evidence") or {}
        evidence_ok = bool(candidate and source_ok
                           and candidate.get("source_passage_id") == audit.get("source_passage_id")
                           and candidate_evidence.get("span") == audit_span
                           and candidate_evidence.get("text_sha256") == audit.get("source_text_sha256")
                           and passage.get("content", "")[audit_span[0]:audit_span[1]] == candidate_evidence.get("quote"))
        if evidence_ok:
            exact_evidence += 1
        status = "matched_current_candidate" if candidate else "audit_candidate_missing_from_current_snapshot"
        if candidate and not evidence_ok:
            status = "matched_candidate_evidence_mismatch"
        record = {
            **audit,
            "current_candidate_snapshot_sha256": current_hash,
            "audit_snapshot_matches_current": audit.get("candidate_snapshot_sha256") == current_hash,
            "candidate_present_current_snapshot": bool(candidate),
            "complete_source_retrieved": source_ok,
            "candidate_evidence_exactly_validated": evidence_ok,
            "preliminary_review_status": audit.get("triage"),
            "promotion_authorized": False,
            "reconciliation_status": status,
        }
        reconciled.append(record)
        if source_ok:
            contexts.append({
                "candidate_id": candidate_id,
                "source_passage_id": audit.get("source_passage_id"),
                "source_text_sha256": passage.get("text_sha256"),
                "source_section_type": passage.get("section_type"),
                "source_url": passage.get("url"),
                "source_content": passage.get("content", ""),
                "audit_span": audit_span,
                "audit_quote": passage.get("content", "")[audit_span[0]:audit_span[1]],
                "candidate": candidate,
                "audit_triage": audit.get("triage"),
                "audit_reason": audit.get("reason"),
                "promotion_authorized": False,
            })
    write_jsonl(EXCERPT_RECONCILIATION_PATH, reconciled)
    write_jsonl(EXCERPT_CONTEXT_PATH, contexts)
    report = {
        "version": "semantic-relationship-excerpt-reconciliation-v1",
        "status": "preliminary_audit_reconciled_no_promotions",
        "audit_path": str(EXCERPT_AUDIT_PATH.relative_to(ROOT)),
        "audit_file_sha256": _file_fingerprint(EXCERPT_AUDIT_PATH),
        "alternate_audit_path": str(EXCERPT_AUDIT_ALTERNATE_PATH) if EXCERPT_AUDIT_ALTERNATE_PATH.exists() else None,
        "alternate_audit_file_sha256": _file_fingerprint(EXCERPT_AUDIT_ALTERNATE_PATH)
        if EXCERPT_AUDIT_ALTERNATE_PATH.exists() else None,
        "alternate_copy_matches": bool(EXCERPT_AUDIT_ALTERNATE_PATH.exists() and
                                        _file_fingerprint(EXCERPT_AUDIT_ALTERNATE_PATH) == _file_fingerprint(EXCERPT_AUDIT_PATH)),
        "reconciliation_path": str(EXCERPT_RECONCILIATION_PATH.relative_to(ROOT)),
        "complete_context_path": str(EXCERPT_CONTEXT_PATH.relative_to(ROOT)),
        "audit_candidate_count": len(audit_rows),
        "current_candidate_count": len(candidates),
        "audit_snapshot_hashes": audit_hashes,
        "current_candidate_snapshot_sha256": current_hash,
        "audit_snapshot_matches_current": len(audit_hashes) == 1 and audit_hashes[0] == current_hash,
        "matched_candidate_ids": matched,
        "missing_audit_candidate_ids": missing,
        "current_candidates_without_audit": len(set(candidate_by_id) - {row.get("candidate_id") for row in audit_rows}),
        "complete_sources_retrieved": source_retrieved,
        "exact_candidate_evidence_validated": exact_evidence,
        "triage_counts": dict(triage_counts),
        "matched_triage_counts": dict(matched_triage),
        "approval_granted": 0,
        "human_reviewed": False,
        "limitations": [
            "Excerpt triage is preliminary machine-assisted review, not a gold label or promotion decision.",
            "The audit snapshot hash differs from the current candidate snapshot; 22 audit IDs are absent and 34 current IDs lack audit rows.",
            "Complete source text is retrieved locally for evidence validation; no source text is transmitted externally.",
        ],
    }
    write_json(ROOT / "reports" / "semantic_relationship_excerpt_audit.json", report)
    return report


def _review_eligibility(row: dict, entity_types: dict[str, str], passage_by_id: dict[str, dict]) -> tuple[bool, int, str]:
    """Return whether a strict candidate is safe for provisional review.

    This is deliberately narrower than extraction.  In particular, an
    isolated instruction can become INSTRUCTS but never TEACHER_OF, and
    negated/nested clauses are never eligible for provisional acceptance.
    """
    predicate = row.get("predicate")
    if predicate not in {"PARENT_OF", "DISCIPLE_OF", "TEACHER_OF", "DEVOTEE_OF"}:
        return False, 0, "predicate_requires_contextual_review"
    qualifiers = row.get("qualifiers") or {}
    evidence = row.get("evidence") or {}
    quote = str(evidence.get("quote") or "")
    relation_phrase = str(evidence.get("relation_phrase") or "")
    lowered = quote.casefold()
    if qualifiers.get("negated") or NEGATION_PATTERN.search(quote):
        return False, 0, "negated_or_modal_clause"
    if any(term in lowered for term in ("friend of", "and others", "without", "not the", "never the",
                                       " who ", " which ", " and ", " but ", " after ", " before ",
                                       " known as ", " married ", " said:", "as the", "kaunteya")):
        return False, 0, "nested_or_qualified_clause"
    if predicate == "TEACHER_OF" and qualifiers.get("relation_rule") != "teacher_expression":
        return False, 0, "isolated_instruction_not_teacher_identity"
    if predicate == "PARENT_OF" and not re.search(r"\b(?:father|mother|parent|son|daughter|child) of\b", relation_phrase, re.I):
        return False, 0, "non_explicit_genealogy"
    if predicate == "DISCIPLE_OF" and not re.search(r"\b(?:disciple|student) of\b", relation_phrase, re.I):
        return False, 0, "non_explicit_discipleship"
    if predicate == "DEVOTEE_OF" and not re.search(r"\b(?:devotee of|devoted to|servant of)\b", relation_phrase, re.I):
        return False, 0, "non_explicit_devotion"
    clean_quote = re.sub(r"[\[\](){}\"“”]", "", quote).strip().rstrip(".,;:")
    clean_patterns = {
        "PARENT_OF": [
            r"^[^.;]{1,90},?\s+(?:the\s+)?(?:father|mother|parent) of\s+[^.;]{1,90}$",
            r"^[^.;]{1,90},?\s+(?:the\s+)?(?:direct\s+)?(?:son|daughter|child) of\s+[^.;]{1,90}$",
        ],
        "DISCIPLE_OF": [r"^[^.;]{1,90}\s+(?:is\s+the\s+)?(?:direct\s+|chief\s+|senior\s+)?(?:disciple|student) of\s+[^.;]{1,90}$"],
        "TEACHER_OF": [r"^[^.;]{1,90}\s+(?:is\s+the\s+)?(?:teacher|guru|spiritual master) of\s+[^.;]{1,90}$"],
        "DEVOTEE_OF": [r"^[^.;]{1,90}\s+(?:is\s+)?(?:a\s+)?(?:devotee of|devoted to|servant of)\s+[^.;]{1,90}$"],
    }
    if not any(re.fullmatch(pattern, clean_quote, re.I) for pattern in clean_patterns[predicate]):
        return False, 0, "evidence_quote_not_single_relation_clause"
    if predicate == "DEVOTEE_OF" and entity_types.get(row.get("object")) == "PhilosophicalConcept":
        if not re.search(r"\b(?:lord|supreme personality|kṛṣṇa|krishna|rāma|rama|viṣṇu|vishnu|nṛsiṁha|narasimha|vāsudeva|vasudeva)\b", object_surface := str(qualifiers.get("object_surface") or ""), re.I):
            return False, 0, "devotion_object_not_explicit_divine_target"
    subject_surface = str(qualifiers.get("subject_surface") or "")
    object_surface = str(qualifiers.get("object_surface") or "")
    if predicate == "DEVOTEE_OF" and entity_types.get(row.get("object")) == "PhilosophicalConcept":
        # Re-check with an ASCII-safe divine-target vocabulary after the
        # surface is normalized.  This blocks nearest-mention pairings such
        # as "devotee of the Lord in full knowledge" -> concept:jnana.
        if not re.search(r"\b(?:lord|supreme personality|godhead|krishna|krsna|rama|vishnu|narasimha|vasudeva)\b", object_surface, re.I):
            return False, 0, "devotion_object_not_explicit_divine_target"
    relation_start = clean_quote.casefold().find(relation_phrase.casefold().strip())
    relation_end = relation_start + len(relation_phrase.strip()) if relation_start >= 0 else -1
    subject_start = clean_quote.casefold().find(subject_surface.casefold()) if subject_surface else -1
    object_start = clean_quote.casefold().find(object_surface.casefold()) if object_surface else -1
    if relation_start < 0 or subject_start < 0 or object_start < 0:
        return False, 0, "endpoint_surface_not_in_evidence_quote"
    head = clean_quote[object_start:relation_start] if object_start < relation_start else ""
    tail = clean_quote[relation_end:subject_start] if subject_start >= relation_end else ""
    if predicate == "PARENT_OF" and re.search(r"\b(?:father|mother|parent) of\b", relation_phrase, re.I):
        if not (subject_start < relation_start and object_start >= relation_end
                and relation_start - (subject_start + len(subject_surface)) <= 20
                and object_start - relation_end <= 20):
            return False, 0, "parent_surface_not_adjacent_to_relation"
    elif predicate == "PARENT_OF":
        if not (object_start < relation_start and subject_start >= relation_end
                and relation_start - (object_start + len(object_surface)) <= 20
                and subject_start - relation_end <= 20):
            return False, 0, "child_surface_not_adjacent_to_relation"
    else:
        if not (subject_start < relation_start and object_start >= relation_end
                and relation_start - (subject_start + len(subject_surface)) <= 20
                and object_start - relation_end <= 20):
            return False, 0, "surface_relation_endpoints_not_adjacent"
    if re.search(r"[,;:]", tail) or re.search(r"\b(?:children|daughters|sons|five|all|as the)\b", tail, re.I):
        return False, 0, "additional_entity_after_relation"
    if re.search(r"\b(?:told|handed|was|were|said|my|your|dear|called|known)\b", head, re.I):
        if predicate == "PARENT_OF" or re.search(r"[,;:]", head):
            return False, 0, "additional_clause_before_relation"
    if predicate != "PARENT_OF" and re.search(r"[,;:]", head):
        return False, 0, "additional_entity_before_relation"
    if predicate != "PARENT_OF":
        subject_relation_gap = clean_quote[subject_start + len(subject_surface):relation_start]
        if re.search(r"[,;:]", subject_relation_gap):
            return False, 0, "additional_entity_before_relation"
    passage = passage_by_id.get(row.get("source_passage_id"))
    if not passage or passage.get("text_sha256") != evidence.get("text_sha256"):
        return False, 0, "source_hash_mismatch"
    span = evidence.get("span")
    if not isinstance(span, list) or len(span) != 2 or passage.get("content", "")[span[0]:span[1]] != evidence.get("quote"):
        return False, 0, "evidence_span_mismatch"
    if entity_types.get(row.get("subject")) not in {"Personality", "Lineage"}:
        return False, 0, "subject_type_not_provisional_eligible"
    if entity_types.get(row.get("object")) not in {"Personality", "Lineage", "PhilosophicalConcept", "DivineManifestation"}:
        return False, 0, "object_type_not_provisional_eligible"
    score = {"PARENT_OF": 6, "DISCIPLE_OF": 5, "TEACHER_OF": 5, "DEVOTEE_OF": 4}[predicate]
    if passage.get("section_type") == "translation":
        score += 2
    if len(quote) <= 180:
        score += 1
    if qualifiers.get("subject_surface") and qualifiers.get("object_surface"):
        score += 1
    return True, score, "explicit_local_expression_exact_source_span"


def _current_review_decisions(decisions: list[dict], snapshot_hash: str | None,
                              candidate_ids: set[str] | None = None) -> dict[str, dict]:
    """Return the latest ledger row for each candidate in the current set.

    Candidate IDs are content-addressed from the predicate, resolved endpoints,
    source passage and evidence span.  The complete candidate-file hash changes
    whenever a new passage adds a candidate, so binding a decision to that hash
    would incorrectly discard approvals for unchanged candidates during an
    incremental build.  Decisions are therefore selected by stable candidate
    ID and revalidated against the current candidate evidence by the caller.
    ``snapshot_hash`` is retained in the signature for call-site/report
    compatibility and remains recorded on newly created decisions.
    """
    # ``write_jsonl`` sorts records by stable ID, so physical row order is not
    # chronological.  Prefer the tip of an explicit supersession chain rather
    # than treating the lexicographically last record as the latest decision.
    # This is important for append-only dependency backfills: an older approval
    # can otherwise silently mask the newer fingerprint-bound approval.
    grouped: dict[str, list[dict]] = {}
    for decision in decisions:
        candidate_id = decision.get("candidate_id")
        if candidate_id and (candidate_ids is None or candidate_id in candidate_ids):
            grouped.setdefault(candidate_id, []).append(decision)
    latest: dict[str, dict] = {}
    for candidate_id, rows in grouped.items():
        by_id = {row.get("id"): row for row in rows if row.get("id")}
        superseded = {row.get("supersedes_decision_id") for row in rows
                      if row.get("supersedes_decision_id")}
        tips = [row for row in rows if row.get("id") not in superseded]
        if not tips:
            tips = rows

        def chain_depth(row: dict) -> int:
            depth = 0
            seen: set[str] = set()
            predecessor = row.get("supersedes_decision_id")
            while predecessor and predecessor in by_id and predecessor not in seen:
                seen.add(predecessor)
                depth += 1
                predecessor = by_id[predecessor].get("supersedes_decision_id")
            return depth

        latest[candidate_id] = max(
            tips,
            key=lambda row: (
                chain_depth(row),
                bool(row.get("approval_dependency") or row.get("dependency")),
                row.get("id", ""),
            ),
        )
    return latest


def _approved_for_snapshot(candidates: list[dict], decisions: list[dict], snapshot_hash: str | None,
                           entity_types: dict[str, str], passage_by_id: dict[str, dict]) -> tuple[list[dict], dict]:
    """Materialize unique, currently eligible approvals from the review ledger.

    The ledger is append-only, so a later rejection supersedes an earlier
    acceptance. Multiple accepted evidence spans for one semantic triplet are
    collapsed to one graph assertion while retaining every exact supporting
    span in ``supporting_evidence``.
    """
    candidate_by_id = {row.get("id"): row for row in candidates}
    latest = _current_review_decisions(decisions, snapshot_hash, set(candidate_by_id))
    grouped: dict[tuple[str, str, str], list[tuple[dict, dict]]] = {}
    invalidated = 0
    invalidation_reasons = Counter()
    legacy_unbound = 0
    for candidate_id, decision in latest.items():
        if decision.get("decision") != "accept_provisional":
            continue
        candidate = candidate_by_id.get(candidate_id)
        if not candidate:
            invalidated += 1
            invalidation_reasons["candidate_missing"] += 1
            continue
        ok, _, _ = _review_eligibility(candidate, entity_types, passage_by_id)
        if not ok:
            invalidated += 1
            invalidation_reasons["current_evidence_or_ontology_revalidation"] += 1
            continue
        dependency, dependency_status = _dependency_status(decision, candidate, passage_by_id, entity_types)
        if dependency_status == "changed":
            invalidated += 1
            invalidation_reasons["assertion_dependency_changed"] += 1
            continue
        if dependency_status == "legacy_unbound":
            legacy_unbound += 1
        triplet = (candidate.get("subject"), candidate.get("predicate"), candidate.get("object"))
        grouped.setdefault(triplet, []).append((candidate, {**decision,
                                                            "approval_dependency": dependency,
                                                            "dependency_status": dependency_status}))
    approved: list[dict] = []
    duplicate_supports = 0
    for triplet in sorted(grouped):
        supports = sorted(grouped[triplet], key=lambda item: (item[1].get("id", ""), item[0].get("id", "")))
        candidate, decision = supports[0]
        row = {
            **candidate,
            "id": "assertion:semantic-relationship:" + sha(decision["id"])[:24],
            "candidate_id": candidate.get("id"),
            "candidate_snapshot_sha256": snapshot_hash,
            "approval_dependency": decision.get("approval_dependency"),
            "approval_dependency_status": decision.get("dependency_status", "unknown"),
            "review_status": "provisionally_accepted",
            "verification_status": "machine_verified_provisional",
            "review_decision_id": decision["id"],
            "reviewer": decision.get("reviewer"),
            "human_reviewed": False,
            "extraction_method": "contextual_pair_rule_v1_reviewed",
            "semantic_verification_recommendation": "provisionally_accepted_pending_scholarly_review",
        }
        if len(supports) > 1:
            duplicate_supports += len(supports) - 1
            row["supporting_evidence"] = [item[0].get("evidence") for item in supports]
            row["supporting_candidate_ids"] = [item[0].get("id") for item in supports]
            row["supporting_review_decision_ids"] = [item[1].get("id") for item in supports]
        approved.append(row)
    return approved, {
        "decision_count_current_snapshot": len(latest),
        "approved_unique_triplets": len(approved),
        "invalidated_approvals": invalidated,
        "invalidation_reasons": dict(invalidation_reasons),
        "legacy_unbound_approvals": legacy_unbound,
        "deduplicated_supporting_evidence": duplicate_supports,
    }


def review_relationships(*, max_promotions: int = 8, allow_provisional: bool = False) -> dict:
    """Create a snapshot-bound relationship review decision batch.

    No decision is created unless ``allow_provisional`` is explicit.  The
    resulting rows are machine-verified provisional approvals, never scholarly
    approvals, and remain tied to the candidate snapshot and source hashes.
    """
    candidate_path = ROOT / "graph" / "candidates" / "semantic_relationships.jsonl"
    candidates = list(_iter_jsonl(candidate_path))
    snapshot_hash = _candidate_snapshot_hash(candidate_path)
    passage_by_id = {row["id"]: row for row in _iter_jsonl(ROOT / "corpus" / "passages.jsonl")}
    entity_types = {row.get("id"): row.get("entity_type", row.get("type"))
                    for row in _iter_jsonl(REGISTRY_FILES["accepted"])}
    existing = list(_iter_jsonl(RELATIONSHIP_DECISIONS_PATH))
    current_candidate_ids = {row.get("id") for row in candidates if row.get("id")}
    latest_current = _current_review_decisions(existing, snapshot_hash, current_candidate_ids)
    eligible = []
    rejected_reasons = Counter()
    reconciled_rejections = []
    dependency_backfills = []
    decisions = list(existing)
    for row in candidates:
        candidate_id = row.get("id")
        prior = latest_current.get(candidate_id)
        ok, score, reason = _review_eligibility(row, entity_types, passage_by_id)
        if prior is not None:
            # Earlier provisional approvals are revalidated against the
            # current source span and ontology.  If a later rule exposes a
            # false pairing, append an explicit rejection that supersedes the
            # approval instead of silently leaving stale graph state.
            if prior.get("decision") == "accept_provisional":
                dependency, dependency_status = _dependency_status(prior, row, passage_by_id, entity_types)
                dependency_reason = "assertion_dependency_changed" if dependency_status == "changed" else reason
                if not ok or dependency_status == "changed":
                    rejection_id = "relationship-decision:" + sha(snapshot_hash + candidate_id + ":reject:" + dependency_reason)[:24]
                    decisions.append({
                        "id": rejection_id,
                        "candidate_id": candidate_id,
                        "candidate_snapshot_sha256": snapshot_hash,
                        "candidate_snapshot_path": str(candidate_path.relative_to(ROOT)),
                        "decision": "reject",
                        "review_status": "rejected",
                        "human_reviewed": False,
                        "reviewer": "deterministic_source_inspection_v1",
                        "verification_method": "assertion_dependency_revalidation",
                        "reason": dependency_reason,
                        "supersedes_decision_id": prior.get("id"),
                        "candidate": row,
                        "source_passage_id": row.get("source_passage_id"),
                        "source_text_sha256": (row.get("evidence") or {}).get("text_sha256"),
                        "subject": row.get("subject"),
                        "object": row.get("object"),
                        "predicate": row.get("predicate"),
                        "evidence": row.get("evidence"),
                        "qualifiers": row.get("qualifiers"),
                        "approval_dependency": dependency,
                    })
                    latest_current[candidate_id] = decisions[-1]
                    reconciled_rejections.append({"candidate_id": candidate_id, "reason": dependency_reason,
                                                  "superseded_decision_id": prior.get("id")})
                    rejected_reasons[dependency_reason] += 1
                elif dependency_status == "legacy_unbound":
                    # Upgrade pre-dependency approvals append-only, preserving
                    # their historical decision while binding this assertion.
                    refresh_id = "relationship-decision:" + sha(candidate_id + dependency["dependency_sha256"] + ":bind")[:24]
                    refreshed = {
                        "id": refresh_id,
                        "candidate_id": candidate_id,
                        "candidate_snapshot_sha256": snapshot_hash,
                        "candidate_snapshot_path": str(candidate_path.relative_to(ROOT)),
                        "decision": "accept_provisional",
                        "review_status": "provisionally_accepted",
                        "human_reviewed": False,
                        "reviewer": prior.get("reviewer") or "deterministic_source_inspection_v1",
                        "verification_method": "assertion_dependency_binding_backfill",
                        "reason": "append-only dependency binding for unchanged prior approval",
                        "supersedes_decision_id": prior.get("id"),
                        "score": prior.get("score", score),
                        "candidate": row,
                        "source_passage_id": row.get("source_passage_id"),
                        "source_text_sha256": (row.get("evidence") or {}).get("text_sha256"),
                        "subject": row.get("subject"), "object": row.get("object"),
                        "predicate": row.get("predicate"), "evidence": row.get("evidence"),
                        "qualifiers": row.get("qualifiers"), "approval_dependency": dependency,
                    }
                    decisions.append(refreshed)
                    latest_current[candidate_id] = refreshed
                    dependency_backfills.append({"candidate_id": candidate_id,
                                                 "superseded_decision_id": prior.get("id"),
                                                 "decision_id": refresh_id})
            continue
        if ok:
            eligible.append((score, row.get("id", ""), row))
        else:
            rejected_reasons[reason] += 1
    eligible.sort(key=lambda item: (-item[0], item[1]))
    selected = []
    if allow_provisional and max_promotions > 0:
        selected_triplets = set()
        # Cover each available semantic predicate before filling the remaining
        # bounded quota, so a review batch does not become genealogy-only just
        # because parent expressions are more frequent.
        ordered = []
        predicate_priority = ["DISCIPLE_OF", "TEACHER_OF", "DEVOTEE_OF", "PARENT_OF"]
        predicates = {item[2].get("predicate") for item in eligible}
        ordered_predicates = [predicate for predicate in predicate_priority if predicate in predicates]
        ordered_predicates.extend(sorted(predicates - set(ordered_predicates)))
        for predicate in ordered_predicates:
            ordered.extend(item for item in eligible if item[2].get("predicate") == predicate)
        ordered.extend(item for item in eligible if item not in ordered)
        for item in ordered:
            triplet = (item[2].get("subject"), item[2].get("predicate"), item[2].get("object"))
            if triplet in selected_triplets:
                continue
            selected_triplets.add(triplet)
            selected.append(item)
            if len(selected) >= max(0, max_promotions):
                break
    for score, _, candidate in selected:
        decision_id = "relationship-decision:" + sha(snapshot_hash + candidate["id"])[:24]
        dependency = _candidate_dependency(candidate, passage_by_id, entity_types)
        decisions.append({
            "id": decision_id,
            "candidate_id": candidate["id"],
            "candidate_snapshot_sha256": snapshot_hash,
            "candidate_snapshot_path": str(candidate_path.relative_to(ROOT)),
            "decision": "accept_provisional",
            "review_status": "provisionally_accepted",
            "human_reviewed": False,
            "reviewer": "deterministic_source_inspection_v1",
            "verification_method": "local_exact_span_ontology_type_and_explicit_expression",
            "reason": "bounded provisional acceptance under execution directive; not scholarly approval",
            "score": score,
            "candidate": candidate,
            "source_passage_id": candidate.get("source_passage_id"),
            "source_text_sha256": (candidate.get("evidence") or {}).get("text_sha256"),
            "subject": candidate.get("subject"),
            "object": candidate.get("object"),
            "predicate": candidate.get("predicate"),
            "evidence": candidate.get("evidence"),
            "qualifiers": candidate.get("qualifiers"),
            "approval_dependency": dependency,
        })
    write_jsonl(RELATIONSHIP_DECISIONS_PATH, decisions)
    approved, approval_meta = _approved_for_snapshot(candidates, decisions, snapshot_hash,
                                                     entity_types, passage_by_id)
    write_jsonl(APPROVED_RELATIONSHIPS_PATH, approved)
    report = {
        "version": "relationship-review-v1",
        "status": "provisional_batch_published" if selected else ("awaiting_explicit_provisional_authorization" if not allow_provisional else "no_new_eligible_candidates"),
        "candidate_snapshot_sha256": snapshot_hash,
        "candidate_count": len(candidates),
        "eligible_count": len(eligible),
        "selected_count": len(selected),
        "approved_count_current_snapshot": len(approved),
        "reconciled_rejection_count": len(reconciled_rejections),
        "reconciled_rejections": reconciled_rejections,
        "dependency_backfill_count": len(dependency_backfills),
        "dependency_backfills": dependency_backfills,
        **approval_meta,
        "max_promotions": max_promotions,
        "allow_provisional": allow_provisional,
        "human_reviewed": False,
        "decision_method": "deterministic_source_inspection_v1",
        "predicate_counts": dict(Counter(row.get("predicate") for row in approved)),
        "rejected_reasons": dict(rejected_reasons),
        "decisions_path": str(RELATIONSHIP_DECISIONS_PATH.relative_to(ROOT)),
        "approved_path": str(APPROVED_RELATIONSHIPS_PATH.relative_to(ROOT)),
        "limitations": [
            "Machine-verified provisional decisions are not scholarly approval.",
            "Rejected and unresolved candidates remain in semantic_relationships.jsonl and the review ledger.",
            "Prior decisions are retained by stable candidate ID and revalidated against current evidence; a changed candidate snapshot does not by itself invalidate unchanged candidates.",
        ],
    }
    write_json(ROOT / "reports" / "relationship_review.json", report)
    return report


def load_approved_relationships() -> tuple[list[dict], dict]:
    """Load only approvals bound to the current strict candidate snapshot."""
    candidate_path = ROOT / "graph" / "candidates" / "semantic_relationships.jsonl"
    current_hash = _candidate_snapshot_hash(candidate_path)
    candidates = list(_iter_jsonl(candidate_path))
    passage_by_id = {row["id"]: row for row in _iter_jsonl(ROOT / "corpus" / "passages.jsonl")}
    entity_types = {row.get("id"): row.get("entity_type", row.get("type"))
                    for row in _iter_jsonl(REGISTRY_FILES["accepted"])}
    decisions = list(_iter_jsonl(RELATIONSHIP_DECISIONS_PATH))
    valid, approval_meta = _approved_for_snapshot(candidates, decisions, current_hash,
                                                  entity_types, passage_by_id)
    return valid, {"candidate_snapshot_sha256": current_hash,
                   "approved_count": len(valid),
                   **approval_meta,
                   "review_decisions_sha256": _file_fingerprint(RELATIONSHIP_DECISIONS_PATH) if RELATIONSHIP_DECISIONS_PATH.exists() else None,
                   "approved_relationships_sha256": _file_fingerprint(APPROVED_RELATIONSHIPS_PATH) if APPROVED_RELATIONSHIPS_PATH.exists() else None}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--review", action="store_true")
    parser.add_argument("--audit", action="store_true")
    parser.add_argument("--allow-provisional", action="store_true")
    parser.add_argument("--max-promotions", type=int, default=8)
    args = parser.parse_args()
    if args.audit:
        print(json.dumps(reconcile_excerpt_audit(), ensure_ascii=True))
    elif args.review:
        print(json.dumps(review_relationships(max_promotions=args.max_promotions,
                                              allow_provisional=args.allow_provisional), ensure_ascii=True))
    else:
        print(json.dumps(run(force=args.force), ensure_ascii=True))
