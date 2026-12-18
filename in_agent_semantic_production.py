"""Continuous, source-grounded in-agent semantic extraction.

This module owns workflow state only. Historical interpretations and new
agent readings live in JSONL data files; Python claims passages, binds task
identities, validates returned structured readings and materializes candidate
rows. It never fabricates an interpretation for an unread passage.
"""
from __future__ import annotations

import json
import re
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from pipeline import sha, write_json, write_jsonl
from task_exchange import (
    RESULT_LEDGER_PATH,
    _load_passages,
    _passage_hash,
    _upstream_hint_index,
    import_results,
    validate_result,
)

ROOT = Path(__file__).resolve().parent
DATA_ROOT = ROOT / "data" / "in_agent_semantic"
TASK_ROOT = ROOT / "cache" / "in_agent_semantic"
TASK_LEDGER_PATH = TASK_ROOT / "task_ledger.jsonl"
TASK_MANIFEST_PATH = TASK_ROOT / "tasks.jsonl"
RAW_RESULTS_PATH = ROOT / "graph" / "candidates" / "in_agent_semantic_raw_results.jsonl"
VALIDATED_RESULTS_PATH = ROOT / "graph" / "candidates" / "in_agent_semantic_validated_results.jsonl"
CHECKPOINT_PATH = ROOT / "reports" / "in_agent_semantic_checkpoint.json"
REPORT_PATH = ROOT / "reports" / "in_agent_semantic_production.json"
RUN_HISTORY_PATH = ROOT / "reports" / "in_agent_semantic_runs.jsonl"
HISTORICAL_RESULTS_PATH = DATA_ROOT / "historical_results.jsonl"
AGENT_READINGS_PATH = DATA_ROOT / "agent_readings.jsonl"
AGENT_CORRECTIONS_PATH = DATA_ROOT / "agent_reading_corrections.jsonl"
DYNAMIC_CONFIG_PATH = DATA_ROOT / "selection_config.json"

PROMPT_VERSION = "in-agent-semantic-v2-dynamic"
LEGACY_PROMPT_VERSION = "in-agent-semantic-v1"
SCHEMA_VERSION = "portable-semantic-extraction-v1"
EXTRACTOR_ID = "codex-agent/in-agent-source-review-v1"
MODEL_ID = "codex-agent/in-agent-source-review-v1"
TASK_CONFIG_VERSION = "in-agent-task-config-v2-dynamic"
LEGACY_TASK_CONFIG_VERSION = "in-agent-task-config-v1"
WORKFLOW_SPEC = "visvarupa/workqueue/EXTRACTION_SPEC.md"
WORKFLOW_SPEC_VERSION = "itihasa-v1-adapted-to-vedabase-english"
CLAIM_TIMEOUT_SECONDS = 3600
TASK_KINDS = (
    "entity_contextual_review",
    "upstream_relationship_hypothesis_review",
    "open_world_passage_extraction",
    "philosophical_teaching_extraction",
    "event_extraction",
)
BOOK_ORDER = ("bg", "sb", "cc")
SECTION_RANK = {
    "translation": 0,
    "prose": 1,
    "purport": 2,
    "chapter_summary": 3,
}
DEFAULT_SELECTION_CONFIG = {
    "version": "in-agent-selection-v1",
    "books": {
        "bg": {"priority_chapters": [2, 3, 4, 5, 6, 9, 12, 18],
               "section_types": ["translation", "prose", "purport"]},
        "sb": {"priority_chapters": [1, 2, 3, 5, 6, 7, 10, 11, 12],
               "section_types": ["translation", "prose", "purport"]},
        "cc": {"priority_chapters": ["adi.1", "adi.4", "adi.7", "adi.9", "adi.10",
                                     "madhya.1", "madhya.4", "madhya.8"],
               "section_types": ["chapter_summary", "prose"]},
    },
}


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines()
            if line.strip()]


def _write_unique(path: Path, rows: list[dict[str, Any]], key: str) -> None:
    existing = _read_jsonl(path)
    by_key = {row.get(key): row for row in existing if row.get(key)}
    changed = False
    for row in rows:
        row_key = row.get(key)
        if row_key and by_key.get(row_key) != row:
            by_key[row_key] = row
            changed = True
    if changed:
        write_jsonl(path, list(by_key.values()))


def _fold(value: Any) -> str:
    import unicodedata
    value = unicodedata.normalize("NFKD", str(value or "")).casefold()
    return "".join(ch for ch in value if not unicodedata.combining(ch)).strip()


def _ontology_sha256() -> str:
    from groq_semantic import _ontology_fingerprint
    return str(_ontology_fingerprint())


def _task_id(passage: dict[str, Any], task_kind: str) -> str:
    payload = {
        "passage_id": passage.get("id"),
        "source_hash": _passage_hash(passage),
        "ontology_sha256": _ontology_sha256(),
        "task_kind": task_kind,
        "prompt_version": PROMPT_VERSION,
        "schema_version": SCHEMA_VERSION,
        "task_config_version": TASK_CONFIG_VERSION,
    }
    return "task:in-agent:" + sha(json.dumps(payload, ensure_ascii=False, sort_keys=True))[:32]


def _book_for_passage(passage_or_id: dict[str, Any] | str) -> str:
    value = passage_or_id.get("id", "") if isinstance(passage_or_id, dict) else str(passage_or_id)
    match = re.search(r":(bg|sb|cc):", value, re.IGNORECASE)
    return match.group(1).lower() if match else "unknown"


def _chapter_key(passage: dict[str, Any]) -> str:
    book = _book_for_passage(passage)
    reference = str(passage.get("reference") or passage.get("canonical_ref") or "")
    if book in {"bg", "sb"}:
        match = re.search(r"(?:BG|SB)\s+(\d+)", reference, re.IGNORECASE)
        if match:
            return f"{book}:{int(match.group(1))}"
        match = re.search(rf":{book}-(\d+)-", str(passage.get("id", "")), re.IGNORECASE)
        if match:
            return f"{book}:{int(match.group(1))}"
    if book == "cc":
        match = re.search(r":cc:([a-z]+\.\d+):", str(passage.get("id", "")), re.IGNORECASE)
        if match:
            return f"cc:{match.group(1).lower()}"
        match = re.search(r"\b((?:adi|madhya|antya)\.\d+)\b", reference, re.IGNORECASE)
        if match:
            return f"cc:{match.group(1).lower()}"
    return f"{book}:unknown"


def _chapter_sort_key(passage: dict[str, Any]) -> tuple[Any, ...]:
    chapter = _chapter_key(passage)
    book, _, value = chapter.partition(":")
    if book in {"bg", "sb"}:
        try:
            return (BOOK_ORDER.index(book), 0, int(value), int(passage.get("source_order", 0)))
        except ValueError:
            return (BOOK_ORDER.index(book), 1, 9999, int(passage.get("source_order", 0)))
    match = re.match(r"([a-z]+)\.(\d+)", value)
    return (BOOK_ORDER.index(book) if book in BOOK_ORDER else 9, 0,
            match.group(1) if match else value,
            int(match.group(2)) if match else 9999,
            int(passage.get("source_order", 0)))


def _selection_config() -> dict[str, Any]:
    if DYNAMIC_CONFIG_PATH.exists():
        try:
            return json.loads(DYNAMIC_CONFIG_PATH.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            pass
    return DEFAULT_SELECTION_CONFIG


def _priority_score(passage: dict[str, Any], config: dict[str, Any]) -> tuple[Any, ...]:
    book = _book_for_passage(passage)
    chapter = _chapter_key(passage).split(":", 1)[-1]
    book_config = (config.get("books") or {}).get(book, {})
    priority = book_config.get("priority_chapters") or []
    normalized_priority = {str(x).lower() for x in priority}
    chapter_value = chapter.lower()
    chapter_rank = 0 if chapter_value in normalized_priority or (
        chapter_value.isdigit() and str(int(chapter_value)) in normalized_priority
    ) else 1
    section_type = str(passage.get("section_type") or "")
    allowed = set(book_config.get("section_types") or SECTION_RANK)
    if section_type not in allowed:
        return (9, 9, 9, 9, 9)
    return (BOOK_ORDER.index(book) if book in BOOK_ORDER else 9, chapter_rank,
            SECTION_RANK.get(section_type, 9), _chapter_sort_key(passage))


def _chapter_context_index(passages: dict[str, dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Index chapter context rows once instead of scanning the corpus per task."""

    index: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in passages.values():
        if str(row.get("section_type") or "") in {"translation", "prose", "purport"}:
            index[_chapter_key(row)].append(row)
    for rows in index.values():
        rows.sort(key=lambda row: (SECTION_RANK.get(str(row.get("section_type")), 9),
                                   int(row.get("source_order", 0))))
    return index


def _chapter_context_ids(passage: dict[str, Any], passages: dict[str, dict[str, Any]],
                         limit: int = 5,
                         context_index: dict[str, list[dict[str, Any]]] | None = None) -> list[str]:
    chapter = _chapter_key(passage)
    candidates = ((context_index or _chapter_context_index(passages)).get(chapter) or [])
    ids = [row["id"] for row in candidates]
    if passage["id"] not in ids:
        return ids[:limit]
    index = ids.index(passage["id"])
    start = max(0, index - limit // 2)
    return ids[start:start + limit]


def _candidate_passages(passages: dict[str, dict[str, Any]],
                        ledger: list[dict[str, Any]]) -> list[dict[str, Any]]:
    config = _selection_config()
    by_passage: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in ledger:
        by_passage[str(row.get("passage_id"))].append(row)
    candidates: list[dict[str, Any]] = []
    for passage in passages.values():
        book = _book_for_passage(passage)
        if book not in BOOK_ORDER or _priority_score(passage, config)[0] == 9:
            continue
        if not str(passage.get("content") or "").strip():
            continue
        group = by_passage.get(passage["id"], [])
        if group and all(row.get("status") == "completed" and
                         row.get("source_hash") == _passage_hash(passage)
                         for row in group if row.get("task_kind") in TASK_KINDS):
            continue
        if any(row.get("status") == "claimed" for row in group):
            continue
        candidates.append(passage)
    candidates.sort(key=lambda row: _priority_score(row, config))
    buckets = {book: [row for row in candidates if _book_for_passage(row) == book]
               for book in BOOK_ORDER}
    selected: list[dict[str, Any]] = []
    index = 0
    while any(buckets.values()):
        book = BOOK_ORDER[index % len(BOOK_ORDER)]
        if buckets[book]:
            selected.append(buckets[book].pop(0))
        index += 1
    return selected


def _task_record(passage: dict[str, Any], task_kind: str, status: str = "pending") -> dict[str, Any]:
    task_id = _task_id(passage, task_kind)
    return {
        "id": task_id,
        "task_id": task_id,
        "task_kind": task_kind,
        "book": _book_for_passage(passage),
        "chapter_key": _chapter_key(passage),
        "passage_id": passage["id"],
        "source_hash": _passage_hash(passage),
        "ontology_sha256": _ontology_sha256(),
        "prompt_version": PROMPT_VERSION,
        "schema_version": SCHEMA_VERSION,
        "task_config_version": TASK_CONFIG_VERSION,
        "status": status,
        "attempt_count": 0,
        "candidate_only": True,
    }


def _ensure_task_ledger() -> list[dict[str, Any]]:
    TASK_ROOT.mkdir(parents=True, exist_ok=True)
    return _read_jsonl(TASK_LEDGER_PATH)


def _recover_interrupted(rows: list[dict[str, Any]], now: float | None = None) -> list[str]:
    now = now or time.time()
    recovered: set[str] = set()
    by_passage: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_passage[str(row.get("passage_id"))].append(row)
    for passage_id, group in by_passage.items():
        claimed = [row for row in group if row.get("status") == "claimed"]
        if not claimed:
            continue
        if any(now - float(row.get("claimed_at", now)) > CLAIM_TIMEOUT_SECONDS for row in claimed):
            for row in group:
                if row.get("status") == "claimed":
                    row["status"] = "retryable"
                    row["recovery_reason"] = "stale_claim_recovered"
                    row["recovered_at"] = now
            recovered.add(passage_id)
    return sorted(recovered)


def _manifest_task(passage: dict[str, Any], task_kind: str,
                   passages: dict[str, dict[str, Any]],
                   hints: dict[str, list[dict[str, Any]]] | None = None,
                   context_index: dict[str, list[dict[str, Any]]] | None = None) -> dict[str, Any]:
    task = _task_record(passage, task_kind, status="claimed")
    task.update({
        "content": passage.get("content", ""),
        "section_type": passage.get("section_type"),
        "reference": passage.get("reference") or passage.get("canonical_ref"),
        "source_url": passage.get("url"),
        "related_task_ids": [_task_id(passage, kind) for kind in TASK_KINDS],
        "source_text_included": True,
        "remote_processing_authorized": False,
        "workflow_spec": WORKFLOW_SPEC,
        "workflow_spec_version": WORKFLOW_SPEC_VERSION,
        "workflow_adaptation": "Exact local Vedabase English quote/span/hash; Sanskrit-only loci are not fabricated.",
        "chapter_context_ids": _chapter_context_ids(passage, passages, context_index=context_index),
        "upstream_hints": (hints or {}).get(passage["id"], []),
    })
    return task


def _write_manifest(passages: list[dict[str, Any]], all_passages: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    hints = _upstream_hint_index()
    context_index = _chapter_context_index(all_passages)
    tasks = [_manifest_task(passage, "open_world_passage_extraction", all_passages, hints, context_index)
             for passage in passages]
    write_jsonl(TASK_MANIFEST_PATH, tasks)
    return tasks


def _mark_claimed(passages: list[dict[str, Any]], rows: list[dict[str, Any]],
                  run_id: str) -> None:
    existing = {row.get("task_id"): row for row in rows if row.get("task_id")}
    for passage in passages:
        for task_kind in TASK_KINDS:
            task = _task_record(passage, task_kind)
            row = existing.get(task["task_id"])
            if row is None:
                row = task
                rows.append(row)
                existing[row["task_id"]] = row
            row.update({
                "status": "claimed",
                "attempt_count": int(row.get("attempt_count", 0)) + 1,
                "last_run_id": run_id,
                "claim_run_id": run_id,
                "claimed_at": time.time(),
                "source_hash": _passage_hash(passage),
            })


def _claimed_passages(passages: dict[str, dict[str, Any]], rows: list[dict[str, Any]],
                      readings: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        groups[str(row.get("passage_id"))].append(row)
    selected = []
    for passage_id, group in groups.items():
        if not any(row.get("status") in {"claimed", "retryable"} and
                   row.get("task_kind") == "open_world_passage_extraction" for row in group):
            continue
        if passage_id in readings and passage_id in passages:
            selected.append(passages[passage_id])
    selected.sort(key=_chapter_sort_key)
    return selected


def _claim_batch(passages: dict[str, dict[str, Any]], batch_size: int,
                 run_id: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    rows = _ensure_task_ledger()
    recovered = _recover_interrupted(rows)
    candidates = _candidate_passages(passages, rows)[:batch_size]
    _mark_claimed(candidates, rows, run_id)
    write_jsonl(TASK_LEDGER_PATH, rows)
    tasks = _write_manifest(candidates, passages)
    return candidates, tasks, recovered


def _prepare_evidence(row: dict[str, Any], passage: dict[str, Any]) -> dict[str, Any]:
    result = dict(row)
    quote = str(result.get("evidence_quote") or "")
    if not quote.strip():
        raise ValueError(f"missing precise evidence_quote for {passage.get('id')}")
    content = str(passage.get("content") or "")
    start = content.find(quote)
    if start < 0:
        raise ValueError(f"agent evidence quote not found in {passage.get('id')}: {quote[:80]!r}")
    supplied_span = result.get("evidence_span")
    expected_span = [start, start + len(quote)]
    if supplied_span is not None and list(supplied_span) != expected_span:
        raise ValueError(f"evidence_span_mismatch for {passage.get('id')}")
    result["evidence_quote"] = quote
    result["evidence_span"] = expected_span
    context_quote = str(result.get("context_quote") or "")
    if context_quote:
        context_start = content.find(context_quote)
        if context_start < 0:
            raise ValueError(f"context_quote not found in {passage.get('id')}")
        result["context_span"] = [context_start, context_start + len(context_quote)]
    return result


def _reading_index() -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    reading_paths = [AGENT_READINGS_PATH]
    reading_paths.extend(sorted(DATA_ROOT.glob("agent_readings_batch_*.jsonl"), key=lambda path: path.name))
    reading_paths.extend(sorted(DATA_ROOT.glob("agent_reading_corrections*.jsonl"), key=lambda path: path.name))
    for path in reading_paths:
        for row in _read_jsonl(path):
            if row.get("passage_id"):
                index[str(row["passage_id"])] = row
    return index


def _build_raw_result(task: dict[str, Any], passage: dict[str, Any],
                      reading: dict[str, Any] | None = None) -> dict[str, Any]:
    reading = reading or _reading_index().get(passage["id"])
    if not reading:
        raise ValueError(f"no agent-authored reading for {passage['id']}")
    if reading.get("source_read_directly") is False:
        raise ValueError(f"reading is not marked source_read_directly for {passage['id']}")
    candidates = reading.get("candidates") or {}
    entities = [_prepare_evidence(row, passage) for row in candidates.get("entities", [])]
    relationships = [_prepare_evidence(row, passage) for row in candidates.get("relationships", [])]
    events = [_prepare_evidence(row, passage) for row in candidates.get("events", [])]
    task_objectives = reading.get("task_objectives") or {}
    if not isinstance(task_objectives, dict):
        raise ValueError(f"task_objectives must be an object for {passage['id']}")
    return {
        "id": task["task_id"],
        "task_id": task["task_id"],
        "passage_id": passage["id"],
        "source_hash": _passage_hash(passage),
        "ontology_sha256": _ontology_sha256(),
        "schema_version": SCHEMA_VERSION,
        "prompt_version": PROMPT_VERSION,
        "task_config_version": TASK_CONFIG_VERSION,
        "task_kind": task["task_kind"],
        "model_id": MODEL_ID,
        "provider": "local_coding_agent",
        "extractor": EXTRACTOR_ID,
        "execution_status": "completed",
        "source_read_directly": True,
        "deterministic_extractor_used": False,
        "workflow_spec": WORKFLOW_SPEC,
        "workflow_spec_version": WORKFLOW_SPEC_VERSION,
        "workflow_adaptation": "Exact local Vedabase English quote/span/hash; Sanskrit-only loci are not fabricated.",
        "chapter_context_ids": reading.get("chapter_context_ids") or task.get("chapter_context_ids") or [],
        "interpretation_summary": str(reading.get("interpretation_summary") or "").strip(),
        "task_objectives": task_objectives,
        "candidates": {"entities": entities, "relationships": relationships, "events": events},
        "teachings": list(reading.get("teachings") or []),
        "proposals": list(reading.get("proposals") or []),
        "unresolved": list(reading.get("unresolved") or []),
        "usage": reading.get("usage") or {"remote_requests": 0, "tokens": None, "agent_readings": 1},
    }


def _surface(value: Any) -> str:
    return _fold(value)


def _rows_from_layer(path: Path, exclude_task_ids: set[str] | None = None) -> list[tuple[str, str, str, str]]:
    rows: list[tuple[str, str, str, str]] = []
    exclude_task_ids = exclude_task_ids or set()

    def add(row: dict[str, Any], source_default: str = "") -> None:
        q = row.get("qualifiers") or {}
        subject = row.get("subject_surface") or q.get("subject_surface")
        object_ = row.get("object_surface") or q.get("object_surface")
        predicate = row.get("predicate")
        source = row.get("source_passage_id") or source_default
        if subject and object_ and predicate:
            rows.append((_surface(subject), str(predicate), _surface(object_), str(source)))

    for row in _read_jsonl(path):
        if row.get("task_id") in exclude_task_ids:
            continue
        add(row)
        candidate = row.get("candidate")
        if isinstance(candidate, dict):
            add(candidate, str(row.get("source_passage_id") or ""))
        for relation in (row.get("candidates") or {}).get("relationships", []):
            if isinstance(relation, dict):
                add(relation, str(row.get("passage_id") or row.get("source_passage_id") or ""))
    return rows


def _existing_relationship_layers(exclude_task_ids: set[str] | None = None) -> dict[str, set[tuple[str, str, str]]]:
    paths = {
        "strict_deterministic": ROOT / "graph" / "candidates" / "semantic_relationships.jsonl",
        "open_world": ROOT / "graph" / "candidates" / "open_world_relationships.jsonl",
        "historical_reviewed": ROOT / "graph" / "review" / "accepted_relationships.jsonl",
        "groq": ROOT / "graph" / "candidates" / "groq_semantic_relationships.jsonl",
        "previous_semantic_production": ROOT / "graph" / "candidates" / "semantic_production_relationships.jsonl",
        "previous_in_agent": RAW_RESULTS_PATH,
    }
    return {name: {(s, p, o) for s, p, o, _ in _rows_from_layer(path, exclude_task_ids)}
            for name, path in paths.items()}


def _relation_key(relation: dict[str, Any]) -> tuple[str, str, str]:
    def endpoint(name: str) -> str:
        resolution = relation.get(f"{name}_resolution") or {}
        proposed = relation.get(f"{name}_proposed_identity")
        ids = resolution.get("candidate_ids") if isinstance(resolution, dict) else []
        if isinstance(ids, list) and len(ids) == 1:
            return "id:" + str(ids[0])
        if proposed:
            return "id:" + str(proposed)
        return _surface(relation.get(f"{name}_surface"))
    return endpoint("subject"), str(relation.get("predicate") or "").upper(), endpoint("object")


def _novelty(raw_results: list[dict[str, Any]],
             previous_layers: dict[str, set[tuple[str, str, str]]],
             accepted_aliases: set[str]) -> dict[str, Any]:
    inverse = {
        "PARENT_OF": "CHILD_OF",
        "CHILD_OF": "PARENT_OF",
        "TEACHER_OF": "DISCIPLE_OF",
        "DISCIPLE_OF": "TEACHER_OF",
    }
    confirmed: list[dict[str, Any]] = []
    corrected: list[dict[str, Any]] = []
    additional: list[dict[str, Any]] = []
    reused: list[dict[str, Any]] = []
    new_triplets: list[dict[str, Any]] = []
    duplicate_claims: list[dict[str, Any]] = []
    new_entities: set[str] = set()
    resolved_entities: set[str] = set()
    seen: dict[tuple[str, str, str], dict[str, Any]] = {}
    for result in raw_results:
        for entity in (result.get("candidates") or {}).get("entities", []):
            surface = _surface(entity.get("surface") or entity.get("label"))
            if not surface:
                continue
            resolution = entity.get("identity_resolution_candidates") or []
            if surface in accepted_aliases or len(resolution) == 1:
                resolved_entities.add(surface)
            else:
                new_entities.add(surface)
        for relation in (result.get("candidates") or {}).get("relationships", []):
            surface_key = (
                _surface(relation.get("subject_surface")),
                str(relation.get("predicate") or "").upper(),
                _surface(relation.get("object_surface")),
            )
            key = _relation_key(relation)
            record = {"triplet": surface_key, "canonical_triplet": key,
                      "passage_id": result.get("passage_id"), "layers": []}
            if surface_key in seen:
                record["duplicate_of"] = seen[surface_key].get("passage_id")
                duplicate_claims.append(record)
                continue
            seen[surface_key] = record
            prior_agent_matches = [name for name, rows in previous_layers.items()
                                   if name == "previous_in_agent" and surface_key in rows]
            candidate_matches = [name for name, rows in previous_layers.items()
                                 if name != "previous_in_agent" and surface_key in rows]
            matches = candidate_matches
            inverse_matches = [name for name, rows in previous_layers.items()
                               if name != "previous_in_agent" and
                               (surface_key[2], inverse.get(surface_key[1], surface_key[1]),
                                surface_key[0]) in rows]
            predicate_variants = [name for name, rows in previous_layers.items()
                                  if name != "previous_in_agent" and
                                  any(s == surface_key[0] and o == surface_key[2] and p != surface_key[1]
                                      for s, p, o in rows)]
            record["layers"] = matches
            if prior_agent_matches:
                record["reused_layers"] = prior_agent_matches
            if matches:
                additional.append(record)
                confirmed.append(record)
            elif prior_agent_matches:
                reused.append(record)
            elif inverse_matches:
                record["inverse_layers"] = inverse_matches
                corrected.append(record)
            elif predicate_variants:
                record["predicate_variant_layers"] = predicate_variants
                new_triplets.append(record)
            else:
                new_triplets.append(record)
    return {
        "existing_relationship_confirmed": confirmed,
        "additional_evidence_for_existing": additional,
        "reused_interpretations": reused,
        "existing_relationship_corrected_or_direction_review": corrected,
        "genuinely_new_relationship_triplets": new_triplets,
        "duplicate_claims": duplicate_claims,
        "newly_discovered_entities": sorted(new_entities),
        "newly_resolved_entity_surfaces": sorted(resolved_entities),
        "counts": {
            "confirmed": len(confirmed),
            "additional_evidence": len(additional),
            "reused_interpretations": len(reused),
            "corrected": len(corrected),
            "genuinely_new": len(new_triplets),
            "duplicate_claims": len(duplicate_claims),
            "new_entities": len(new_entities),
            "resolved_entities": len(resolved_entities),
        },
    }


def _accepted_aliases() -> set[str]:
    aliases: set[str] = set()
    for path in (
        ROOT / "registry" / "accepted.jsonl",
        ROOT / "registry" / "candidate_entities.jsonl",
        ROOT / "registry" / "candidates.jsonl",
    ):
        for row in _read_jsonl(path):
            for value in [row.get("canonical_name"), row.get("label"), *(row.get("aliases") or [])]:
                if value:
                    aliases.add(_surface(value))
    return aliases


def _persist_run_history(passages: dict[str, dict[str, Any]],
                         accepted_aliases: set[str]) -> list[dict[str, Any]]:
    existing = {row.get("run_id"): row for row in _read_jsonl(RUN_HISTORY_PATH)
                if row.get("run_id")}
    for raw_path in sorted(TASK_ROOT.glob("results_*.jsonl"), key=lambda path: path.name):
        if raw_path.stem.endswith("repair"):
            continue
        rows = _read_jsonl(raw_path)
        if not rows:
            continue
        run_id = "run:in-agent:" + raw_path.stem[len("results_"):]
        passage_ids = sorted({str(row.get("passage_id")) for row in rows if row.get("passage_id")})
        by_book = Counter(_book_for_passage(passage_id) for passage_id in passage_ids)
        task_ids = {str(row.get("task_id")) for row in rows if row.get("task_id")}
        # The aggregate raw-result cache already contains this run by the time
        # history is rebuilt. Exclude its task IDs so novelty is measured
        # against prior candidate layers, not against the run comparing itself.
        base_layers = _existing_relationship_layers(exclude_task_ids=task_ids)
        existing[run_id] = {
            "id": "run-history:" + sha(run_id)[:24],
            "version": "in-agent-semantic-run-history-v2",
            "run_id": run_id,
            "source_result_file": str(raw_path.relative_to(ROOT)).replace("\\", "/"),
            "passage_count": len(passage_ids),
            "passage_ids": passage_ids,
            "passages_by_book": dict(by_book),
            "candidate_counts": {
                "relationships": sum(len((row.get("candidates") or {}).get("relationships") or []) for row in rows),
                "entities": sum(len((row.get("candidates") or {}).get("entities") or []) for row in rows),
                "events": sum(len((row.get("candidates") or {}).get("events") or []) for row in rows),
            },
            "validation": {
                "raw_rows": len(rows),
                "raw_results_persisted_before_validation": True,
                "source_hash_matches": sum(
                    bool(passages.get(row.get("passage_id")) and
                         _passage_hash(passages[row.get("passage_id")]) == row.get("source_hash"))
                    for row in rows
                ),
            },
            "novelty": _novelty(rows, base_layers, accepted_aliases),
            "remote_inference_used": False,
            "deterministic_extractor_used": False,
            "candidate_only": True,
        }
    history = sorted(existing.values(), key=lambda row: row.get("run_id", ""))
    write_jsonl(RUN_HISTORY_PATH, history)
    return history


def _task_objectives_complete(result: dict[str, Any]) -> bool:
    if result.get("source_read_directly") is not True:
        return False
    objectives = result.get("task_objectives") or {}
    if not isinstance(objectives, dict):
        return False
    return all((objectives.get(kind) or {}).get("status") in
               {"completed", "no_supported_claims", "not_applicable"}
               for kind in TASK_KINDS)


def _update_ledger_after_result(rows: list[dict[str, Any]], passage: dict[str, Any],
                                result: dict[str, Any], valid: bool,
                                run_result_path: Path, run_id: str) -> None:
    task_ids = {_task_id(passage, kind): kind for kind in TASK_KINDS}
    completed = valid and result.get("execution_status") == "completed" and _task_objectives_complete(result)
    for row in rows:
        if row.get("task_id") not in task_ids:
            continue
        if completed:
            row.update({
                "status": "completed",
                "last_run_id": run_id,
                "completed_at": time.time(),
                "result_path": str(run_result_path.relative_to(ROOT)).replace("\\", "/"),
                "objective_status": (result.get("task_objectives") or {}).get(row.get("task_kind"), {}).get("status"),
            })
        else:
            row.update({
                "status": "retryable",
                "last_validation_failure": not valid,
                "recovery_reason": "agent_reading_incomplete_or_validation_failed",
            })


def _base_report(status: str, run_id: str, started: float) -> dict[str, Any]:
    return {
        "version": "in-agent-semantic-production-v2",
        "status": status,
        "run_id": run_id,
        "runtime_seconds": round(time.perf_counter() - started, 3),
        "extractor": EXTRACTOR_ID,
        "deterministic_extractor_used": False,
        "source_read_directly": True,
        "remote_inference_used": False,
        "candidate_only": True,
        "promotion_authorized": False,
        "accepted_graph_changed": False,
        "workflow": {
            "workflow_spec": WORKFLOW_SPEC,
            "workflow_spec_version": WORKFLOW_SPEC_VERSION,
            "python_role": "claim/validate/materialize only; interpretations are JSONL data",
        },
    }


def _claim_report(selected: list[dict[str, Any]], tasks: list[dict[str, Any]],
                  recovered: list[str], run_id: str, started: float) -> dict[str, Any]:
    report = _base_report("awaiting_agent_readings", run_id, started)
    report.update({
        "selected_passage_ids": [row["id"] for row in selected],
        "selected_passage_count": len(selected),
        "selected_passages_by_book": dict(Counter(_book_for_passage(row) for row in selected)),
        "selected_task_ids": [row["task_id"] for row in tasks],
        "task_kinds": list(TASK_KINDS),
        "recovered_interrupted_passages": recovered,
        "agent_readings_path": str(AGENT_READINGS_PATH.relative_to(ROOT)).replace("\\", "/"),
        "task_manifest": str(TASK_MANIFEST_PATH.relative_to(ROOT)).replace("\\", "/"),
        "checkpoint": str(CHECKPOINT_PATH.relative_to(ROOT)).replace("\\", "/"),
        "limitations": ["Claimed passages remain retryable until an agent-authored reading is supplied and validated."],
    })
    return report


def _ingest_claimed(passages: dict[str, dict[str, Any]], run_id: str,
                    started: float) -> dict[str, Any]:
    rows = _ensure_task_ledger()
    readings = _reading_index()
    prior_raw_results = _read_jsonl(RAW_RESULTS_PATH)
    prior_passages = {str(row.get("passage_id")) for row in prior_raw_results if row.get("passage_id")}
    prior_failed_passages = {
        str(row.get("passage_id")) for row in prior_raw_results
        if row.get("passage_id") and row.get("execution_status") in {"failed", "incomplete", "blocked", "blocked_quota"}
    }
    prior_failed_passages.update(
        str(row.get("passage_id")) for row in _read_jsonl(RESULT_LEDGER_PATH)
        if row.get("passage_id") and (
            row.get("validation_status") != "valid" or
            row.get("execution_status") not in {"completed", "completed_empty"}
        )
    )
    selected = _claimed_passages(passages, rows, readings)
    if not selected:
        report = _base_report("awaiting_agent_readings" if any(
            row.get("status") == "claimed" for row in rows
        ) else "no_pending_tasks", run_id, started)
        report.update({
            "selected_passage_count": 0,
            "agent_readings_path": str(AGENT_READINGS_PATH.relative_to(ROOT)).replace("\\", "/"),
            "task_ledger": str(TASK_LEDGER_PATH.relative_to(ROOT)).replace("\\", "/"),
            "message": "No claimed passage has a matching agent-authored reading; no passage was completed-empty.",
        })
        return report

    tasks = _write_manifest(selected, passages)
    task_map = {task["task_id"]: task for task in tasks}
    raw_results: list[dict[str, Any]] = []
    build_errors: dict[str, str] = {}
    for passage in selected:
        task = task_map[_task_id(passage, "open_world_passage_extraction")]
        try:
            raw_results.append(_build_raw_result(task, passage, readings[passage["id"]]))
        except Exception as exc:
            build_errors[passage["id"]] = str(exc)
            raw_results.append({
                "id": task["task_id"],
                "task_id": task["task_id"],
                "passage_id": passage["id"],
                "source_hash": _passage_hash(passage),
                "ontology_sha256": _ontology_sha256(),
                "schema_version": SCHEMA_VERSION,
                "prompt_version": PROMPT_VERSION,
                "task_config_version": TASK_CONFIG_VERSION,
                "task_kind": task["task_kind"],
                "model_id": MODEL_ID,
                "provider": "local_coding_agent",
                "extractor": EXTRACTOR_ID,
                "execution_status": "failed",
                "source_read_directly": False,
                "deterministic_extractor_used": False,
                "error": str(exc),
                "candidates": {"entities": [], "relationships": [], "events": []},
                "task_objectives": {},
            })
    # Calculate novelty before publishing this batch into the raw cache.  The
    # previous_in_agent layer is still available for explicit reuse detection,
    # but the current rows cannot match themselves.
    novelty = _novelty(raw_results, _existing_relationship_layers(), _accepted_aliases())
    _write_unique(RAW_RESULTS_PATH, raw_results, "task_id")
    result_path = TASK_ROOT / f"results_{run_id.split(':')[-1]}.jsonl"
    write_jsonl(result_path, raw_results)

    validated: list[dict[str, Any]] = []
    validation_counts = Counter()
    result_by_passage = {result["passage_id"]: result for result in raw_results}
    for result in raw_results:
        passage = passages[result["passage_id"]]
        task = task_map[result["task_id"]]
        valid, errors, normalized = validate_result(result, task, passage)
        validation_counts["valid" if valid else "rejected"] += 1
        validated.append({
            "id": result["task_id"],
            "task_id": result["task_id"],
            "passage_id": result["passage_id"],
            "validation_status": "valid" if valid else "rejected",
            "validation_errors": errors,
            "normalized": normalized,
            "raw_result_sha256": sha(json.dumps(result, ensure_ascii=False, sort_keys=True)),
        })
    _write_unique(VALIDATED_RESULTS_PATH, validated, "task_id")

    import_report = import_results(
        result_path=result_path,
        task_manifest_path=TASK_MANIFEST_PATH,
        provider_label="local_coding_agent",
        extraction_method="in_agent_source_review_v1",
        candidate_stem="in_agent_semantic",
    )
    ledger = _ensure_task_ledger()
    for passage in selected:
        result = result_by_passage[passage["id"]]
        valid = next(row["validation_status"] == "valid" for row in validated
                     if row["passage_id"] == passage["id"])
        published = import_report.get("status") == "import_complete"
        _update_ledger_after_result(ledger, passage, result, valid and published, result_path, run_id)
    write_jsonl(TASK_LEDGER_PATH, ledger)
    checkpoint = {
        "version": "in-agent-semantic-checkpoint-v2",
        "run_id": run_id,
        "prompt_version": PROMPT_VERSION,
        "schema_version": SCHEMA_VERSION,
        "task_config_version": TASK_CONFIG_VERSION,
        "ontology_sha256": _ontology_sha256(),
        "selected_passage_ids": [row["id"] for row in selected],
        "selected_task_ids": [task["task_id"] for task in tasks],
        "source_hashes": {row["id"]: _passage_hash(row) for row in selected},
        "completed_task_ids": [row["task_id"] for row in ledger
                               if row.get("last_run_id") == run_id and row.get("status") == "completed"],
        "build_errors": build_errors,
        "completed_at": time.time(),
    }
    write_json(CHECKPOINT_PATH, checkpoint)
    report = _base_report("completed_candidate_only", run_id, started)
    report.update({
        "selected_passage_ids": [row["id"] for row in selected],
        "selected_passage_count": len(selected),
        "selected_passages_by_book": dict(Counter(_book_for_passage(row) for row in selected)),
        "task_objective_completion": {
            kind: sum(1 for row in ledger if row.get("last_run_id") == run_id and
                      row.get("task_kind") == kind and row.get("status") == "completed")
            for kind in TASK_KINDS
        },
        "validation": {
            "counts": dict(validation_counts),
            "raw_results_persisted_before_validation": True,
            "validated_results": str(VALIDATED_RESULTS_PATH.relative_to(ROOT)).replace("\\", "/"),
        },
        "lifecycle": {
            "new_readings": sorted(row["passage_id"] for row in raw_results
                                    if row.get("passage_id") not in prior_passages),
            "reused_interpretations": sorted(row["passage_id"] for row in raw_results
                                              if row.get("passage_id") in prior_passages),
            "successful_retries": sorted(row["passage_id"] for row in raw_results
                                          if row.get("passage_id") in prior_failed_passages and
                                          next((v["validation_status"] == "valid" for v in validated
                                                if v["passage_id"] == row.get("passage_id")), False)),
            "failed_imports": sorted(set(build_errors) | {
                row["passage_id"] for row in validated
                if row["validation_status"] != "valid"
            }),
            "candidate_publication_status": import_report.get("status"),
        },
        "import": import_report,
        "novelty": novelty,
        "outputs": {
            "raw_results": str(RAW_RESULTS_PATH.relative_to(ROOT)).replace("\\", "/"),
            "result_batch": str(result_path.relative_to(ROOT)).replace("\\", "/"),
            "task_manifest": str(TASK_MANIFEST_PATH.relative_to(ROOT)).replace("\\", "/"),
            "task_ledger": str(TASK_LEDGER_PATH.relative_to(ROOT)).replace("\\", "/"),
            "checkpoint": str(CHECKPOINT_PATH.relative_to(ROOT)).replace("\\", "/"),
        },
        "agent_usage": {
            "agent_readings": len(selected),
            "remote_requests": 0,
            "provider_token_count": None,
            "note": "Coding-agent reading time is not represented as provider API tokens.",
        },
        "limitations": [
            "All rows remain candidate-only pending the established review lifecycle.",
            "The readings are local Vedabase English interpretations; deterministic extraction is used only for validation/materialization.",
            "Unsupported ontology ideas remain proposals rather than fabricated predicates.",
        ],
    })
    history = _persist_run_history(passages, _accepted_aliases())
    report["run_history"] = {
        "path": str(RUN_HISTORY_PATH.relative_to(ROOT)).replace("\\", "/"),
        "run_count": len(history),
        "run_ids": [row.get("run_id") for row in history],
    }
    write_json(REPORT_PATH, report)
    return report


def run(batch_size: int = 10, mode: str = "auto", recover_claims: bool = True) -> dict[str, Any]:
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")
    if mode not in {"auto", "claim", "ingest"}:
        raise ValueError("mode must be auto, claim or ingest")
    started = time.perf_counter()
    passages = _load_passages()
    TASK_ROOT.mkdir(parents=True, exist_ok=True)
    rows = _ensure_task_ledger()
    if recover_claims:
        recovered = _recover_interrupted(rows)
        if recovered:
            write_jsonl(TASK_LEDGER_PATH, rows)
    run_id = "run:in-agent:" + sha(str(time.time_ns()))[:24]
    readings = _reading_index()
    if mode == "ingest" or (mode == "auto" and _claimed_passages(passages, rows, readings)):
        return _ingest_claimed(passages, run_id, started)
    selected, tasks, recovered = _claim_batch(passages, batch_size, run_id)
    write_json(CHECKPOINT_PATH, {
        "version": "in-agent-semantic-checkpoint-v2",
        "run_id": run_id,
        "status": "awaiting_agent_readings",
        "prompt_version": PROMPT_VERSION,
        "schema_version": SCHEMA_VERSION,
        "task_config_version": TASK_CONFIG_VERSION,
        "ontology_sha256": _ontology_sha256(),
        "selected_passage_ids": [row["id"] for row in selected],
        "selected_task_ids": [task["task_id"] for task in tasks],
        "source_hashes": {row["id"]: _passage_hash(row) for row in selected},
        "recovered_interrupted_passages": recovered,
    })
    report = _claim_report(selected, tasks, recovered, run_id, started)
    write_json(REPORT_PATH, report)
    return report


def _manifest_from_results(rows: list[dict[str, Any]],
                           passages: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    tasks = []
    seen = set()
    for result in rows:
        task_id = result.get("task_id")
        passage = passages.get(result.get("passage_id"))
        if not task_id or not passage or task_id in seen:
            continue
        seen.add(task_id)
        tasks.append({
            "id": task_id,
            "task_id": task_id,
            "task_kind": result.get("task_kind", "open_world_passage_extraction"),
            "passage_id": passage["id"],
            "source_hash": result.get("source_hash") or _passage_hash(passage),
            "ontology_sha256": result.get("ontology_sha256"),
            "schema_version": result.get("schema_version"),
            "prompt_version": result.get("prompt_version"),
            "task_config_version": result.get("task_config_version"),
            "content": passage.get("content", ""),
            "section_type": passage.get("section_type"),
            "reference": passage.get("reference") or passage.get("canonical_ref"),
            "source_url": passage.get("url"),
            "source_text_included": True,
            "candidate_only": True,
        })
    return tasks


def rebuild_candidates_from_raw() -> dict[str, Any]:
    """Repair/materialize persisted historical and continuous JSONL readings."""
    passages = _load_passages()
    combined: dict[str, dict[str, Any]] = {}
    for path in (HISTORICAL_RESULTS_PATH, RAW_RESULTS_PATH):
        for row in _read_jsonl(path):
            if row.get("task_id"):
                combined[row["task_id"]] = row
    rows = list(combined.values())
    tasks = _manifest_from_results(rows, passages)
    write_jsonl(TASK_MANIFEST_PATH, tasks)
    repair_path = TASK_ROOT / "results_repair.jsonl"
    write_jsonl(repair_path, rows)
    report = import_results(
        result_path=repair_path,
        task_manifest_path=TASK_MANIFEST_PATH,
        force=True,
        provider_label="local_coding_agent",
        extraction_method="in_agent_source_review_v1",
        candidate_stem="in_agent_semantic",
    )
    report.update({
        "repair": True,
        "raw_result_count": len(rows),
        "historical_data_path": str(HISTORICAL_RESULTS_PATH.relative_to(ROOT)).replace("\\", "/"),
        "continuous_data_path": str(AGENT_READINGS_PATH.relative_to(ROOT)).replace("\\", "/"),
    })
    write_json(ROOT / "reports" / "in_agent_semantic_repair.json", report)
    return report


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--batch-size", type=int, default=10)
    parser.add_argument("--mode", choices=("auto", "claim", "ingest"), default="auto")
    parser.add_argument("--no-recover-claims", action="store_true")
    parser.add_argument("--rebuild-candidates", action="store_true")
    args = parser.parse_args()
    output = rebuild_candidates_from_raw() if args.rebuild_candidates else run(
        batch_size=args.batch_size, mode=args.mode, recover_claims=not args.no_recover_claims)
    print(json.dumps(output, ensure_ascii=False))
