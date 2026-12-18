"""Bounded, source-grounded semantic production from the local Vedabase corpus.

This module is deliberately an evidence-review track, not a second inference
backend.  It uses Viśvarūpa data only to choose hypotheses, then checks those
hypotheses against the local canonical Vedabase passages.  All output remains
candidate/review material; this module never edits the accepted graph.

The three operations are independently checkpointed:

* a 50-row contextual review of corroborated upstream entity candidates;
* a 50-row review of upstream relationship hypotheses;
* three bounded direct-agent batches (BG, SB and CC) using the existing local
  deterministic relationship extractor plus exact source inspection.
"""
from __future__ import annotations

import argparse
import json
import re
import time
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from registry_expansion import normalize_surface, sha, write_json, write_jsonl

ROOT = Path(__file__).resolve().parent
UPSTREAM_ROOT = ROOT.parent / "visvarupa"
RECONCILIATION_PATH = ROOT / "registry" / "upstream_reconciliation.jsonl"
PASSAGES_PATH = ROOT / "corpus" / "passages.jsonl"
MENTIONS_PATH = ROOT / "cache" / "extraction" / "entity_mentions.jsonl"
ENTITIES_PATH = ROOT / "graph" / "entities.jsonl"
STRICT_CANDIDATES_PATH = ROOT / "graph" / "candidates" / "semantic_relationships.jsonl"
OPENWORLD_CANDIDATES_PATH = ROOT / "graph" / "candidates" / "open_world_relationships.jsonl"
ENTITY_REVIEW_PATH = ROOT / "registry" / "upstream_entity_reviews.jsonl"
HYPOTHESIS_PATH = ROOT / "graph" / "candidates" / "upstream_relationship_hypotheses.jsonl"
DIRECT_RELATIONSHIP_PATH = ROOT / "graph" / "candidates" / "semantic_production_relationships.jsonl"
DIRECT_ENTITY_PATH = ROOT / "graph" / "candidates" / "semantic_production_entities.jsonl"
CHECKPOINT_PATH = ROOT / "reports" / "semantic_production_checkpoint.json"
REPORT_PATH = ROOT / "reports" / "semantic_production.json"

VERSION = "semantic-production-v1"
ENTITY_REVIEW_VERSION = "upstream-entity-context-review-v1"
HYPOTHESIS_REVIEW_VERSION = "upstream-relationship-hypothesis-review-v1"
DIRECT_REVIEW_VERSION = "coding-agent-direct-source-review-v1"

ENTITY_PRIORITY = {
    "Personality": 0,
    "Place": 1,
    "Work": 2,
    "Lineage": 3,
    "SpiritualPractice": 4,
    "PhilosophicalConcept": 5,
    "SacredObject": 6,
    "Term": 7,
}

RELATION_PREDICATES = {
    "FATHER_OF", "MOTHER_OF", "PARENT_OF", "SIBLING_OF", "SPOUSE_OF",
    "CHILD_OF", "TEACHER_OF", "DISCIPLE_OF", "TEACHES", "EXPLAINS_CONCEPT",
    "DEFINES_CONCEPT", "MANIFESTS_AS", "INCARNATION_OF", "PARTICIPATES_IN",
    "OCCURS_AT", "CAUSES", "IN_STORY", "BOON_GRANTED", "CURSED_BY",
}

PREDICATE_MAP = {
    "FATHER_OF": "PARENT_OF",
    "MOTHER_OF": "PARENT_OF",
    "PARENT_OF": "PARENT_OF",
    "CHILD_OF": "CHILD_OF",
    "TEACHER_OF": "TEACHER_OF",
    "DISCIPLE_OF": "DISCIPLE_OF",
    "TEACHES": "INSTRUCTS",
    "EXPLAINS_CONCEPT": "EXPLAINS_CONCEPT",
    "DEFINES_CONCEPT": "EXPLAINS_CONCEPT",
    "MANIFESTS_AS": "MANIFESTATION_OF",
    "INCARNATION_OF": "MANIFESTATION_OF",
    "PARTICIPATES_IN": "PARTICIPATES_IN",
    "OCCURS_AT": "OCCURRED_AT",
    "CAUSES": "CAUSES",
    "IN_STORY": "PARTICIPATES_IN",
    "SIBLING_OF": "SIBLING_OF",
    "SPOUSE_OF": "SPOUSE_OF",
}

RELATION_PRIORITY = {
    "TEACHER_OF": 0, "DISCIPLE_OF": 1, "FATHER_OF": 2, "MOTHER_OF": 3,
    "PARENT_OF": 4, "SPOUSE_OF": 5, "SIBLING_OF": 6,
    "EXPLAINS_CONCEPT": 7, "DEFINES_CONCEPT": 8, "MANIFESTS_AS": 9,
    "PARTICIPATES_IN": 10, "OCCURS_AT": 11, "CAUSES": 12, "IN_STORY": 13,
}

COMMON_SURFACES = {
    "a", "an", "the", "lord", "god", "king", "queen", "person", "self",
    "mind", "body", "truth", "nature", "action", "work", "knowledge",
}

IDENTITY_WORDS = re.compile(
    r"\b(?:lord|śrī|sri|śrīla|srila|mahārāja|maharaja|muni|ṛṣi|rsi|gosvāmī|"
    r"goswami|ācārya|acarya|king|queen|sage|son|daughter|wife|husband|"
    r"father|mother|guru|disciple|devotee|dynasty|lineage|sampradāya|"
    r"spiritual master|planet|city|river|mountain|forest|realm|book|scripture|"
    r"text|sūtra|sutra|purāṇa|purana)\b", re.IGNORECASE)

NEGATED = re.compile(
    r"\b(?:not|never|no|neither|without|cannot|can't|isn't|wasn't|weren't|"
    r"didn't|did not|does not|do not|if|whether|might|may|could|would)\b",
    re.IGNORECASE,
)

DIRECT_TRIGGER = re.compile(
    r"\b(?:son|daughter|child|father|mother|parent|disciple|student|teacher|"
    r"guru|spiritual master|taught|taught by|instructed|devotee of|devoted to|"
    r"servant of|participat(?:e|es|ed|ing)|fought|fighting|present at|"
    r"took part in|explains?|explained|defined|means|known as|called)\b",
    re.IGNORECASE,
)


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def _ontology_predicate_definition(predicate: str) -> dict:
    """Return the authoritative ontology metadata for a predicate."""
    try:
        ontology = json.loads((ROOT / "ontology.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return dict((ontology.get("predicates") or {}).get(predicate) or {})


def _fingerprint(path: Path) -> str | None:
    if not path.exists():
        return None
    import hashlib
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _fold(value: str) -> str:
    """Conservative Unicode/case fold used only for local matching."""
    value = unicodedata.normalize("NFKD", value or "").casefold()
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", value).strip()


def _context(text: str, span: list[int] | tuple[int, int] | None, radius: int = 240) -> str:
    start, end = (span or [0, 0])
    start = max(0, int(start) - radius)
    end = min(len(text), int(end) + radius)
    return text[start:end].replace("\n", " ").strip()


def _evidence_valid(mention: dict, passage: dict | None) -> tuple[bool, str]:
    if not passage:
        return False, "passage_missing"
    span = mention.get("span")
    quote = str(mention.get("quote", "") or "")
    source_hash = mention.get("text_sha256")
    if not quote.strip():
        return False, "quote_empty"
    if not source_hash:
        return False, "source_hash_missing"
    if not isinstance(span, (list, tuple)) or len(span) != 2:
        return False, "span_missing"
    try:
        start, end = int(span[0]), int(span[1])
    except (TypeError, ValueError):
        return False, "span_malformed"
    text = passage.get("content", "")
    if not (0 <= start < end <= len(text)):
        return False, "span_out_of_bounds"
    if text[start:end] != quote:
        return False, "quote_mismatch"
    if source_hash != passage.get("text_sha256") or source_hash != sha(text):
        return False, "text_hash_mismatch"
    return True, "exact_span_and_hash"


def _load_passages(ids: set[str] | None = None) -> dict[str, dict]:
    result: dict[str, dict] = {}
    if not PASSAGES_PATH.exists():
        return result
    with PASSAGES_PATH.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if ids is None or row.get("id") in ids:
                result[row["id"]] = row
    return result


def _best_mention(row: dict, passages: dict[str, dict]) -> tuple[dict | None, dict]:
    """Choose an evidence span that tests identity, not merely a short alias."""
    candidates = []
    canonical = str(row.get("canonical_name") or "")
    canonical_fold = _fold(canonical)
    aliases = [canonical] + list(row.get("aliases") or [])
    alias_folds = {_fold(alias) for alias in aliases if alias}
    for mention in row.get("supporting_source_mentions") or []:
        passage = passages.get(mention.get("passage_id"))
        valid, reason = _evidence_valid(mention, passage)
        quote = str(mention.get("quote") or "")
        quote_fold = _fold(quote)
        score = 0
        if valid:
            score += 30
        if quote_fold == canonical_fold:
            score += 30
        if quote_fold in alias_folds:
            score += 16
        if len(quote.strip()) >= max(4, len(canonical.strip()) - 2):
            score += 8
        if IDENTITY_WORDS.search(_context(passage.get("content", "") if passage else "", mention.get("span"))):
            score += 12
        if mention.get("section_type") in {"translation", "purport", "prose", "chapter_summary"}:
            score += 4
        if mention.get("section_type") == "synonyms":
            score -= 4
        if len(_fold(quote)) <= 4:
            score -= 12
        candidates.append((score, mention, passage, valid, reason))
    if not candidates:
        return None, {"valid": False, "reason": "no_supporting_mention"}
    score, mention, passage, valid, reason = max(
        candidates, key=lambda item: (item[0], len(str(item[1].get("quote") or "")), item[1].get("passage_id", ""))
    )
    enriched = dict(mention)
    enriched.update({"validation_status": "valid" if valid else reason, "selection_score": score})
    if passage:
        enriched["context_excerpt"] = _context(passage.get("content", ""), mention.get("span"))
        enriched["source_hash"] = passage.get("text_sha256")
    return enriched, {"valid": valid, "reason": reason, "score": score}


def _infer_entity_type(row: dict, evidence: dict | None) -> tuple[str, list[str]]:
    original = row.get("target_entity_type") or "Unresolved"
    text = str((evidence or {}).get("context_excerpt") or "")
    quote = str((evidence or {}).get("quote") or "")
    combined = f"{quote} {text}"
    canonical = str(row.get("canonical_name") or "").strip()
    rationale: list[str] = []
    if original == "Personality":
        # A nearby location word is not evidence that the named personality is
        # a place (e.g. "Arjuna went to a forest").  Reclassify only when the
        # sentence grammatically describes the candidate itself as a location.
        escaped = re.escape(canonical) if canonical else r"[A-ZÀ-ÖØ-ÞŚŠŽ][\wÀ-žḌḍṚṛŚśŠšŽžṅñ’'’-]*"
        location = r"(?:(?:[A-Za-zÀ-ž-]+\s+){0,2}(?:planet|realm|city|river|mountain|forest|place|land))"
        described_as_place = re.search(
            rf"(?:\b{escaped}\b\s+(?:is|was|means|called|known as)\s+(?:the\s+)?{location}\b|"
            rf"\b{location}\b\s+(?:called|named|known as)\s+\b{escaped}\b)",
            combined, re.I,
        )
        if described_as_place:
            rationale.append("candidate_explicitly_described_as_location")
            return "Place", rationale
        if not IDENTITY_WORDS.search(combined) and (len(quote.strip()) < 5 or quote[:1].islower()):
            rationale.append("short_or_common_surface_lacks_person_identity_context")
            return "Term", rationale
        rationale.append("nearby_location_context_not_a_candidate_type_description")
        return "Personality", rationale
    if original == "Place":
        if re.search(r"\b(?:city|river|mountain|forest|place|planet|realm|land|located|went to|at)\b", combined, re.I):
            rationale.append("geographic_or_realm_context_present")
            return "Place", rationale
        rationale.append("place_candidate_lacks_geographic_context")
        return "Unresolved", rationale
    if original == "Work":
        if re.search(r"\b(?:book|scripture|text|sūtra|sutra|purāṇa|purana|gītā|gita|vedānta)\b", combined, re.I):
            rationale.append("work_title_or_scriptural_context_present")
            return "Work", rationale
        rationale.append("upstream_work_type_retained_pending_title_context")
        return "Work", rationale
    if original == "Lineage":
        if re.search(r"\b(?:dynasty|lineage|family|sampradāya|sampradaya|disciplic|descendant|followers)\b", combined, re.I):
            rationale.append("lineage_or_succession_context_present")
            return "Lineage", rationale
        rationale.append("lineage_candidate_lacks_explicit_succession_context")
        return "Unresolved", rationale
    if original == "SpiritualPractice":
        if re.search(r"\b(?:practice|chant|meditat|worship|service|sādhana|sadhana|yoga)\b", combined, re.I):
            rationale.append("practice_context_present")
            return "SpiritualPractice", rationale
    if original in {"PhilosophicalConcept", "SacredObject", "Term"}:
        rationale.append("upstream_type_retained_with_local_context")
        return original, rationale
    rationale.append("no_safe_local_type")
    return "Unresolved", rationale


def review_upstream_entities(limit: int = 50, force: bool = False) -> dict:
    rows = _read_jsonl(RECONCILIATION_PATH)
    eligible = [r for r in rows if r.get("review_ready_for_human") and r.get("evidence_state") == "corroborated_in_vedabase"]
    # A complete passage map is intentional here: the review must inspect the
    # actual local text rather than trusting upstream labels or counts.
    passages = _load_passages()
    duplicate_names = Counter(str(r.get("canonical_name") or "").casefold() for r in eligible)
    eligible.sort(key=lambda r: (
        ENTITY_PRIORITY.get(r.get("target_entity_type"), 99),
        -int(r.get("book_count") or 0),
        -int(r.get("distinct_passage_count") or 0),
        str(r.get("id") or ""),
    ))
    selected = eligible[:limit]
    decisions = []
    status_counts = Counter()
    type_counts = Counter()
    for rank, row in enumerate(selected, 1):
        evidence, meta = _best_mention(row, passages)
        proposed_type, type_rationale = _infer_entity_type(row, evidence)
        valid = bool(meta.get("valid"))
        conflict = bool(row.get("identity_conflict")) or duplicate_names[str(row.get("canonical_name") or "").casefold()] > 1
        if not valid:
            identity_status = "unsupported_local_evidence"
            decision_status = "absent"
        elif conflict:
            identity_status = "ambiguous_local_identity"
            decision_status = "ambiguous"
        elif proposed_type != row.get("target_entity_type"):
            identity_status = "classification_mismatch_requires_review"
            decision_status = "supported_type_correction"
        else:
            identity_status = "locally_corroborated_candidate"
            decision_status = "supported_candidate"
        status_counts[decision_status] += 1
        type_counts[proposed_type] += 1
        evidence_rows = []
        for mention in (row.get("supporting_source_mentions") or [])[:3]:
            passage = passages.get(mention.get("passage_id"))
            valid_row, reason = _evidence_valid(mention, passage)
            item = dict(mention)
            item["validation_status"] = "valid" if valid_row else reason
            if passage:
                item["context_excerpt"] = _context(passage.get("content", ""), mention.get("span"))
                item["source_hash"] = passage.get("text_sha256")
            evidence_rows.append(item)
        decision = {
            "id": "entity-review:" + sha(str(row.get("id")))[:24],
            "candidate_id": row.get("vedabase_candidate_id"),
            "upstream_reconciliation_id": row.get("id"),
            "canonical_name": row.get("canonical_name"),
            "aliases": row.get("aliases") or [],
            "original_entity_type": row.get("target_entity_type"),
            "proposed_entity_type": proposed_type,
            "upstream_entity_id": row.get("upstream_entity_id"),
            "upstream_pack": row.get("upstream_pack"),
            "upstream_provenance": row.get("upstream_provenance"),
            "supporting_evidence": evidence_rows,
            "selected_evidence": evidence,
            "evidence_validation": meta,
            "identity_status": identity_status,
            "decision": decision_status,
            "classification_rationale": type_rationale,
            "identity_conflict": conflict,
            "review_status": "machine_reviewed_pending_human",
            "human_reviewed": False,
            "review_method": ENTITY_REVIEW_VERSION,
            "queue_rank": rank,
            "promotion_authorized": False,
        }
        decisions.append(decision)
    write_jsonl(ENTITY_REVIEW_PATH, decisions)
    return {
        "status": "completed_machine_context_review",
        "requested": limit,
        "eligible_reconciliation_rows": len(eligible),
        "examined": len(decisions),
        "decision_counts": dict(status_counts),
        "proposed_type_counts": dict(type_counts),
        "human_reviewed": False,
        "accepted_registry_changed": False,
        "output": str(ENTITY_REVIEW_PATH.relative_to(ROOT)),
        "input_sha256": _fingerprint(RECONCILIATION_PATH),
        "output_sha256": _fingerprint(ENTITY_REVIEW_PATH),
    }


def _load_upstream_labels() -> dict[str, dict]:
    labels: dict[str, dict] = {}
    if not UPSTREAM_ROOT.exists():
        return labels
    for path in sorted((UPSTREAM_ROOT / "packs").glob("*/alias_registry.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for entity in payload.get("entities", []):
            if entity.get("id"):
                labels[entity["id"]] = {
                    "id": entity["id"], "label": entity.get("label") or "",
                    "aliases": [a.get("a") for a in entity.get("aliases", []) if a.get("a")],
                    "kind": entity.get("kind"), "pack": path.parent.name,
                }
    return labels


def _local_candidate_index() -> tuple[list[dict], dict[tuple[str, str, str], list[dict]]]:
    rows = _read_jsonl(STRICT_CANDIDATES_PATH) + _read_jsonl(OPENWORLD_CANDIDATES_PATH)
    index: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for row in rows:
        q = row.get("qualifiers") or {}
        subject = _fold(str(q.get("subject_surface") or ""))
        object_ = _fold(str(q.get("object_surface") or ""))
        predicate = str(row.get("predicate") or "")
        if subject and object_ and predicate:
            index[(subject, predicate, object_)].append(row)
    return rows, index


def _endpoint_aliases(endpoint: str, labels: dict[str, dict], recon_by_upstream: dict[str, dict]) -> list[str]:
    record = labels.get(endpoint, {})
    row = recon_by_upstream.get(endpoint, {})
    values = [record.get("label", ""), *(record.get("aliases") or []), row.get("canonical_name", ""), *(row.get("aliases") or [])]
    seen = set()
    result = []
    for value in values:
        value = str(value or "").strip()
        folded = _fold(value)
        if not value or not folded or folded in COMMON_SURFACES or len(folded) < 3 or folded in seen:
            continue
        seen.add(folded)
        result.append(value)
    return result


def _collect_upstream_edges(limit: int, labels: dict[str, dict], recon_by_upstream: dict[str, dict]) -> list[dict]:
    files = []
    source_inventory = ROOT / "reports" / "visvarupa_source_inventory.json"
    if source_inventory.exists():
        payload = json.loads(source_inventory.read_text(encoding="utf-8"))
        for pack in payload.get("packs", []):
            files.extend(UPSTREAM_ROOT / path for path in pack.get("edge_files", []))
    else:
        files = list((UPSTREAM_ROOT / "packs").glob("*/edges/*.jsonl"))
    found = []
    seen = set()
    for path in sorted(set(files)):
        if not path.exists():
            continue
        try:
            handle = path.open(encoding="utf-8")
        except OSError:
            continue
        with handle:
            for line in handle:
                try:
                    edge = json.loads(line)
                except json.JSONDecodeError:
                    continue
                predicate = str(edge.get("p") or "")
                subject, object_ = edge.get("s"), edge.get("t")
                if predicate not in RELATION_PREDICATES or subject not in labels or object_ not in labels:
                    continue
                if subject not in recon_by_upstream and object_ not in recon_by_upstream:
                    continue
                key = (subject, predicate, object_)
                if key in seen:
                    continue
                # Upstream edges are hypotheses only; source locus/quote is
                # retained as provenance but never used as Vedabase evidence.
                seen.add(key)
                found.append({
                    "upstream_edge_id": "upstream-edge:" + sha("|".join(key))[:24],
                    "upstream_source_file": str(path.relative_to(ROOT.parent)),
                    "upstream_pack": path.parent.parent.name,
                    "subject": subject, "predicate": predicate, "object": object_,
                    "subject_label": labels[subject].get("label"),
                    "object_label": labels[object_].get("label"),
                    "upstream_provenance": {"basis": edge.get("basis"), "status": edge.get("status"),
                                             "why": edge.get("why"), "prov": edge.get("prov"),
                                             "props": edge.get("props")},
                })
    found.sort(key=lambda row: (RELATION_PRIORITY.get(row["predicate"], 99), row["upstream_pack"], row["subject"], row["object"]))
    return found[:limit]


def _build_local_surface_postings(aliases: set[str]) -> tuple[dict[str, set[str]], dict[str, dict]]:
    """Build one normalized corpus index for the small hypothesis alias set."""
    normalized_aliases = {_fold(value): value for value in aliases if len(_fold(value)) >= 3}
    if not normalized_aliases:
        return {}, {}
    pattern = re.compile(r"(?<![a-z0-9])(?:" + "|".join(
        re.escape(value) for value in sorted(normalized_aliases, key=len, reverse=True)
    ) + r")(?![a-z0-9])")
    postings: dict[str, set[str]] = defaultdict(set)
    passages: dict[str, dict] = {}
    with PASSAGES_PATH.open(encoding="utf-8") as handle:
        for line in handle:
            passage = json.loads(line)
            text = _fold(passage.get("content", ""))
            matched = {m.group(0) for m in pattern.finditer(text)}
            if not matched:
                continue
            passage_id = passage["id"]
            passages[passage_id] = passage
            for match in matched:
                postings[match].add(passage_id)
    return postings, passages


def _find_local_hypothesis_evidence(edge: dict, labels: dict[str, dict], recon_by_upstream: dict[str, dict],
                                    postings: dict[str, set[str]], passages: dict[str, dict],
                                    candidate_index: dict[tuple[str, str, str], list[dict]]) -> tuple[str, list[dict]]:
    subject_aliases = [_fold(v) for v in _endpoint_aliases(edge["subject"], labels, recon_by_upstream)]
    object_aliases = [_fold(v) for v in _endpoint_aliases(edge["object"], labels, recon_by_upstream)]
    cooccurring = set()
    for s in subject_aliases:
        for o in object_aliases:
            cooccurring.update(postings.get(s, set()) & postings.get(o, set()))
    mapped = PREDICATE_MAP.get(edge["predicate"])
    predicate_meta = _ontology_predicate_definition(mapped or "")
    inverse = str(predicate_meta.get("inverse") or "")
    symmetric = bool(predicate_meta.get("symmetric")) or predicate_meta.get("directionality") == "undirected"
    evidence = []
    exact_candidate = False
    negated = False
    for passage_id in sorted(cooccurring):
        passage = passages[passage_id]
        text = passage.get("content", "")
        folded = _fold(text)
        row_matches = []
        for s in subject_aliases:
            for o in object_aliases:
                # Candidate evidence must belong to the passage currently
                # being examined.  The previous implementation searched a
                # global endpoint index and could attach another passage's
                # quote to this context.
                direct = [row for row in candidate_index.get((s, mapped, o), [])
                          if row.get("source_passage_id") == passage_id]
                for row in direct:
                    row_matches.append((row, "direct"))
                # Reversal is valid only for ontology-declared symmetric
                # predicates.  Asymmetric predicates may use their declared
                # inverse, but only with the endpoints reversed and an
                # explicit inverse transformation.
                if symmetric:
                    reverse = [row for row in candidate_index.get((o, mapped, s), [])
                               if row.get("source_passage_id") == passage_id]
                    row_matches.extend((row, "symmetric_reverse") for row in reverse)
                elif inverse:
                    inverse_rows = [row for row in candidate_index.get((o, inverse, s), [])
                                    if row.get("source_passage_id") == passage_id]
                    row_matches.extend((row, "inverse_transformed") for row in inverse_rows)
        if row_matches:
            for row, orientation in row_matches[:2]:
                ev = row.get("evidence") or {}
                sp = ev.get("span") or [0, 0]
                quote = ev.get("quote") or ""
                evidence_ok, evidence_reason = _evidence_valid({
                    "span": sp, "quote": quote, "text_sha256": ev.get("text_sha256"),
                }, passage)
                if not evidence_ok:
                    # Keep a trace of the rejected row for audit, but never
                    # count it as support for the upstream hypothesis.
                    evidence.append({"passage_id": passage_id, "source_url": passage.get("url"),
                                     "section_type": passage.get("section_type"),
                                     "source_hash": passage.get("text_sha256"),
                                     "candidate_id": row.get("id"),
                                     "candidate_predicate": row.get("predicate"),
                                     "quote": quote, "span": sp,
                                     "local_evidence_status": "candidate_evidence_rejected",
                                     "validation_reason": evidence_reason})
                    continue
                exact_candidate = True
                context = _context(text, sp, 280)
                negated = negated or bool((row.get("qualifiers") or {}).get("negated")) or bool(NEGATED.search(context))
                evidence.append({"passage_id": passage_id, "source_url": passage.get("url"),
                                 "section_type": passage.get("section_type"), "source_hash": passage.get("text_sha256"),
                                 "candidate_id": row.get("id"), "candidate_predicate": row.get("predicate"),
                                 "quote": quote, "span": sp, "context_excerpt": context,
                                 "local_evidence_status": "candidate_exact_pattern",
                                 "orientation": orientation,
                                 "inverse_predicate": inverse if orientation == "inverse_transformed" else None})
        else:
            # Co-occurrence is useful search evidence, but never promoted as a
            # relationship.  Retain the context so a reviewer can adjudicate.
            first_s = next((folded.find(s) for s in subject_aliases if folded.find(s) >= 0), 0)
            first_o = next((folded.find(o) for o in object_aliases if folded.find(o) >= 0), 0)
            anchor = min(x for x in (first_s, first_o) if x >= 0) if any(x >= 0 for x in (first_s, first_o)) else 0
            evidence.append({"passage_id": passage_id, "source_url": passage.get("url"),
                             "section_type": passage.get("section_type"), "source_hash": passage.get("text_sha256"),
                             "quote": text[max(0, anchor - 120):min(len(text), anchor + 420)],
                             "context_excerpt": _context(text, [anchor, anchor], 280),
                             "local_evidence_status": "cooccurrence_only"})
        if len(evidence) >= 3:
            break
    if exact_candidate and not negated:
        status = "supported_candidate"
    elif exact_candidate and negated:
        status = "ambiguous_or_negated"
    elif evidence:
        status = "ambiguous_cooccurrence"
    else:
        status = "absent_from_local_corpus_search"
    return status, evidence[:3]


def review_upstream_relationships(limit: int = 50, force: bool = False) -> dict:
    recon = _read_jsonl(RECONCILIATION_PATH)
    recon_by_upstream = {r.get("upstream_entity_id"): r for r in recon if r.get("upstream_entity_id")}
    labels = _load_upstream_labels()
    edges = _collect_upstream_edges(limit, labels, recon_by_upstream)
    aliases = set()
    for edge in edges:
        aliases.update(_endpoint_aliases(edge["subject"], labels, recon_by_upstream))
        aliases.update(_endpoint_aliases(edge["object"], labels, recon_by_upstream))
    postings, passages = _build_local_surface_postings(aliases)
    _, candidate_index = _local_candidate_index()
    decisions = []
    status_counts = Counter()
    for rank, edge in enumerate(edges, 1):
        status, evidence = _find_local_hypothesis_evidence(edge, labels, recon_by_upstream, postings, passages, candidate_index)
        status_counts[status] += 1
        decisions.append({
            **edge,
            "id": edge["upstream_edge_id"],
            "queue_rank": rank,
            "local_review_status": status,
            "local_evidence": evidence,
            "review_method": HYPOTHESIS_REVIEW_VERSION,
            "upstream_evidence_is_not_vedabase_evidence": True,
            "promotion_authorized": False,
            "human_reviewed": False,
            "review_status": "machine_reviewed_pending_human",
        })
    write_jsonl(HYPOTHESIS_PATH, decisions)
    return {
        "status": "completed_upstream_hypothesis_review",
        "requested": limit,
        "evaluated": len(decisions),
        "status_counts": dict(status_counts),
        "supporting_local_candidates": status_counts.get("supported_candidate", 0),
        "upstream_edges_imported": 0,
        "upstream_assertions_promoted": 0,
        "output": str(HYPOTHESIS_PATH.relative_to(ROOT)),
        "input_sha256": _fingerprint(ROOT / "reports" / "visvarupa_source_inventory.json"),
        "output_sha256": _fingerprint(HYPOTHESIS_PATH),
    }


def _load_mentions() -> dict[str, list[dict]]:
    result: dict[str, list[dict]] = defaultdict(list)
    if not MENTIONS_PATH.exists():
        return result
    with MENTIONS_PATH.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            result[row.get("passage_id")].extend(row.get("mentions") or [])
    return result


def _load_entity_types() -> dict[str, str]:
    result = {}
    for row in _read_jsonl(ENTITIES_PATH):
        if row.get("id"):
            result[row["id"]] = row.get("type") or row.get("entity_type") or ""
    # graph/entities includes source/bibliographic nodes too; accepted registry
    # records supply a stable fallback for seed entities.
    for row in _read_jsonl(ROOT / "registry" / "accepted.jsonl"):
        if row.get("id"):
            result.setdefault(row["id"], row.get("entity_type") or row.get("type") or "")
    return result


def _unknown_entity_candidates(passage: dict, relationship_rows: list[dict], accepted_aliases: set[str]) -> list[dict]:
    text = passage.get("content", "")
    output = []
    # Explicit appositives are high-value unknown-entity opportunities.  The
    # grammar is intentionally narrow and retains the exact source clause.
    # Do not compile these expressions case-insensitively.  The initial
    # version did so and consequently treated lower-case prose ("was the",
    # "when the") as named entities.  A capitalized token is a necessary,
    # though not sufficient, name signal here; uncertain cases remain absent
    # rather than being fabricated candidates.
    name_token = r"[A-ZÀ-ÖØ-ÞŚŠŽ][\wÀ-ÖØ-öø-ÿĀ-žḌḍṚṛŚśŠšŽžṅñ’'’-]*"
    name = rf"{name_token}(?:\s+{name_token}){{0,4}}"
    patterns = [
        re.compile(rf"(?P<child>{name})\s*,?\s+(?:the\s+)?(?:son|daughter|child)\s+of\s+(?P<parent>{name})"),
        re.compile(rf"(?P<parent>{name})\s*,?\s+(?:the\s+)?(?:father|mother|parent)\s+of\s+(?P<child>{name})"),
    ]
    for pattern in patterns:
        for match in pattern.finditer(text):
            for label, span in (("child", match.span("child")), ("parent", match.span("parent"))):
                surface = re.sub(r"\s+", " ", match.group(label)).strip(" ,;:()[]{}\"")
                tokens = surface.split()
                stop_tokens = {"the", "a", "an", "when", "was", "were", "is", "are", "such", "as", "of", "by", "to",
                               # Ordinal/appositive descriptors are not
                               # personality identities (e.g. "Third son of
                               # Pāṇḍu" names Arjuna, not an entity Third).
                               "first", "second", "third", "fourth", "fifth", "sixth", "seventh",
                               "eighth", "ninth", "tenth"}
                if re.fullmatch(r"(?:\d+(?:st|nd|rd|th))", _fold(surface)):
                    continue
                # Titles/appositive lead-ins are not new identities.  Compare
                # both the complete surface and its title-stripped form with
                # the accepted/candidate registry before creating an unknown.
                stripped = re.sub(r"^(?:śrī|sri|śrīmatī|srimati|lord|king|queen|mahārāja|maharaja|addressing)\s+", "", surface, flags=re.I)
                stripped_fold = _fold(stripped)
                if (not surface or _fold(surface) in accepted_aliases or stripped_fold in accepted_aliases
                        or len(_fold(surface)) < 4
                        or any(token.casefold() in stop_tokens for token in tokens)
                        or not any(token[:1].isupper() for token in tokens)):
                    continue
                start, end = span
                clause_start = max(0, match.start() - 80)
                clause_end = min(len(text), match.end() + 80)
                quote = text[clause_start:clause_end]
                entity_id = "candidate:direct-agent:" + sha(_fold(surface) + "|" + passage["id"])[:24]
                output.append({
                    "id": entity_id, "canonical_name": surface, "label": surface,
                    "entity_type": "Personality", "type": "Personality",
                    "candidate_state": "unknown_entity_candidate",
                    "discovery_method": "coding_agent_direct_appositive",
                    "source_passage_id": passage["id"], "source_url": passage.get("url"),
                    "section_type": passage.get("section_type"), "source_hash": passage.get("text_sha256"),
                    "evidence": {"span": [start, end], "quote": text[start:end],
                                 "context_quote": quote, "text_sha256": passage.get("text_sha256")},
                    "review_status": "pending_review", "promotion_authorized": False,
                    "verification_status": "candidate_evidence_span_validated",
                    "identity_status": "unresolved_new_surface",
                })
    unique = {}
    for row in output:
        unique[row["id"]] = row
    return list(unique.values())


def run_direct_batch(book: str, limit: int, passages: dict[str, dict], mention_by_passage: dict[str, list[dict]],
                     entity_types: dict[str, str], accepted_aliases: set[str], existing_ids: set[str]) -> tuple[list[dict], list[dict], dict]:
    from semantic_relationships import _extract_passage
    existing_candidate_passages = {
        row.get("source_passage_id")
        for row in _read_jsonl(STRICT_CANDIDATES_PATH)
        if f":{book}:" in str(row.get("source_passage_id") or "")
    }
    selected = []
    for passage in passages.values():
        if f":{book}:" not in passage.get("id", ""):
            continue
        if not DIRECT_TRIGGER.search(passage.get("content", "")):
            continue
        mentions = mention_by_passage.get(passage["id"], [])
        if not any(m.get("status") == "resolved" and m.get("entity_id") for m in mentions):
            continue
        score = 0
        # Start from already evidence-bearing local candidates so the direct
        # agent reads substantive relationship passages in every requested
        # book, then fill the bounded batch with additional trigger passages.
        if passage["id"] in existing_candidate_passages:
            score += 100
        if passage.get("section_type") in {"translation", "prose", "chapter_summary"}:
            score += 4
        if passage.get("section_type") == "purport":
            score += 2
        if re.search(r"\b(?:disciple|teacher|guru|instructed|taught|devotee of|son of|daughter of)\b", passage.get("content", ""), re.I):
            score += 5
        selected.append((score, passage["id"], passage))
    selected.sort(key=lambda item: (-item[0], item[1]))
    selected = [item[2] for item in selected[:limit]]
    relationships = []
    entities = []
    per_passage = []
    for passage in selected:
        mentions = mention_by_passage.get(passage["id"], [])
        extracted, stats = _extract_passage(passage, mentions, entity_types)
        accepted_rows = []
        for row in extracted:
            row = dict(row)
            row["id"] = "candidate-direct-agent-relationship:" + sha(row.get("id", ""))[:24]
            row["extraction_method"] = DIRECT_REVIEW_VERSION
            row["review_status"] = "pending_review"
            row["promotion_authorized"] = False
            row["human_reviewed"] = False
            row["agent_assessment"] = "supported_candidate" if not (row.get("qualifiers") or {}).get("negated") else "ambiguous_or_negated"
            row["agent_context_read"] = True
            row["existing_candidate_id"] = row.get("qualifiers", {}).get("original_candidate_id")
            accepted_rows.append(row)
        unknown = _unknown_entity_candidates(passage, accepted_rows, accepted_aliases)
        relationships.extend(accepted_rows)
        entities.extend(unknown)
        per_passage.append({"passage_id": passage["id"], "relationship_rows": len(accepted_rows),
                            "unknown_entity_rows": len(unknown), "extractor_stats": stats,
                            "source_hash": passage.get("text_sha256")})
    relationships = {row["id"]: row for row in relationships}
    entities = {row["id"]: row for row in entities}
    return list(relationships.values()), list(entities.values()), {
        "book": book, "requested_passages": limit, "selected_passages": len(selected),
        "relationship_candidates": len(relationships), "unknown_entity_candidates": len(entities),
        "passages": per_passage, "method": DIRECT_REVIEW_VERSION,
    }


def _accepted_aliases() -> set[str]:
    values = set()
    # Include already-discovered candidate aliases as well as accepted seeds:
    # direct-agent discovery must not relabel an existing candidate as a new
    # identity merely because it appears with an honorific.
    registry_paths = [ROOT / "registry" / "accepted.jsonl", ROOT / "registry" / "candidate_entities.jsonl",
                      ROOT / "registry" / "upstream_candidates.jsonl"]
    for path in registry_paths:
        for row in _read_jsonl(path):
            for value in [row.get("canonical_name"), row.get("label"), *(row.get("aliases") or []),
                          *(row.get("original_spellings") or [])]:
                folded = _fold(str(value or ""))
                if folded:
                    values.add(folded)
    return values


def run(limit_entities: int = 50, limit_hypotheses: int = 50, direct_batch_size: int = 25,
        force: bool = False) -> dict:
    started = time.perf_counter()
    entity_result = review_upstream_entities(limit_entities, force=force)
    hypothesis_result = review_upstream_relationships(limit_hypotheses, force=force)
    passages = _load_passages()
    mention_by_passage = _load_mentions()
    entity_types = _load_entity_types()
    accepted_aliases = _accepted_aliases()
    existing_ids = {row.get("id") for row in _read_jsonl(STRICT_CANDIDATES_PATH)}
    batch_results = []
    all_relationships = []
    all_entities = []
    for book in ("bg", "sb", "cc"):
        rels, ents, result = run_direct_batch(book, direct_batch_size, passages, mention_by_passage,
                                              entity_types, accepted_aliases, existing_ids)
        batch_results.append(result)
        all_relationships.extend(rels)
        all_entities.extend(ents)
        write_jsonl(ROOT / "graph" / "candidates" / f"direct_agent_{book}.jsonl", rels)
        write_jsonl(ROOT / "graph" / "candidates" / f"direct_agent_{book}_entities.jsonl", ents)
    # Stable, deduplicated consolidated candidate views.  These are not added
    # to graph/assertions.jsonl; the normal review/compiler boundary remains.
    all_relationships = list({row["id"]: row for row in all_relationships}.values())
    all_entities = list({row["id"]: row for row in all_entities}.values())
    write_jsonl(DIRECT_RELATIONSHIP_PATH, all_relationships)
    write_jsonl(DIRECT_ENTITY_PATH, all_entities)
    # Report semantic coverage as both evidence occurrences and distinct
    # normalized triplets.  A single triplet may legitimately occur in many
    # passages; those occurrences must remain available for evidence review,
    # while the unique-triplet count prevents repeated mentions from being
    # mistaken for additional knowledge.
    unique_triplets = {
        (row.get("subject"), row.get("predicate"), row.get("object"))
        for row in all_relationships
        if row.get("subject") and row.get("predicate") and row.get("object")
    }
    evidence_valid = 0
    evidence_invalid = 0
    for row in all_relationships:
        evidence = row.get("evidence") or {}
        passage = passages.get(row.get("source_passage_id"))
        valid, _ = _evidence_valid(evidence, passage)
        if valid:
            evidence_valid += 1
        else:
            evidence_invalid += 1
    accepted_semantic_predicates = RELATION_PREDICATES | {
        "DEVOTEE_OF", "INSTRUCTS", "MANIFESTATION_OF", "OCCURRED_AT",
        "PARTICIPATES_IN", "CAUSES",
    }
    accepted_graph_triplets = set()
    accepted_graph_path = ROOT / "graph" / "assertions.jsonl"
    if accepted_graph_path.exists():
        for row in _read_jsonl(accepted_graph_path):
            if row.get("predicate") in accepted_semantic_predicates:
                accepted_graph_triplets.add((row.get("subject"), row.get("predicate"), row.get("object")))
    cumulative_triplets = accepted_graph_triplets | unique_triplets
    checkpoint = {
        "version": VERSION, "completed_at": time.time(),
        "inputs": {"corpus_sha256": _fingerprint(PASSAGES_PATH), "mentions_sha256": _fingerprint(MENTIONS_PATH),
                   "reconciliation_sha256": _fingerprint(RECONCILIATION_PATH),
                   "strict_candidates_sha256": _fingerprint(STRICT_CANDIDATES_PATH)},
        "outputs": {"entity_reviews_sha256": _fingerprint(ENTITY_REVIEW_PATH),
                    "hypotheses_sha256": _fingerprint(HYPOTHESIS_PATH),
                    "direct_relationships_sha256": _fingerprint(DIRECT_RELATIONSHIP_PATH),
                    "direct_entities_sha256": _fingerprint(DIRECT_ENTITY_PATH)},
        "completed_batches": [r["book"] for r in batch_results],
    }
    write_json(CHECKPOINT_PATH, checkpoint)
    report = {
        "version": VERSION, "status": "completed_candidate_only_semantic_production",
        "runtime_seconds": round(time.perf_counter() - started, 3),
        "entity_review": entity_result,
        "relationship_hypotheses": hypothesis_result,
        "direct_batches": batch_results,
        "direct_totals": {"relationship_candidates": len(all_relationships),
                          "unique_triplets": len(unique_triplets),
                          "unique_cumulative_semantic_relationships": len(cumulative_triplets),
                          "evidence_occurrences": len(all_relationships),
                          "evidence_rows_validated": evidence_valid,
                          "evidence_rows_invalid": evidence_invalid,
                          "unknown_entity_candidates": len(all_entities),
                          "event_candidates": 0,
                          "books_completed": [r["book"] for r in batch_results]},
        "semantic_outcomes": {
            "entities_reviewed": entity_result.get("examined", 0),
            "corrected_entity_classifications": entity_result.get("decision_counts", {}).get("supported_type_correction", 0),
            "supported_identity_candidates": entity_result.get("decision_counts", {}).get("supported_candidate", 0),
            "ambiguous_identity_candidates": entity_result.get("decision_counts", {}).get("ambiguous", 0),
            "relationship_hypotheses_evaluated": hypothesis_result.get("evaluated", 0),
            "new_relationship_candidates": len(all_relationships),
            "new_unique_triplets": len(unique_triplets),
            "new_entity_candidates": len(all_entities),
            "new_event_candidates": 0,
            "unique_cumulative_semantic_relationships": len(cumulative_triplets),
            "evidence_rows_validated": evidence_valid,
            "evidence_rows_invalid": evidence_invalid,
        },
        "accepted_graph_changed": False,
        "upstream_assertions_imported": False,
        "model_provider": "local_coding_agent_deterministic_source_review",
        "remote_inference_used": False,
        "human_or_scholarly_reviewed": False,
        "promotion_authorized": False,
        "outputs": {"entity_reviews": str(ENTITY_REVIEW_PATH.relative_to(ROOT)),
                    "relationship_hypotheses": str(HYPOTHESIS_PATH.relative_to(ROOT)),
                    "direct_relationships": str(DIRECT_RELATIONSHIP_PATH.relative_to(ROOT)),
                    "direct_entities": str(DIRECT_ENTITY_PATH.relative_to(ROOT)),
                    "checkpoint": str(CHECKPOINT_PATH.relative_to(ROOT))},
        "limitations": [
            "All machine-reviewed entity and relationship rows remain pending human or qualified scholarly review.",
            "Upstream Viśvarūpa edges are hypotheses and are never used as Vedabase evidence.",
            "The direct batches use deterministic local source patterns and exact spans; they do not assert theological truth.",
            "No accepted assertion or accepted seed registry row was modified.",
        ],
    }
    write_json(REPORT_PATH, report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--entity-limit", type=int, default=50)
    parser.add_argument("--hypothesis-limit", type=int, default=50)
    parser.add_argument("--batch-size", type=int, default=25)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    print(json.dumps(run(args.entity_limit, args.hypothesis_limit, args.batch_size, args.force), ensure_ascii=True))
