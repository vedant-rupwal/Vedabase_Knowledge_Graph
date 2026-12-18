"""Authenticated Hugging Face Space provider for the existing semantic engine.

This adapter deliberately mirrors the Groq candidate boundary: it does not
transmit canonical passages unless both the command-line flag and explicit
environment authorization are present, and all model output remains pending
review with exact source evidence checks.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from pipeline import read_jsonl, sha, write_json, write_jsonl
from registry_expansion import _iter_jsonl, normalize_surface
from ontology_engine import validate_candidate_rows

import groq_semantic as _semantic_helpers


ROOT = Path(__file__).resolve().parent
CACHE_ROOT = ROOT / "cache" / "hf_space"
RESPONSE_ROOT = CACHE_ROOT / "responses"
CHECKPOINT_PATH = CACHE_ROOT / "checkpoint.json"
LEDGER_PATH = CACHE_ROOT / "request_ledger.jsonl"
STATUS_PATH = ROOT / "reports" / "hf_space_provider_status.json"
REPORT_PATH = ROOT / "reports" / "hf_space_semantic_batch.json"
OUTPUT_PATH = ROOT / "graph" / "candidates" / "hf_space_semantic_extractions.jsonl"
RELATIONSHIP_PATH = ROOT / "graph" / "candidates" / "hf_space_semantic_relationships.jsonl"
ENTITY_PATH = ROOT / "graph" / "candidates" / "hf_space_semantic_entities.jsonl"
EVENT_PATH = ROOT / "graph" / "candidates" / "hf_space_semantic_events.jsonl"
PROMPT_VERSION = "hf-space-llama-cpp-semantic-v1"
DEFAULT_SPACE_URL = ""
DEFAULT_MODEL = "Qwen/Qwen2.5-3B-Instruct-GGUF:qwen2.5-3b-instruct-q4_k_m.gguf"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_int(value: str | None, default: int = 0) -> int:
    try:
        return max(0, int(value or default))
    except (TypeError, ValueError):
        return default


def _safe_float(value: str | None, default: float = 0.0) -> float:
    try:
        return max(0.0, float(value or default))
    except (TypeError, ValueError):
        return default


def _env_status() -> dict[str, Any]:
    url = os.environ.get("HF_SPACE_URL", DEFAULT_SPACE_URL).rstrip("/")
    api_key = os.environ.get("HF_SPACE_API_KEY")
    authorization = os.environ.get("HF_SPACE_REMOTE_PROCESSING_AUTHORIZED", "")
    zero_cost = os.environ.get("HF_SPACE_ZERO_COST_CONFIRMED", "")
    return {
        "provider": "huggingface_space",
        "space_url_configured": bool(url),
        "space_url": url or None,
        "api_key_present": bool(api_key),
        "api_key_length": len(api_key) if api_key else 0,
        "model": os.environ.get("HF_SPACE_MODEL", DEFAULT_MODEL),
        "remote_processing_authorized": authorization.casefold() in {"1", "true", "yes"},
        "zero_cost_confirmed": zero_cost.casefold() in {"1", "true", "yes"},
        "max_authorized_inference_usd": _safe_float(os.environ.get("HF_SPACE_MAX_AUTHORIZED_USD"), 0.0),
        "max_requests_per_run": _safe_int(os.environ.get("HF_SPACE_MAX_REQUESTS_PER_RUN"), 0),
        "max_tokens_per_run": _safe_int(os.environ.get("HF_SPACE_MAX_TOKENS_PER_RUN"), 0),
        "external_transmission": False,
        "credentials_exposed": False,
    }


def _load_checkpoint() -> dict[str, Any]:
    if CHECKPOINT_PATH.exists():
        try:
            return json.loads(CHECKPOINT_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    return {
        "version": "hf-space-quota-checkpoint-v1", "created_at": _now(), "updated_at": _now(),
        "request_count": 0, "cache_hit_count": 0, "input_tokens": 0,
        "output_tokens": 0, "total_tokens": 0, "estimated_cost_usd": 0.0,
        "last_status": "not_started", "last_error": None, "quota_exhausted": False,
        "rate_limit_headers": {},
    }


def _save_checkpoint(state: dict[str, Any]) -> None:
    state["updated_at"] = _now()
    CHECKPOINT_PATH.parent.mkdir(parents=True, exist_ok=True)
    write_json(CHECKPOINT_PATH, state)


def provider_status() -> dict[str, Any]:
    status = _env_status()
    checkpoint = _load_checkpoint()
    status.update({
        "status": "ready" if status["space_url_configured"] and status["api_key_present"] else "blocked_space_not_configured",
        "checkpoint": checkpoint,
        "checkpoint_path": str(CHECKPOINT_PATH.relative_to(ROOT)),
        "request_ledger_path": str(LEDGER_PATH.relative_to(ROOT)),
        "remote_canonical_text_gate": (
            "requires --allow-remote-corpus, HF_SPACE_REMOTE_PROCESSING_AUTHORIZED=true, "
            "HF_SPACE_ZERO_COST_CONFIRMED=true and HF_SPACE_MAX_AUTHORIZED_USD=0"
        ),
    })
    write_json(STATUS_PATH, status)
    return status


def _schema() -> dict[str, Any]:
    return {
        "type": "object", "additionalProperties": False,
        "properties": {
            "results": {"type": "array", "items": {
                "type": "object", "additionalProperties": False,
                "properties": {
                    "passage_id": {"type": "string"},
                    "relationships": {"type": "array", "items": {"type": "object"}},
                    "entities": {"type": "array", "items": {"type": "object"}},
                    "events": {"type": "array", "items": {"type": "object"}},
                },
                "required": ["passage_id", "relationships", "entities", "events"],
            }}
        },
        "required": ["results"],
    }


class HFSpaceProvider:
    provider_id = "huggingface_space_llama_cpp_qwen25_3b_q4km_v1"

    def __init__(self, *, batch_size: int = 1, timeout: float = 600.0,
                 max_retries: int = 1, session: requests.Session | None = None,
                 model: str | None = None, max_tokens: int | None = None,
                 reasoning_effort: str | None = None):
        self.base_url = os.environ.get("HF_SPACE_URL", DEFAULT_SPACE_URL).rstrip("/")
        self.api_key = os.environ.get("HF_SPACE_API_KEY")
        self.model = model or os.environ.get("HF_SPACE_MODEL", DEFAULT_MODEL)
        self.reasoning_effort = reasoning_effort or os.environ.get("HF_SPACE_REASONING_EFFORT")
        configured_tokens = _safe_int(os.environ.get("HF_SPACE_MAX_OUTPUT_TOKENS"), 768)
        self.max_tokens = max(1, int(max_tokens)) if max_tokens is not None else max(1, configured_tokens)
        self.batch_size = max(1, batch_size)
        self.timeout = max(5.0, timeout)
        self.max_retries = max(0, max_retries)
        self.session = session or requests.Session()
        self.available = bool(self.base_url and self.api_key)
        self.load_error = None if self.available else "HF_SPACE_URL or HF_SPACE_API_KEY is not configured"
        self.checkpoint = _load_checkpoint()

    def _cache_key(self, items: list[dict[str, Any]]) -> str:
        payload = {
            "provider": self.provider_id, "model": self.model, "reasoning_effort": self.reasoning_effort,
            "max_tokens": self.max_tokens, "prompt_version": PROMPT_VERSION,
            "items": [{
                "passage_id": item.get("passage", {}).get("id"),
                "source_text_sha256": item.get("passage", {}).get("text_sha256"),
                "candidate_id": (item.get("candidate") or {}).get("id"),
            } for item in items],
        }
        return sha(json.dumps(payload, ensure_ascii=False, sort_keys=True))

    @staticmethod
    def _messages(items: list[dict[str, Any]]) -> list[dict[str, str]]:
        passages = []
        for item in items:
            passage = item.get("passage") or {}
            candidate = item.get("candidate") or {}
            passages.append({
                "passage_id": passage.get("id"),
                "source_text_sha256": passage.get("text_sha256"),
                "section_type": passage.get("section_type"),
                "candidate": candidate,
                "content": passage.get("content", ""),
            })
        system = (
            "Extract explicit evidence-backed Vaiṣṇava knowledge. Return only the requested JSON schema. "
            "Handle appositives, subordinate clauses, parentheses, nested genealogy and multiple entities. "
            "Do not infer from proximity; preserve negation, hypothetical language and reported speech. "
            "Distinguish instructions from enduring teacher-disciple relations. Preserve unknown entities. "
            "Every relationship needs an exact evidence_quote and evidence_span where possible."
        )
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps({"passages": passages}, ensure_ascii=False)},
        ]

    @staticmethod
    def _parse_content(content: Any) -> dict[str, Any] | None:
        if isinstance(content, list):
            content = "".join(str(part.get("text", "")) if isinstance(part, dict) else str(part) for part in content)
        try:
            value = json.loads(str(content or ""))
        except json.JSONDecodeError:
            return None
        return value if isinstance(value, dict) else None

    def _request(self, items: list[dict[str, Any]], cache_key: str, force: bool = False) -> dict[str, Any]:
        RESPONSE_ROOT.mkdir(parents=True, exist_ok=True)
        cache_path = RESPONSE_ROOT / f"{cache_key}.json"
        if cache_path.exists() and not force:
            try:
                cached = json.loads(cache_path.read_text(encoding="utf-8"))
                self.checkpoint["cache_hit_count"] = self.checkpoint.get("cache_hit_count", 0) + 1
                self.checkpoint["last_status"] = "cache_hit"
                _save_checkpoint(self.checkpoint)
                return {**cached, "cache_hit": True}
            except (OSError, json.JSONDecodeError):
                pass
        if not self.available:
            return {"status": "blocked_provider_unavailable", "results": [], "usage": {}, "cache_hit": False,
                    "cache_key": cache_key, "error": self.load_error}
        max_requests = _safe_int(os.environ.get("HF_SPACE_MAX_REQUESTS_PER_RUN"), 0)
        max_tokens = _safe_int(os.environ.get("HF_SPACE_MAX_TOKENS_PER_RUN"), 0)
        if self.checkpoint.get("quota_exhausted") or (
            max_requests and self.checkpoint.get("request_count", 0) >= max_requests
        ) or (max_tokens and self.checkpoint.get("total_tokens", 0) >= max_tokens):
            self.checkpoint["quota_exhausted"] = True
            self.checkpoint["last_status"] = "quota_exhausted_checkpoint_preserved"
            _save_checkpoint(self.checkpoint)
            return {"status": "quota_exhausted_checkpoint_preserved", "results": [], "usage": {},
                    "cache_hit": False, "cache_key": cache_key}
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"}
        body = {
            "model": self.model, "messages": self._messages(items), "temperature": 0,
            "max_tokens": self.max_tokens,
            "response_format": {"type": "json_schema", "json_schema": {
                "name": "vedabase_kg_extraction", "strict": True, "schema": _schema()
            }},
        }
        if self.reasoning_effort:
            body["reasoning_effort"] = self.reasoning_effort
        last_error = None
        for attempt in range(self.max_retries + 1):
            try:
                response = self.session.post(
                    f"{self.base_url}/v1/chat/completions", headers=headers, json=body, timeout=self.timeout
                )
                if response.status_code == 429:
                    self.checkpoint["quota_exhausted"] = True
                response.raise_for_status()
                payload = response.json()
                choices = payload.get("choices") or []
                content = choices[0].get("message", {}).get("content", "") if choices else ""
                parsed = self._parse_content(content)
                results = parsed.get("results", []) if isinstance(parsed, dict) else []
                usage = payload.get("usage") or {}
                record = {
                    "status": "request_complete", "cache_key": cache_key, "parsed": parsed,
                    "results": [row for row in results if isinstance(row, dict)], "usage": usage,
                    "headers": {key: value for key, value in response.headers.items()
                                if str(key).casefold().startswith("x-ratelimit") or str(key).casefold() == "retry-after"},
                    "cache_hit": False, "retrieved_at": _now(),
                }
                cache_path.write_text(json.dumps(record, ensure_ascii=False, sort_keys=True), encoding="utf-8")
                self._record_request(items, record)
                return record
            except Exception as exc:  # pragma: no cover - remote dependency path
                last_error = exc
                if attempt < self.max_retries:
                    time.sleep(min(8.0, 2.0 ** attempt))
        self.checkpoint["last_status"] = "request_failed"
        self.checkpoint["last_error"] = type(last_error).__name__ if last_error else "unknown_error"
        _save_checkpoint(self.checkpoint)
        return {"status": "request_failed", "results": [], "usage": {}, "cache_hit": False,
                "cache_key": cache_key, "error_type": type(last_error).__name__ if last_error else "unknown_error"}

    def _record_request(self, items: list[dict[str, Any]], record: dict[str, Any]) -> None:
        usage = record.get("usage") or {}
        prompt = int(usage.get("prompt_tokens", 0) or 0)
        completion = int(usage.get("completion_tokens", usage.get("output_tokens", 0)) or 0)
        total = int(usage.get("total_tokens", prompt + completion) or 0)
        self.checkpoint["request_count"] = self.checkpoint.get("request_count", 0) + 1
        self.checkpoint["input_tokens"] = self.checkpoint.get("input_tokens", 0) + prompt
        self.checkpoint["output_tokens"] = self.checkpoint.get("output_tokens", 0) + completion
        self.checkpoint["total_tokens"] = self.checkpoint.get("total_tokens", 0) + total
        self.checkpoint["estimated_cost_usd"] = 0.0
        self.checkpoint["last_status"] = record.get("status")
        self.checkpoint["last_error"] = None
        self.checkpoint["rate_limit_headers"] = record.get("headers") or {}
        _save_checkpoint(self.checkpoint)
        LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LEDGER_PATH.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps({
                "timestamp": _now(), "status": record.get("status"), "cache_key": record.get("cache_key"),
                "passage_ids": [item.get("passage", {}).get("id") for item in items],
                "source_hashes": [item.get("passage", {}).get("text_sha256") for item in items],
                "model": self.model, "usage": usage, "headers": record.get("headers") or {},
                "external_transmission": True,
            }, ensure_ascii=False, sort_keys=True) + "\n")

    def extract_batch(self, items: list[dict[str, Any]], *, force: bool = False,
                      remote_authorized: bool = False) -> list[dict[str, Any]]:
        if not remote_authorized:
            return [{
                "id": "hf-space-extraction:" + sha(str(item.get("passage", {}).get("id")) + self.model)[:24],
                "provider_id": self.provider_id, "model": self.model,
                "passage_id": item.get("passage", {}).get("id"),
                "source_text_sha256": item.get("passage", {}).get("text_sha256"),
                "status": "blocked_remote_processing_not_authorized", "parse_status": "not_run",
                "model_result": {}, "relationships": [], "entities": [], "events": [],
                "review_status": "pending_review", "promotion_authorized": False,
                "external_transmission": False,
            } for item in items]
        rows: list[dict[str, Any]] = []
        for offset in range(0, len(items), self.batch_size):
            batch = items[offset:offset + self.batch_size]
            cache_key = self._cache_key(batch)
            response = self._request(batch, cache_key, force=force)
            by_passage = {str(row.get("passage_id")): row for row in response.get("results", []) if isinstance(row, dict)}
            for item in batch:
                passage = item.get("passage") or {}
                model_row = by_passage.get(str(passage.get("id")))
                rows.append({
                    "id": "hf-space-extraction:" + sha(str(passage.get("id")) + str(passage.get("text_sha256")) + self.model + PROMPT_VERSION)[:24],
                    "provider_id": self.provider_id, "model": self.model, "prompt_version": PROMPT_VERSION,
                    "passage_id": passage.get("id"), "source_text_sha256": passage.get("text_sha256"),
                    "candidate_id": (item.get("candidate") or {}).get("id"),
                    "status": response.get("status"),
                    "parse_status": "structured_json" if model_row is not None else "missing_passage_result",
                    "model_result": model_row or {},
                    "relationships": (model_row or {}).get("relationships", []),
                    "entities": (model_row or {}).get("entities", []),
                    "events": (model_row or {}).get("events", []),
                    "usage": response.get("usage") or {}, "cache_key": cache_key,
                    "cache_hit": bool(response.get("cache_hit")),
                    "review_status": "pending_review", "promotion_authorized": False,
                    "external_transmission": response.get("status") == "request_complete",
                })
        return rows


def _registry_maps() -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[dict[str, Any]]]]:
    accepted: dict[str, list[dict[str, Any]]] = {}
    candidates: dict[str, list[dict[str, Any]]] = {}
    files = {
        "accepted": ROOT / "registry" / "accepted.jsonl",
        "candidate": ROOT / "registry" / "candidate_entities.jsonl",
    }
    for path, target in ((files["accepted"], accepted), (files["candidate"], candidates)):
        for row in _iter_jsonl(path):
            values = [row.get("canonical_name"), row.get("label"), *(row.get("aliases") or []),
                      *(row.get("alternative_names") or [])]
            for value in values:
                key = normalize_surface(str(value or ""))
                if key:
                    target.setdefault(key, []).append(row)
    return accepted, candidates


def _resolve_surface(surface: str | None, passage: dict[str, Any], role: str,
                     accepted: dict[str, list[dict[str, Any]]], candidates: dict[str, list[dict[str, Any]]],
                     entity_rows: dict[str, dict[str, Any]], proposed_type: str | None) -> tuple[str | None, dict[str, Any]]:
    clean = str(surface or "").strip()
    key = normalize_surface(clean)
    proposed_type = proposed_type if proposed_type in _semantic_helpers._ontology_node_types() else _semantic_helpers.UNRESOLVED_ENTITY_TYPE
    if proposed_type in {"TextSection", "Passage"}:
        passage_keys = {normalize_surface(str(passage.get("id") or "")),
                        normalize_surface(str(passage.get("reference") or ""))}
        if key in passage_keys:
            return passage.get("id"), {"surface": clean, "resolution_status": "passage_level_subject",
                                       "candidate_ids": [], "entity_type": "TextSection"}
    accepted_ids = sorted({row.get("id") for row in accepted.get(key, []) if row.get("id")})
    candidate_ids = sorted({row.get("id") for row in candidates.get(key, []) if row.get("id")})
    if len(accepted_ids) == 1:
        return accepted_ids[0], {"surface": clean, "resolution_status": "accepted_registry_identity", "candidate_ids": []}
    if len(candidate_ids) == 1:
        return candidate_ids[0], {"surface": clean, "resolution_status": "existing_candidate_identity", "candidate_ids": candidate_ids}
    if not clean:
        return None, {"surface": clean, "resolution_status": "missing_surface", "candidate_ids": candidate_ids}
    entity_id = "candidate:hf-space-entity:" + sha(normalize_surface(clean) + passage.get("id", "") + role)[:24]
    entity_rows.setdefault(entity_id, {
        "id": entity_id, "canonical_name": clean, "label": clean, "aliases": [clean],
        "type": proposed_type, "entity_type": proposed_type,
        "candidate_state": "hf_space_model_candidate", "verification_status": "pending_review",
        "discovery_methods": ["hf_space_llama_cpp_v1"], "identity_resolution_candidates": candidate_ids,
        "ambiguity_status": "unresolved_identity" if candidate_ids else "new_entity_candidate",
        "supporting_source_mentions": [{
            "passage_id": passage.get("id"), "quote": clean, "span": None,
            "text_sha256": passage.get("text_sha256"), "section_type": passage.get("section_type"),
            "source_url": passage.get("url"),
        }], "promotion_authorized": False,
    })
    return entity_id, {"surface": clean, "resolution_status": "new_or_ambiguous_model_candidate", "candidate_ids": candidate_ids}


def materialize_model_candidates(rows: list[dict[str, Any]], passages: dict[str, dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    accepted, candidates = _registry_maps()
    entity_rows: dict[str, dict[str, Any]] = {}
    relationship_rows: list[dict[str, Any]] = []
    event_rows: list[dict[str, Any]] = []
    for row in rows:
        passage = passages.get(row.get("passage_id"))
        if not passage:
            continue
        result = row.get("model_result") or {}
        for index, entity in enumerate(result.get("entities", []) if isinstance(result, dict) else []):
            if not isinstance(entity, dict):
                continue
            evidence, evidence_valid = _semantic_helpers._evidence_for_relation(entity, passage)
            surface = entity.get("surface") or entity.get("entity_surface") or entity.get("canonical_name")
            entity_id, resolution = _resolve_surface(
                surface, passage, "entity", accepted, candidates, entity_rows,
                entity.get("entity_type"))
            if not entity_id or not evidence_valid:
                continue
            if entity_id in entity_rows:
                entity_rows[entity_id]["standalone_entity_mention"] = True
                entity_rows[entity_id]["supporting_source_mentions"][-1]["entity_index"] = index
            else:
                resolved_row = next((candidate_row for bucket in accepted.values() for candidate_row in bucket
                                     if candidate_row.get("id") == entity_id), None)
                resolved_row = resolved_row or next((candidate_row for bucket in candidates.values() for candidate_row in bucket
                                                     if candidate_row.get("id") == entity_id), None)
                entity_type = ((resolved_row or {}).get("type") or (resolved_row or {}).get("entity_type")
                               or entity.get("entity_type") or _semantic_helpers.UNRESOLVED_ENTITY_TYPE)
                mention_id = "mention:hf-space-entity:" + sha(
                    passage.get("id", "") + str(index) + str(entity_id) + str(surface))[:24]
                entity_rows[mention_id] = {
                    "id": mention_id, "resolved_entity_id": entity_id,
                    "canonical_name": surface, "label": surface, "aliases": [surface] if surface else [],
                    "type": entity_type, "entity_type": entity_type,
                    "candidate_state": "known_entity_mention", "verification_status": "evidence_validated_pending_review",
                    "discovery_methods": ["hf_space_llama_cpp_v1"],
                    "identity_resolution_candidates": resolution.get("candidate_ids", []),
                    "ambiguity_status": "resolved_existing_identity",
                    "supporting_source_mentions": [{**evidence, "surface": surface, "role": "entity", "entity_index": index}],
                    "standalone_entity_mention": True, "promotion_authorized": False,
                }
        for index, relation in enumerate(result.get("relationships", []) if isinstance(result, dict) else []):
            if not isinstance(relation, dict):
                continue
            normalized_relation, predicate, subject_surface, object_surface, direction_rule = \
                _semantic_helpers._normalise_relation_fields(relation)
            relation = normalized_relation
            if not predicate:
                continue
            subject_id, subject_resolution = _resolve_surface(
                subject_surface, passage, "subject", accepted, candidates, entity_rows,
                relation.get("subject_entity_type")
            )
            object_id, object_resolution = _resolve_surface(
                object_surface, passage, "object", accepted, candidates, entity_rows,
                relation.get("object_entity_type")
            )
            evidence, evidence_valid = _semantic_helpers._evidence_for_relation(relation, passage)
            relationship_rows.append({
                "id": "candidate:hf-space-relationship:" + sha(passage.get("id", "") + str(index) + json.dumps(relation, ensure_ascii=False, sort_keys=True))[:24],
                "subject": subject_id, "predicate": predicate, "object": object_id,
                "source_passage_id": passage.get("id"), "review_status": "pending_review",
                "promotion_authorized": False,
                "verification_status": "model_evidence_validated_pending_review" if evidence_valid else "model_evidence_invalid_pending_review",
                "extraction_method": "hf_space_model_v1", "evidence_class": "model_extracted_candidate",
                "evidence": evidence,
                "qualifiers": _semantic_helpers._model_qualifiers(
                    relation, passage, predicate, subject_surface, object_surface,
                    subject_resolution, object_resolution, direction_rule,
                    bool(relation.get("negated")), str(relation.get("modality") or "asserted")),
                "candidate_reason": "model_output_requires_independent_review" if evidence_valid else "model_evidence_span_not_validated",
            })
        for index, event in enumerate(result.get("events", []) if isinstance(result, dict) else []):
            if isinstance(event, dict):
                event_rows.append({
                    "id": "event:candidate:hf-space:" + sha(passage.get("id", "") + str(index) + json.dumps(event, ensure_ascii=False, sort_keys=True))[:24],
                    "event_type": event.get("event_type") or event.get("type"),
                    "source_passage_id": passage.get("id"),
                    "content": event.get("description") or event.get("evidence_quote"),
                    "review_status": "pending_review", "promotion_authorized": False,
                    "extraction_method": "hf_space_model_v1",
                    "evidence": _semantic_helpers._evidence_for_relation(event, passage)[0],
                })
    entity_values = list(entity_rows.values())
    entity_types: dict[str, str] = {}
    for bucket in list(accepted.values()) + list(candidates.values()):
        for registry_row in bucket:
            if registry_row.get("id"):
                entity_types.setdefault(registry_row["id"], registry_row.get("type") or registry_row.get("entity_type"))
    entity_types.update({passage_id: "TextSection" for passage_id in passages if passage_id})
    entity_types.update({row.get("id"): row.get("type") or row.get("entity_type")
                         for row in entity_values if row.get("id")})
    valid_rows, invalid_rows = validate_candidate_rows(relationship_rows, entity_types, passages.get)
    invalid_ids = {row.get("id") for row in invalid_rows}
    for row in relationship_rows:
        row["semantic_review"] = {"required": True, "status": "pending_review", "entailment_verified": False,
                                   "promotion_authorized": False}
        if row.get("id") in invalid_ids:
            row["assertion_eligible"] = False
            row["review_status"] = "audit_only"
            row["verification_status"] = "candidate_requires_structural_review"
            row["candidate_reason"] = "ontology_validation_failed"
        else:
            row["assertion_eligible"] = True
            row["verification_status"] = "candidate_structurally_valid_pending_semantic_review"
    return relationship_rows, entity_values, event_rows


def run_hf_space_batch(*, max_passages: int = 100, batch_size: int = 1,
                       max_tokens: int = 768, model: str | None = None,
                       reasoning_effort: str | None = None,
                       allow_remote_corpus: bool = False, zero_cost_confirmed: bool | None = None,
                       force: bool = False, timeout: float = 600.0) -> dict[str, Any]:
    started = time.perf_counter()
    status = provider_status()
    zero_cost_gate = (
        status.get("zero_cost_confirmed", False)
        and status.get("max_authorized_inference_usd", 0.0) == 0.0
        and zero_cost_confirmed is not False
    )
    if zero_cost_confirmed is True and not status.get("zero_cost_confirmed", False):
        zero_cost_gate = False
    permission = (
        allow_remote_corpus
        and status.get("remote_processing_authorized", False)
        and zero_cost_gate
    )
    items = _semantic_helpers._priority_items(max_passages)
    provider = HFSpaceProvider(batch_size=batch_size, timeout=timeout, model=model,
                               max_tokens=max_tokens, reasoning_effort=reasoning_effort)
    rows = provider.extract_batch(items, force=force, remote_authorized=permission)
    passages = {item["passage"]["id"]: item["passage"] for item in items}
    relations, entities, events = materialize_model_candidates(rows, passages)
    if permission and provider.available:
        write_jsonl(OUTPUT_PATH, rows)
        write_jsonl(RELATIONSHIP_PATH, relations)
        write_jsonl(ENTITY_PATH, entities)
        write_jsonl(EVENT_PATH, events)
    checkpoint = _load_checkpoint()
    report = {
        "version": "hf-space-semantic-batch-v1",
        "status": "complete" if permission and provider.available else (
            "blocked_remote_processing_not_authorized" if not permission else "blocked_provider_unavailable"
        ),
        "provider_id": provider.provider_id, "model": provider.model,
        "reasoning_effort": provider.reasoning_effort, "max_tokens": provider.max_tokens,
        "prompt_version": PROMPT_VERSION, "requested_passages": max_passages,
        "selected_passages": len(items), "batch_size": batch_size, "rows": len(rows),
        "structured_rows": sum(row.get("parse_status") == "structured_json" for row in rows),
        "relationship_candidates": len(relations), "entity_candidates": len(entities), "event_candidates": len(events),
        "accepted_relationships": 0, "promotion_authorized": False,
        "permission_gate_requested": allow_remote_corpus, "permission_gate_satisfied": permission,
        "zero_cost_gate_satisfied": zero_cost_gate,
        "zero_cost_confirmation_argument": zero_cost_confirmed,
        "external_transmission": any(row.get("external_transmission") for row in rows),
        "cache_hits": sum(bool(row.get("cache_hit")) for row in rows),
        "request_count": checkpoint.get("request_count", 0), "total_tokens": checkpoint.get("total_tokens", 0),
        "estimated_cost_usd": checkpoint.get("estimated_cost_usd", 0.0),
        "quota_exhausted": checkpoint.get("quota_exhausted", False),
        "outputs": {"extractions": str(OUTPUT_PATH.relative_to(ROOT)), "relationships": str(RELATIONSHIP_PATH.relative_to(ROOT)),
                    "entities": str(ENTITY_PATH.relative_to(ROOT)), "events": str(EVENT_PATH.relative_to(ROOT))},
        "review_status": "pending_review_all_model_candidates", "runtime_seconds": round(time.perf_counter() - started, 3),
        "limitations": [
            "The Space is an inference engine only; model output is candidate-only.",
            "Canonical text transmission requires explicit rights and remote-processing authorization.",
            "The deployment is currently blocked because the authenticated account is not eligible for a new Docker CPU Space at zero cost.",
        ],
    }
    write_json(REPORT_PATH, report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["status", "semantic"])
    parser.add_argument("--allow-remote-corpus", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--max-passages", type=int, default=100)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=600.0)
    args = parser.parse_args()
    result = provider_status() if args.command == "status" else run_hf_space_batch(
        max_passages=args.max_passages, batch_size=args.batch_size,
        allow_remote_corpus=args.allow_remote_corpus, force=args.force, timeout=args.timeout,
    )
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
