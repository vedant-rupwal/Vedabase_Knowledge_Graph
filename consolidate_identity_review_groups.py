"""Consolidate unresolved source mentions into contextual review groups.

Grouping is deterministic and review-only.  It preserves every unresolved
mention, exact source span/hash and candidate identity; it does not resolve or
promote any entity.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import task_exchange
from pipeline import write_json, write_jsonl


ROOT = Path(__file__).resolve().parent
REVIEW_ROOT = ROOT / "graph" / "review"
DEFAULT_OUTPUT = ROOT / "registry" / "contextual_identity_review_groups.jsonl"
DEFAULT_REPORT = ROOT / "reports" / "contextual_identity_review_groups.json"


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines()
            if line.strip()]


def _fold(value: Any) -> str:
    value = unicodedata.normalize("NFKD", str(value or "")).casefold()
    return "".join(ch for ch in value if not unicodedata.combining(ch)).strip()


def _book(passage_id: str) -> str:
    match = re.search(r":(bg|sb|cc|noi|kb|nod|iso|sc|ssr|tlc|tqk|tlk|rkd|mbk):", passage_id,
                     re.IGNORECASE)
    return match.group(1).lower() if match else "unknown"


def _candidate_index() -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    for name in ("accepted.jsonl", "candidate_entities.jsonl", "unresolved.jsonl"):
        for row in _read_jsonl(ROOT / "registry" / name):
            if row.get("id") and row["id"] not in index:
                index[str(row["id"])] = {
                    "id": row["id"],
                    "canonical_name": row.get("canonical_name") or row.get("label"),
                    "entity_type": row.get("entity_type") or row.get("type"),
                    "status": row.get("status") or row.get("candidate_state"),
                    "verification_status": row.get("verification_status"),
                }
    return index


def _mention_rows() -> list[dict[str, Any]]:
    """Load each unresolved mention once, retaining semantic identity rows."""

    rows: dict[str, dict[str, Any]] = {}
    for row in _read_jsonl(REVIEW_ROOT / "unresolved_mentions.jsonl"):
        if row.get("id"):
            rows[str(row["id"])] = dict(row)
    # This smaller semantic queue can contain identities that were not emitted
    # by the alias resolver.  Add it without duplicating mention IDs.
    for row in _read_jsonl(REVIEW_ROOT / "semantic_unresolved_identities.jsonl"):
        if row.get("id") and str(row["id"]) not in rows:
            rows[str(row["id"])] = {
                "id": row["id"],
                "candidate_entity_ids": row.get("candidate_entity_ids", []),
                "normalized": _fold(row.get("surface")),
                "passage_id": row.get("passage_id"),
                "resolution": "unresolved_identity",
                "resolution_reason": row.get("reason"),
                "span": row.get("span"),
                "status": row.get("status", "unresolved"),
                "surface": row.get("surface"),
                "context": row.get("context"),
            }
    return list(rows.values())


def _enrich(row: dict[str, Any], passages: dict[str, dict[str, Any]],
            candidates: dict[str, dict[str, Any]]) -> dict[str, Any]:
    result = dict(row)
    passage_id = str(row.get("passage_id") or "")
    passage = passages.get(passage_id)
    span = row.get("span") or []
    if passage and isinstance(span, list) and len(span) == 2:
        start, end = int(span[0]), int(span[1])
        content = str(passage.get("content") or "")
        if 0 <= start <= end <= len(content):
            result["evidence_quote"] = content[start:end]
            result["context_excerpt"] = content[max(0, start - 180):min(len(content), end + 180)]
        result["source_hash"] = passage.get("text_sha256")
        result["source_url"] = passage.get("url")
        result["section_type"] = passage.get("section_type")
        result["reference"] = passage.get("reference") or passage.get("canonical_ref")
        result["book"] = _book(passage_id)
    else:
        result["book"] = _book(passage_id)
    result["candidate_entities"] = [candidates.get(str(cid), {"id": cid})
                                     for cid in (row.get("candidate_entity_ids") or [])]
    result["evidence_validated_locally"] = bool(
        passage and result.get("source_hash") and isinstance(span, list) and len(span) == 2
    )
    return result


def consolidate(output_path: Path = DEFAULT_OUTPUT,
                report_path: Path = DEFAULT_REPORT) -> dict[str, Any]:
    passages = task_exchange._load_passages()
    candidates = _candidate_index()
    mentions = [_enrich(row, passages, candidates) for row in _mention_rows()]
    groups: dict[tuple[str, tuple[str, ...]], list[dict[str, Any]]] = defaultdict(list)
    for row in mentions:
        normalized = _fold(row.get("normalized") or row.get("surface"))
        ids = tuple(sorted(str(value) for value in (row.get("candidate_entity_ids") or []) if value))
        groups[(normalized, ids)].append(row)

    output_rows = []
    valid_evidence = 0
    for (normalized, candidate_ids), items in sorted(groups.items()):
        group_id = "identity-review:" + hashlib.sha256(
            json.dumps([normalized, list(candidate_ids)], ensure_ascii=False).encode("utf-8")
        ).hexdigest()[:24]
        books = sorted({str(item.get("book")) for item in items if item.get("book")})
        passage_ids = sorted({str(item.get("passage_id")) for item in items if item.get("passage_id")})
        sections = sorted({str(item.get("section_type")) for item in items if item.get("section_type")})
        evidence_count = sum(bool(item.get("evidence_validated_locally")) for item in items)
        valid_evidence += evidence_count
        output_rows.append({
            "id": group_id,
            "normalized_alias": normalized,
            "surface_forms": sorted({str(item.get("surface") or "") for item in items}),
            "candidate_entity_ids": list(candidate_ids),
            "candidate_entities": [candidates.get(cid, {"id": cid}) for cid in candidate_ids],
            "identity_status": "multi_candidate_alias_conflict" if len(candidate_ids) > 1
                               else "single_candidate_context_review",
            "review_status": "unresolved_contextual_review",
            "promotion_authorized": False,
            "mention_count": len(items),
            "distinct_passage_count": len(passage_ids),
            "book_slugs": books,
            "section_types": sections,
            "resolution_reasons": dict(Counter(str(item.get("resolution_reason") or "unknown")
                                                for item in items)),
            "evidence_validated_count": evidence_count,
            "evidence_unvalidated_count": len(items) - evidence_count,
            "mentions": items,
        })

    write_jsonl(output_path, output_rows)
    report = {
        "version": "contextual-identity-review-groups-v1",
        "status": "complete",
        "output": str(output_path.relative_to(ROOT)).replace("\\", "/"),
        "group_count": len(output_rows),
        "mention_count": len(mentions),
        "multi_candidate_group_count": sum(len(row["candidate_entity_ids"]) > 1 for row in output_rows),
        "single_candidate_group_count": sum(len(row["candidate_entity_ids"]) <= 1 for row in output_rows),
        "distinct_alias_count": len({row["normalized_alias"] for row in output_rows}),
        "distinct_passage_count": len({row.get("passage_id") for row in mentions if row.get("passage_id")}),
        "evidence_validated_count": valid_evidence,
        "evidence_unvalidated_count": len(mentions) - valid_evidence,
        "candidate_entity_index_size": len(candidates),
        "promotion_authorized": False,
        "graph_compilation": "not_run",
        "source_files": [
            "graph/review/unresolved_mentions.jsonl",
            "graph/review/semantic_unresolved_identities.jsonl",
        ],
    }
    write_json(report_path, report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--report", default=str(DEFAULT_REPORT))
    args = parser.parse_args()
    resolve = lambda value: Path(value) if Path(value).is_absolute() else ROOT / value
    report = consolidate(resolve(args.output), resolve(args.report))
    print(json.dumps({k: report[k] for k in (
        "status", "group_count", "mention_count", "multi_candidate_group_count",
        "evidence_validated_count")}, sort_keys=True))


if __name__ == "__main__":
    main()
