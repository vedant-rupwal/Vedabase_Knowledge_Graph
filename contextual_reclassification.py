"""Produce evidence-bound type reclassification groups for high-value candidates.

This is a review artifact only.  It groups existing candidate identities that
share a high-value surface, preserves every candidate ID and exact source
mention, and proposes a contextual type without merging or promoting records.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
import unicodedata
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parent
CANDIDATE_PATH = ROOT / "registry" / "candidate_entities.jsonl"
PASSAGE_PATH = ROOT / "corpus" / "passages.jsonl"
OUTPUT_PATH = ROOT / "registry" / "contextual_reclassifications.jsonl"
REPORT_PATH = ROOT / "reports" / "contextual_reclassification.json"
RULE_VERSION = "deterministic-contextual-reclassification-v1"

TARGETS = {
    "Parīkṣit": "Personality",
    "Devahūti": "Personality",
    "Devakī": "Personality",
    "Balarāma": "Personality",
    "Rādhārāṇī": "Personality",
    "Prajāpati Dakṣa": "Personality",
    "Sāndīpani Muni": "Personality",
    "Gadādhara Paṇḍita": "Personality",
    "Satyabhāmā": "Personality",
    "Śrutadeva": "Personality",
    "Muṣṭika": "Personality",
    "Daṇḍakāraṇya": "Place",
}


def _sha(value: str | bytes) -> str:
    if isinstance(value, str):
        value = value.encode("utf-8")
    return hashlib.sha256(value).hexdigest()


def _norm(value: str | None) -> str:
    text = unicodedata.normalize("NFKD", value or "").casefold()
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^\w]+", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def run() -> dict:
    started = time.perf_counter()
    candidates = _read_jsonl(CANDIDATE_PATH)
    passages = {row.get("id"): row for row in _read_jsonl(PASSAGE_PATH)}
    groups = []
    valid_mentions = 0
    invalid_mentions = 0
    type_conflicts = Counter()

    for target, proposed_type in TARGETS.items():
        target_norm = _norm(target)
        matched = []
        for candidate in candidates:
            surfaces = [candidate.get("canonical_name"), candidate.get("label"),
                        *(candidate.get("aliases") or [])]
            if not any(target_norm and target_norm in _norm(surface) for surface in surfaces):
                continue
            mentions = []
            seen_mentions = set()
            for mention in candidate.get("supporting_source_mentions") or []:
                passage = passages.get(mention.get("passage_id"))
                span = mention.get("span")
                quote = mention.get("quote")
                exact = bool(passage and isinstance(span, list) and len(span) == 2 and
                             0 <= span[0] <= span[1] <= len(passage.get("content", "")) and
                             passage["content"][span[0]:span[1]] == quote and
                             passage.get("text_sha256") == mention.get("text_sha256"))
                valid_mentions += int(exact)
                invalid_mentions += int(not exact)
                key = (mention.get("passage_id"), tuple(span or []), quote)
                if key in seen_mentions:
                    continue
                seen_mentions.add(key)
                mentions.append({
                    **mention,
                    "evidence_validation": {
                        "valid": exact,
                        "passage_present": bool(passage),
                        "span_quote_exact": bool(passage and isinstance(span, list) and len(span) == 2 and
                                                        passage.get("content", "")[span[0]:span[1]] == quote)
                        if passage and isinstance(span, list) and len(span) == 2 else False,
                        "text_hash_matches": bool(passage and passage.get("text_sha256") == mention.get("text_sha256")),
                    },
                })
            existing_type = candidate.get("entity_type", candidate.get("type"))
            if existing_type != proposed_type:
                type_conflicts[existing_type or "unknown"] += 1
            matched.append({
                "candidate_id": candidate.get("id"),
                "canonical_name": candidate.get("canonical_name"),
                "aliases": candidate.get("aliases") or [],
                "existing_entity_type": existing_type,
                "candidate_state": candidate.get("candidate_state", candidate.get("status")),
                "discovery_methods": candidate.get("discovery_methods") or [],
                "upstream_provenance": candidate.get("provenance") or [],
                "supporting_source_mentions": mentions,
                "mention_count": len(mentions),
            })
        matched.sort(key=lambda row: row.get("candidate_id") or "")
        group_id = "reclassification:" + _sha(target_norm)[:24]
        existing_types = sorted({row.get("existing_entity_type") for row in matched if row.get("existing_entity_type")})
        variant_names = sorted({row.get("canonical_name") for row in matched
                                if row.get("canonical_name") and _norm(row.get("canonical_name")) != target_norm})
        groups.append({
            "id": group_id,
            "canonical_surface": target,
            "normalized_surface": target_norm,
            "proposed_entity_type": proposed_type,
            "candidate_ids": [row["candidate_id"] for row in matched if row.get("candidate_id")],
            "candidate_count": len(matched),
            "candidate_identities": matched,
            "ambiguity_status": "multiple_candidate_identities_preserved" if len(matched) > 1 else "single_candidate_identity_pending_review",
            "type_conflict_status": "existing_types_conflict_with_proposal" if any(
                row.get("existing_entity_type") != proposed_type for row in matched
            ) else "existing_types_agree_with_proposal",
            "ambiguity_notes": [
                "Candidate identities are not merged; each ID remains independently reviewable.",
                f"Existing candidate types observed: {', '.join(existing_types) if existing_types else 'none'}.",
                "Honorific, possessive, compound and contextual surfaces require passage-level adjudication."
                if variant_names else "No non-exact surface variants were found in the selected candidate group.",
                f"Surface variants retained separately: {', '.join(variant_names[:20])}."
                if variant_names else "",
            ],
            "review_status": "pending_review",
            "promotion_authorized": False,
            "merge_authorized": False,
            "discovery_method": RULE_VERSION,
            "evidence_policy": "exact_candidate_mentions_preserved_and_validated_against_canonical_passages",
        })

    _write_jsonl(OUTPUT_PATH, groups)
    report = {
        "version": RULE_VERSION,
        "status": "contextual_reclassification_candidates_ready",
        "target_count": len(TARGETS),
        "groups_with_candidates": sum(bool(row["candidate_count"]) for row in groups),
        "candidate_identity_rows": sum(row["candidate_count"] for row in groups),
        "distinct_candidate_ids": len({candidate_id for row in groups for candidate_id in row["candidate_ids"]}),
        "valid_evidence_mentions": valid_mentions,
        "invalid_evidence_mentions": invalid_mentions,
        "type_conflict_counts": dict(type_conflicts),
        "proposed_type_counts": dict(Counter(row["proposed_entity_type"] for row in groups)),
        "output_path": str(OUTPUT_PATH.relative_to(ROOT)),
        "candidate_registry_sha256": _sha(CANDIDATE_PATH.read_bytes()) if CANDIDATE_PATH.exists() else None,
        "corpus_sha256": _sha(PASSAGE_PATH.read_bytes()) if PASSAGE_PATH.exists() else None,
        "runtime_seconds": round(time.perf_counter() - started, 3),
        "promotion_authorized": False,
        "limitations": [
            "The artifact proposes contextual types; it does not mutate accepted or candidate registries.",
            "Shared surfaces, honorific variants and upstream records remain separate candidate identities until review.",
            "Evidence validation checks exact local passage spans and hashes; it is not independent theological adjudication.",
        ],
    }
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.parse_args()
    print(json.dumps(run(), ensure_ascii=False, indent=2))
