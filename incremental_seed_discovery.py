"""Checkpointed seed discovery for newly acquired or changed passages.

The original registry discovery pass predates the direct Vedabase acquisition
track.  This module processes only a safe delta rather than silently rescanning
the complete corpus.  It keeps the historical full-scan checkpoint intact,
records a per-passage manifest for future invalidation, and writes candidate
records with exact local evidence.  Nothing here promotes an entity or
assertion into the accepted graph.
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import time
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from registry_expansion import (
    CAPITALIZED_PHRASE,
    DEFINITION_AFTER,
    GENERIC_TERMS,
    HONORIFIC_WORDS,
    INDIC_SCRIPT,
    REGISTRY_FILES,
    REGISTRY_ROOT,
    SYNONYM_TERM,
    MultiPatternMatcher,
    _accepted_alias_map,
    _add_candidate,
    _evidence,
    _finalize_record,
    _file_fingerprint,
    _is_usable_surface,
    _iter_jsonl,
    _registry_records,
    canonical_key,
    normalize_match_surface,
    normalize_surface,
    sha,
    write_json,
    write_jsonl,
)


ROOT = Path(__file__).resolve().parent
PASSAGES_PATH = ROOT / "corpus" / "passages.jsonl"
MANIFEST_PATH = REGISTRY_ROOT / "discovery_passage_manifest.jsonl"
CHECKPOINT_PATH = REGISTRY_ROOT / "incremental_discovery_checkpoint.json"
RAW_DELTA_PATH = REGISTRY_ROOT / "raw_discovery_incremental.jsonl"
CANDIDATE_DELTA_PATH = REGISTRY_ROOT / "incremental_candidates.jsonl"
PENDING_DELTA_PATH = REGISTRY_ROOT / "incremental_pending.jsonl"
MERGE_REPAIR_PATH = REGISTRY_ROOT / "incremental_merge_count_repair.json"
REPORT_PATH = ROOT / "reports" / "seed_discovery_incremental.json"
DELTA_VERSION = "seed-discovery-delta-v1"
MERGE_COUNT_REPAIR_VERSION = "seed-discovery-merge-count-repair-v1"


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return list(_iter_jsonl(path)) if path.exists() else []


def _parse_time(value: Any) -> datetime | None:
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(float(value), timezone.utc)
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None


def _passage_hash(row: dict[str, Any]) -> str:
    return str(row.get("text_sha256") or sha(str(row.get("content", ""))))


def _passage_manifest_row(row: dict[str, Any], *, status: str, run_id: str | None = None) -> dict[str, Any]:
    return {
        "passage_id": row.get("id"),
        "text_sha256": _passage_hash(row),
        "source_kind": row.get("source_kind"),
        "work_id": row.get("work_id"),
        "url": row.get("url"),
        "section_type": row.get("section_type"),
        "ingested_at": row.get("ingested_at"),
        "discovery_status": status,
        "last_discovery_run_id": run_id,
    }


def _load_passages() -> list[dict[str, Any]]:
    return _read_jsonl(PASSAGES_PATH)


def _load_manifest() -> dict[str, dict[str, Any]]:
    return {
        str(row.get("passage_id")): row
        for row in _read_jsonl(MANIFEST_PATH)
        if row.get("passage_id")
    }


def _compact_delta_report(report: dict[str, Any] | None) -> dict[str, Any]:
    """Keep durable delta metrics without embedding the full matcher payload."""
    if not isinstance(report, dict):
        return {}
    fields = (
        "version", "run_id", "status", "source_corpus_sha256", "passages_total",
        "manifest_passages_before", "new_passages", "changed_passages",
        "selected_passages", "selection_basis", "upstream_alias_records",
        "heuristic_candidate_records", "heuristic_below_recurrence",
        "candidate_records_merged", "merge_requested", "allow_changed",
        "method_hits", "outputs", "runtime_seconds", "candidate_only",
    )
    compact = {key: report[key] for key in fields if key in report}
    matcher = report.get("matcher")
    if isinstance(matcher, dict):
        compact["matcher"] = {
            key: matcher[key] for key in ("algorithm", "patterns", "trie_nodes")
            if key in matcher and key != "patterns"
        }
        if "patterns" in matcher:
            compact["matcher"]["pattern_count"] = matcher["patterns"]
    return compact


def _select_delta(passages: list[dict[str, Any]], manifest: dict[str, dict[str, Any]],
                  prior_checkpoint: dict[str, Any], *, allow_changed: bool = False) -> dict[str, Any]:
    """Select only new rows or rows whose content hash changed.

    On first use there is no historical per-passage manifest.  The prior full
    discovery timestamp is therefore used only for the direct-acquisition
    stream, whose ingestion timestamps are authoritative for the delta.  A
    manifest is written immediately so later runs use exact ID/hash comparison.
    """

    changed: list[dict[str, Any]] = []
    new: list[dict[str, Any]] = []
    if manifest:
        for row in passages:
            pid = str(row.get("id"))
            prior = manifest.get(pid)
            if prior is None:
                new.append(row)
            elif str(prior.get("text_sha256")) != _passage_hash(row):
                changed.append(row)
    else:
        completed_at = _parse_time(prior_checkpoint.get("completed_at"))
        for row in passages:
            ingested = _parse_time(row.get("ingested_at"))
            if (completed_at and ingested and ingested > completed_at
                    and row.get("source_kind") == "direct_vedabase"):
                new.append(row)
    selected = list(new)
    if allow_changed:
        selected.extend(changed)
    return {
        "selected": selected,
        "new": new,
        "changed": changed,
        "selection_basis": (
            "manifest_id_and_text_hash"
            if manifest else "direct_ingestion_after_prior_discovery_checkpoint"
        ),
        "blocked_changed": bool(changed and not allow_changed),
    }


def _empty_update() -> dict[str, Any]:
    return {
        "evidence_count": 0,
        "passage_ids": set(),
        "books": set(),
        "section_types": set(),
        "aliases": set(),
        "normalized_spellings": set(),
        "discovery_methods": set(),
        "supporting_source_mentions": [],
        "evidence_keys": set(),
        "ambiguous": False,
    }


def _record_update(updates: dict[str, dict[str, Any]], candidate_id: str, candidate: dict[str, Any],
                   passage: dict[str, Any], start: int, end: int, method: str,
                   ambiguous: bool = False) -> None:
    update = updates.setdefault(candidate_id, _empty_update())
    surface = passage.get("content", "")[start:end]
    update["evidence_count"] += 1
    update["passage_ids"].add(str(passage.get("id")))
    update["books"].add(str(passage.get("work_id", "")).split(":")[-1])
    update["section_types"].add(passage.get("section_type"))
    update["aliases"].add(surface)
    update["normalized_spellings"].add(normalize_match_surface(surface))
    update["discovery_methods"].add(method)
    update["ambiguous"] = update["ambiguous"] or ambiguous
    evidence = _evidence(passage, start, end, method)
    key = (evidence.get("passage_id"), tuple(evidence.get("span", [])))
    if key not in update["evidence_keys"] and len(update["supporting_source_mentions"]) < 8:
        update["supporting_source_mentions"].append(evidence)
        update["evidence_keys"].add(key)


def _materialize_update(candidate: dict[str, Any], update: dict[str, Any]) -> dict[str, Any]:
    record = copy.deepcopy(candidate)
    record["evidence_count"] = int(update["evidence_count"])
    record["distinct_passage_count"] = len(update["passage_ids"])
    record["book_slugs"] = sorted(update["books"])
    record["book_count"] = len(record["book_slugs"])
    record["section_types"] = sorted(x for x in update["section_types"] if x)
    record["aliases"] = sorted(update["aliases"])
    record["original_spellings"] = sorted(set(record.get("original_spellings", [])) | update["aliases"])
    record["normalized_spellings"] = sorted(update["normalized_spellings"])
    record["discovery_methods"] = sorted(update["discovery_methods"])
    record["supporting_source_mentions"] = list(update["supporting_source_mentions"])
    if update["ambiguous"]:
        record["ambiguity_status"] = "ambiguous_alias"
    record["status"] = "candidate"
    record["review_status"] = "candidate"
    record["verification_status"] = "corpus_evidence_candidate"
    return record


def _scan_delta(passages: list[dict[str, Any]], accepted: list[dict[str, Any]],
                upstream: list[dict[str, Any]]) -> dict[str, Any]:
    accepted_aliases = _accepted_alias_map(accepted)
    accepted_keys = set(accepted_aliases)
    candidates_by_id = {str(row.get("id")): row for row in upstream if row.get("id")}
    alias_to_ids: dict[str, list[str]] = defaultdict(list)
    alias_items: list[tuple[str, str]] = []
    for candidate in upstream:
        for alias in set(candidate.get("aliases", [])) | set(candidate.get("original_spellings", [])):
            normalized = normalize_match_surface(str(alias))
            normalized_ascii = normalize_surface(str(alias))
            if (len(normalized) >= 2 and normalized_ascii not in GENERIC_TERMS
                    and candidate.get("id") not in alias_to_ids[normalized]):
                alias_to_ids[normalized].append(str(candidate["id"]))
                alias_items.append((normalized, str(candidate["id"])))
    matcher = MultiPatternMatcher(alias_items)
    upstream_updates: dict[str, dict[str, Any]] = {}
    heuristic: dict[tuple[str, str], dict[str, Any]] = {}
    accepted_hits = Counter()
    method_hits = Counter()
    for passage in passages:
        content = str(passage.get("content", ""))
        for match in matcher.finditer(content):
            candidate_id = str(match["payload"])
            candidate = candidates_by_id.get(candidate_id)
            if candidate is None:
                continue
            normalized = match["normalized"]
            if len(alias_to_ids.get(normalized, [])) > 1:
                ambiguous = True
            else:
                ambiguous = False
            _record_update(upstream_updates, candidate_id, candidate, passage,
                           int(match["start"]), int(match["end"]), "upstream_alias_match", ambiguous)
            method_hits["upstream_alias_match"] += 1
        for match in CAPITALIZED_PHRASE.finditer(content):
            surface = match.group(0)
            normalized = normalize_surface(surface)
            words = normalized.split()
            if not words or normalized in GENERIC_TERMS:
                continue
            if words[0] in {"the", "this", "that", "chapter", "text", "verse", "when", "one", "thus"}:
                continue
            has_honorific = bool(set(words) & HONORIFIC_WORDS)
            # Preserve the original discovery rule's diacritic behavior without
            # treating a plain one-word capitalized token as an entity.
            has_diacritic = any(unicodedata.combining(char) for char in unicodedata.normalize("NFD", surface))
            if len(words) == 1 and not has_honorific and not has_diacritic:
                continue
            _add_candidate(heuristic, surface, passage, match.start(), match.end(),
                           "capitalized_phrase", accepted_keys, {})
            method_hits["capitalized_phrase"] += 1
        for match in DEFINITION_AFTER.finditer(content):
            _add_candidate(heuristic, match.group(1), passage, match.start(1), match.end(1),
                           "explicit_definition", accepted_keys, {})
            method_hits["explicit_definition"] += 1
        if passage.get("section_type") == "synonyms":
            for match in SYNONYM_TERM.finditer(content):
                surface = match.group(1).strip()
                if len(surface.split()) > 3 or not (
                        any(unicodedata.combining(char) for char in unicodedata.normalize("NFD", surface))
                        or any(char in surface for char in "ṁñṇṭḍśṣḥṛṝḷ")):
                    continue
                _add_candidate(heuristic, surface, passage, match.start(1), match.end(1),
                               "synonym_term", accepted_keys, {})
                method_hits["synonym_term"] += 1
        for match in INDIC_SCRIPT.finditer(content):
            _add_candidate(heuristic, match.group(0), passage, match.start(), match.end(),
                           "indic_script_term", accepted_keys, {})
            method_hits["indic_script_term"] += 1
        title = passage.get("title")
        if (isinstance(title, str) and len(title.split()) >= 2
                and not re.match(r"^(?:BG|SB|ISO)\b", title.strip(), re.IGNORECASE)):
            start = content.find(title)
            if start >= 0:
                _add_candidate(heuristic, title, passage, start, start + len(title),
                               "chapter_title", accepted_keys, {})
                method_hits["chapter_title"] += 1
    delta_upstream = [
        _materialize_update(candidates_by_id[candidate_id], update)
        for candidate_id, update in sorted(upstream_updates.items())
    ]
    delta_heuristic_all = [_finalize_record(record) for record in heuristic.values()]
    delta_heuristic = [record for record in delta_heuristic_all
                       if record.get("distinct_passage_count", 0) >= 2]
    for alias in accepted_aliases:
        # Accepted aliases are counted from the source matcher only when they
        # occur in the selected passages; this counter is populated below by a
        # conservative exact normalized lookup.
        accepted_hits.setdefault(alias, 0)
    for passage in passages:
        text = str(passage.get("content", ""))
        normalized_text = normalize_match_surface(text)
        for alias in accepted_aliases:
            if alias and alias in normalized_text:
                accepted_hits[alias] += 1
    return {
        "upstream_records": delta_upstream,
        "heuristic_records": delta_heuristic,
        "heuristic_records_below_recurrence": [
            record for record in delta_heuristic_all if record.get("distinct_passage_count", 0) < 2
        ],
        "accepted_alias_hits": dict(accepted_hits),
        "method_hits": dict(method_hits),
        "matcher_patterns": matcher.patterns,
        "matcher_trie_nodes": len(matcher.nodes),
    }


def _merge_records(existing: list[dict[str, Any]], delta: list[dict[str, Any]], run_id: str,
                   source_corpus_sha256: str) -> tuple[list[dict[str, Any]], int]:
    by_id = {str(row.get("id")): copy.deepcopy(row) for row in existing if row.get("id")}
    by_key = {(str(row.get("type", row.get("entity_type", "Term"))),
              canonical_key(str(row.get("canonical_name", row.get("label", ""))))): row
              for row in by_id.values()}
    added = 0
    for incoming in delta:
        incoming_id = str(incoming.get("id"))
        key = (str(incoming.get("type", incoming.get("entity_type", "Term"))),
               canonical_key(str(incoming.get("canonical_name", incoming.get("label", "")))))
        target = by_id.get(incoming_id) or by_key.get(key)
        if target is not None and any(
                str(batch.get("run_id")) == run_id
                for batch in (target.get("discovery_batches") or [])
                if isinstance(batch, dict)):
            # A retry after an interrupted merge must not double evidence
            # counts or supporting passages.
            continue
        if target is None:
            target = copy.deepcopy(incoming)
            # The incoming record already contains its delta counts.  Do not
            # add those counts to themselves below; only append the immutable
            # batch marker so a retry can be recognized.
            target["discovery_batches"] = list(target.get("discovery_batches") or [])
            target["discovery_batches"].append({
                "run_id": run_id,
                "source_corpus_sha256": source_corpus_sha256,
                "passages": int(incoming.get("distinct_passage_count", 0)),
                "evidence": int(incoming.get("evidence_count", 0)),
            })
            target["discovery_batches"] = target["discovery_batches"][-20:]
            by_id[incoming_id] = target
            by_key[key] = target
            added += 1
            continue
        old_mentions = list(target.get("supporting_source_mentions") or [])
        seen_mentions = {(m.get("passage_id"), tuple(m.get("span", []))) for m in old_mentions}
        for mention in incoming.get("supporting_source_mentions") or []:
            marker = (mention.get("passage_id"), tuple(mention.get("span", [])))
            if marker not in seen_mentions and len(old_mentions) < 8:
                old_mentions.append(copy.deepcopy(mention))
                seen_mentions.add(marker)
        target["supporting_source_mentions"] = old_mentions
        target["aliases"] = sorted(set(target.get("aliases", [])) | set(incoming.get("aliases", [])))
        target["original_spellings"] = sorted(set(target.get("original_spellings", [])) |
                                                set(incoming.get("original_spellings", [])))
        target["normalized_spellings"] = sorted(set(target.get("normalized_spellings", [])) |
                                                  set(incoming.get("normalized_spellings", [])))
        target["discovery_methods"] = sorted(set(target.get("discovery_methods", [])) |
                                               set(incoming.get("discovery_methods", [])))
        target["section_types"] = sorted(set(target.get("section_types", [])) |
                                          set(incoming.get("section_types", [])))
        target["book_slugs"] = sorted(set(target.get("book_slugs", [])) |
                                       set(incoming.get("book_slugs", [])))
        target["book_count"] = len(target["book_slugs"])
        target["evidence_count"] = int(target.get("evidence_count", 0)) + int(incoming.get("evidence_count", 0))
        target["distinct_passage_count"] = int(target.get("distinct_passage_count", 0)) + int(
            incoming.get("distinct_passage_count", 0))
        if incoming.get("ambiguity_status") == "ambiguous_alias":
            target["ambiguity_status"] = "ambiguous_alias"
        target["discovery_batches"] = list(target.get("discovery_batches") or [])
        batch = {"run_id": run_id, "source_corpus_sha256": source_corpus_sha256,
                 "passages": int(incoming.get("distinct_passage_count", 0)),
                 "evidence": int(incoming.get("evidence_count", 0))}
        if batch not in target["discovery_batches"]:
            target["discovery_batches"].append(batch)
        target["discovery_batches"] = target["discovery_batches"][-20:]
    rows = sorted(by_id.values(), key=lambda row: str(row.get("id", "")))
    return rows, added


def merge_existing_delta() -> dict[str, Any]:
    """Merge the last validated delta exactly once, without rescanning text."""

    started = time.perf_counter()
    delta = _read_jsonl(CANDIDATE_DELTA_PATH)
    if not delta:
        report = {"version": DELTA_VERSION, "status": "no_delta_to_merge", "merged": 0}
        write_json(REPORT_PATH, report)
        return report
    checkpoint = {}
    if CHECKPOINT_PATH.exists():
        try:
            checkpoint = json.loads(CHECKPOINT_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            checkpoint = {}
    run_id = str(checkpoint.get("run_id") or "")
    corpus_hash = _file_fingerprint(PASSAGES_PATH)
    expected_hash = str(checkpoint.get("source_corpus_sha256") or "")
    if expected_hash and expected_hash != corpus_hash:
        report = {"version": DELTA_VERSION, "status": "stale_delta_rejected",
                  "expected_corpus_sha256": expected_hash, "current_corpus_sha256": corpus_hash,
                  "merged": 0}
        write_json(REPORT_PATH, report)
        return report
    # Validate every persisted span before changing the main registry.
    passages = {row.get("id"): row for row in _load_passages()}
    checked = valid = 0
    invalid: list[dict[str, Any]] = []
    for record in delta:
        for evidence in record.get("supporting_source_mentions") or []:
            checked += 1
            passage = passages.get(evidence.get("passage_id"))
            start, end = evidence.get("span", [-1, -1])
            ok = bool(
                passage
                and evidence.get("text_sha256") == passage.get("text_sha256")
                and 0 <= start <= end <= len(str(passage.get("content", "")))
                and str(passage.get("content", ""))[start:end] == evidence.get("quote")
            )
            if ok:
                valid += 1
            elif len(invalid) < 20:
                invalid.append({"candidate_id": record.get("id"),
                                "passage_id": evidence.get("passage_id"),
                                "span": evidence.get("span")})
    if invalid or checked != valid:
        report = {"version": DELTA_VERSION, "status": "evidence_validation_failed",
                  "evidence_checked": checked, "evidence_valid": valid,
                  "invalid_evidence": invalid, "merged": 0}
        write_json(REPORT_PATH, report)
        return report
    existing = _registry_records("candidates")
    # Count rows already carrying this run marker so a recovery invocation can
    # report an accurate no-op instead of claiming that every delta row was
    # merged again.
    existing_by_id = {str(row.get("id")): row for row in existing if row.get("id")}
    existing_by_key = {(str(row.get("type", row.get("entity_type", "Term"))),
                       canonical_key(str(row.get("canonical_name", row.get("label", ""))))): row
                       for row in existing}
    idempotent_skips = 0
    for incoming in delta:
        key = (str(incoming.get("type", incoming.get("entity_type", "Term"))),
               canonical_key(str(incoming.get("canonical_name", incoming.get("label", "")))))
        target = existing_by_id.get(str(incoming.get("id"))) or existing_by_key.get(key)
        if target is not None and any(str(batch.get("run_id")) == run_id
                                      for batch in (target.get("discovery_batches") or [])
                                      if isinstance(batch, dict)):
            idempotent_skips += 1
    merged, added = _merge_records(existing, delta, run_id, corpus_hash)
    write_jsonl(REGISTRY_FILES["candidates"], merged)
    unresolved = _registry_records("unresolved")
    unresolved_by_id = {str(row.get("id")): row for row in unresolved if row.get("id")}
    for row in delta:
        if row.get("ambiguity_status") not in {None, "clear", "upstream_candidate"}:
            unresolved_by_id[str(row.get("id"))] = {
                **row, "resolution_reason": "ambiguous_alias", "status": "unresolved"
            }
    write_jsonl(REGISTRY_FILES["unresolved"], sorted(unresolved_by_id.values(), key=lambda row: str(row.get("id", ""))))
    from registry_expansion import refresh_registry_manifest
    refresh_registry_manifest({"operation": "incremental_seed_discovery_merge", "run_id": run_id,
                              "delta_records": len(delta), "new_candidate_records": added,
                              "evidence_checked": checked, "evidence_valid": valid})
    report = {"version": DELTA_VERSION, "run_id": run_id,
              "status": "merged_candidate_delta", "delta_records": len(delta),
              "new_candidate_records": added, "evidence_checked": checked,
              "evidence_valid": valid, "merged": len(delta) - idempotent_skips,
              "runtime_seconds": round(time.perf_counter() - started, 3),
              "candidate_only": True,
              "idempotent_skips": idempotent_skips,
              "rows_merged_this_call": len(delta) - idempotent_skips,
              "discovery_report": _compact_delta_report(checkpoint.get("report"))}
    checkpoint["merge_status"] = "merged"
    checkpoint["merged_candidate_records"] = len(delta)
    checkpoint["new_candidate_records"] = added
    checkpoint["merge_report"] = report
    checkpoint["merged_at"] = time.time()
    write_json(CHECKPOINT_PATH, checkpoint)
    write_json(REPORT_PATH, report)
    return report


def repair_legacy_merge_counts() -> dict[str, Any]:
    """Repair counts produced by the pre-idempotency first merge implementation.

    The initial delta merge copied a new record and then added its delta counts
    once more.  The immutable delta and batch marker make the correction
    deterministic: subtract each run's incoming counts exactly once from the
    matching candidate.  A marker makes this maintenance operation resumable.
    """
    if MERGE_REPAIR_PATH.exists():
        try:
            prior = json.loads(MERGE_REPAIR_PATH.read_text(encoding="utf-8"))
            if prior.get("status") == "complete":
                return prior
        except (OSError, json.JSONDecodeError):
            pass
    delta = _read_jsonl(CANDIDATE_DELTA_PATH)
    checkpoint: dict[str, Any] = {}
    if CHECKPOINT_PATH.exists():
        try:
            checkpoint = json.loads(CHECKPOINT_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            checkpoint = {}
    run_id = str(checkpoint.get("run_id") or "")
    if not delta or not run_id:
        result = {"version": MERGE_COUNT_REPAIR_VERSION, "status": "not_applicable",
                  "reason": "missing_delta_or_checkpoint_run_id", "repaired_candidates": 0}
        write_json(MERGE_REPAIR_PATH, result)
        return result
    existing = _registry_records("candidates")
    by_id = {str(row.get("id")): row for row in existing if row.get("id")}
    by_key = {(str(row.get("type", row.get("entity_type", "Term"))),
               canonical_key(str(row.get("canonical_name", row.get("label", ""))))): row
               for row in existing}
    incoming: dict[str, dict[str, int]] = defaultdict(lambda: {"evidence": 0, "passages": 0, "rows": 0})
    unresolved_rows = 0
    for row in delta:
        key = (str(row.get("type", row.get("entity_type", "Term"))),
               canonical_key(str(row.get("canonical_name", row.get("label", "")))))
        target = by_id.get(str(row.get("id"))) or by_key.get(key)
        if target is None or not any(str(batch.get("run_id")) == run_id
                                     for batch in (target.get("discovery_batches") or [])
                                     if isinstance(batch, dict)):
            unresolved_rows += 1
            continue
        marker = str(target.get("id"))
        incoming[marker]["evidence"] += int(row.get("evidence_count", 0))
        incoming[marker]["passages"] += int(row.get("distinct_passage_count", 0))
        incoming[marker]["rows"] += 1
    repaired = []
    for marker, counts in incoming.items():
        target = by_id.get(marker)
        if target is None:
            continue
        before_evidence = int(target.get("evidence_count", 0))
        before_passages = int(target.get("distinct_passage_count", 0))
        target["evidence_count"] = max(0, before_evidence - counts["evidence"])
        target["distinct_passage_count"] = max(0, before_passages - counts["passages"])
        repaired.append({"id": marker, "evidence_subtracted": counts["evidence"],
                         "passages_subtracted": counts["passages"],
                         "rows": counts["rows"]})
    write_jsonl(REGISTRY_FILES["candidates"], sorted(existing, key=lambda row: str(row.get("id", ""))))
    from registry_expansion import refresh_registry_manifest
    refresh_registry_manifest({"operation": "repair_incremental_seed_merge_counts",
                              "run_id": run_id, "repaired_candidates": len(repaired),
                              "unresolved_delta_rows": unresolved_rows})
    result = {"version": MERGE_COUNT_REPAIR_VERSION, "status": "complete", "run_id": run_id,
              "delta_rows": len(delta), "repaired_candidates": len(repaired),
              "unresolved_delta_rows": unresolved_rows,
              "evidence_subtracted": sum(row["evidence_subtracted"] for row in repaired),
              "passages_subtracted": sum(row["passages_subtracted"] for row in repaired),
              "candidate_only": True}
    checkpoint["merge_count_repair"] = result
    write_json(CHECKPOINT_PATH, checkpoint)
    write_json(MERGE_REPAIR_PATH, result)
    return result


def _write_manifest(passages: list[dict[str, Any]], prior: dict[str, dict[str, Any]],
                    selected_ids: set[str], run_id: str) -> None:
    rows = []
    for passage in sorted(passages, key=lambda row: str(row.get("id", ""))):
        pid = str(passage.get("id"))
        if pid in selected_ids:
            status = "processed_incremental"
        elif pid in prior:
            status = str(prior[pid].get("discovery_status") or "unchanged")
        else:
            status = "prior_snapshot_untracked"
        rows.append(_passage_manifest_row(passage, status=status,
                                          run_id=run_id if pid in selected_ids else prior.get(pid, {}).get("last_discovery_run_id")))
    write_jsonl(MANIFEST_PATH, rows)


def run_incremental_discovery(*, merge: bool = False, allow_changed: bool = False) -> dict[str, Any]:
    started = time.perf_counter()
    passages = _load_passages()
    prior_manifest = _load_manifest()
    full_discovery_checkpoint: dict[str, Any] = {}
    if REGISTRY_FILES["checkpoint"].exists():
        try:
            full_discovery_checkpoint = json.loads(REGISTRY_FILES["checkpoint"].read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            full_discovery_checkpoint = {}
    incremental_checkpoint: dict[str, Any] = {}
    if CHECKPOINT_PATH.exists():
        try:
            incremental_checkpoint = json.loads(CHECKPOINT_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            incremental_checkpoint = {}
    # Before the first incremental manifest exists, use the historical full
    # scan timestamp to bound the safe direct-acquisition delta.  Thereafter
    # the incremental checkpoint is only informational; exact ID/hash
    # comparison comes from the manifest.
    prior_checkpoint = full_discovery_checkpoint if not prior_manifest else incremental_checkpoint
    prior_report: dict[str, Any] = {}
    if REPORT_PATH.exists():
        try:
            prior_report = json.loads(REPORT_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            prior_report = {}
    # The checkpoint is the authoritative last scan result.  A later
    # no-change invocation may have replaced REPORT_PATH with a summary from
    # an older discovery implementation, so prefer the checkpoint over that
    # display artifact.
    persisted_delta_report = _compact_delta_report(incremental_checkpoint.get("report"))
    if not persisted_delta_report:
        persisted_delta_report = prior_report.get("last_completed_delta")
    if not isinstance(persisted_delta_report, dict):
        persisted_delta_report = {}
    selection = _select_delta(passages, prior_manifest, prior_checkpoint, allow_changed=allow_changed)
    corpus_hash = _file_fingerprint(PASSAGES_PATH)
    run_id = "seed-delta:" + sha(corpus_hash + str(time.time_ns()))[:24]
    report: dict[str, Any] = {
        "version": DELTA_VERSION,
        "run_id": run_id,
        "status": "blocked_changed_passages" if selection["blocked_changed"] else "started",
        "source_corpus_sha256": corpus_hash,
        "passages_total": len(passages),
        "manifest_passages_before": len(prior_manifest),
        "new_passages": len(selection["new"]),
        "changed_passages": len(selection["changed"]),
        "selected_passages": len(selection["selected"]),
        "selection_basis": selection["selection_basis"],
        "merge_requested": merge,
        "allow_changed": allow_changed,
        "manifest_path": str(MANIFEST_PATH.relative_to(ROOT)),
        "candidate_only": True,
    }
    if selection["blocked_changed"]:
        report["changed_passage_ids_sample"] = [row.get("id") for row in selection["changed"][:20]]
        if persisted_delta_report:
            report["last_completed_delta"] = persisted_delta_report
        write_json(REPORT_PATH, {**report, "runtime_seconds": round(time.perf_counter() - started, 3)})
        return report
    if not selection["selected"]:
        _write_manifest(passages, prior_manifest, set(), run_id)
        if persisted_delta_report:
            report["last_completed_delta"] = persisted_delta_report
        report.update({"status": "no_changes", "runtime_seconds": round(time.perf_counter() - started, 3)})
        write_json(REPORT_PATH, report)
        return report
    accepted = _registry_records("accepted")
    upstream = _registry_records("upstream_candidates")
    scan = _scan_delta(selection["selected"], accepted, upstream)
    delta_records = scan["upstream_records"] + scan["heuristic_records"]
    write_jsonl(RAW_DELTA_PATH, delta_records + scan["heuristic_records_below_recurrence"])
    write_jsonl(CANDIDATE_DELTA_PATH, delta_records)
    write_jsonl(PENDING_DELTA_PATH, scan["heuristic_records_below_recurrence"])
    merged_count = 0
    if merge:
        existing = _registry_records("candidates")
        merged, merged_count = _merge_records(existing, delta_records, run_id, corpus_hash)
        write_jsonl(REGISTRY_FILES["candidates"], merged)
        # Keep unresolved lifecycle append-only; downstream classification and
        # evidence repair are run explicitly after this merge.
        unresolved = _registry_records("unresolved")
        unresolved_by_id = {str(row.get("id")): row for row in unresolved if row.get("id")}
        for row in delta_records:
            if row.get("ambiguity_status") not in {None, "clear", "upstream_candidate"}:
                unresolved_by_id[str(row.get("id"))] = {
                    **row, "resolution_reason": "ambiguous_alias", "status": "unresolved"
                }
        write_jsonl(REGISTRY_FILES["unresolved"], sorted(unresolved_by_id.values(), key=lambda row: str(row.get("id", ""))))
    _write_manifest(passages, prior_manifest, {str(row.get("id")) for row in selection["selected"]}, run_id)
    report.update({
        "status": "merged_candidate_delta" if merge else "candidate_delta_ready",
        "upstream_alias_records": len(scan["upstream_records"]),
        "heuristic_candidate_records": len(scan["heuristic_records"]),
        "heuristic_below_recurrence": len(scan["heuristic_records_below_recurrence"]),
        "candidate_records_merged": merged_count,
        "method_hits": scan["method_hits"],
        "matcher": {"algorithm": "Aho-Corasick", "patterns": scan["matcher_patterns"],
                    "trie_nodes": scan["matcher_trie_nodes"]},
        "outputs": {"raw_delta": str(RAW_DELTA_PATH.relative_to(ROOT)),
                    "candidate_delta": str(CANDIDATE_DELTA_PATH.relative_to(ROOT)),
                    "pending_delta": str(PENDING_DELTA_PATH.relative_to(ROOT)),
                    "manifest": str(MANIFEST_PATH.relative_to(ROOT))},
        "runtime_seconds": round(time.perf_counter() - started, 3),
    })
    report["last_completed_delta"] = _compact_delta_report(report)
    checkpoint = {
        "version": DELTA_VERSION,
        "run_id": run_id,
        "source_corpus_sha256": corpus_hash,
        "selected_passages": len(selection["selected"]),
        "selected_passage_ids_sha256": sha("\n".join(sorted(str(row.get("id")) for row in selection["selected"]))),
        "candidate_delta_sha256": _file_fingerprint(CANDIDATE_DELTA_PATH),
        "merged_candidate_count": merged_count,
        "completed_at": time.time(),
        "report": report,
    }
    write_json(CHECKPOINT_PATH, checkpoint)
    write_json(REPORT_PATH, report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--merge", action="store_true", help="merge validated candidate delta into registry/candidates.jsonl")
    parser.add_argument("--merge-existing-delta", action="store_true",
                        help="merge the persisted delta without rescanning passages")
    parser.add_argument("--allow-changed", action="store_true", help="process changed existing IDs; default is safe refusal")
    args = parser.parse_args()
    result = (merge_existing_delta() if args.merge_existing_delta else
              run_incremental_discovery(merge=args.merge, allow_changed=args.allow_changed))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
