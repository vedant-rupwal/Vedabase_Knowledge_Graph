"""Quota-aware Groq semantic extraction for the existing graph pipeline.

The provider uses the OpenAI-compatible SDK only when explicitly invoked.  It
does not transmit canonical source text unless the caller supplies the
permission gate, and it never promotes model output into accepted assertions.
All requests, responses, usage and cache keys are local, resumable artifacts;
credentials are never written to logs or reports.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
import time
from collections import Counter
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

from pipeline import read_jsonl, sha, write_json, write_jsonl
from registry_expansion import REGISTRY_FILES, _iter_jsonl, normalize_surface
from ontology_engine import validate_candidate_rows


ROOT = Path(__file__).resolve().parent
GROQ_CACHE_ROOT = ROOT / "cache" / "groq"
GROQ_RESPONSE_ROOT = GROQ_CACHE_ROOT / "responses"
GROQ_LEDGER_PATH = GROQ_CACHE_ROOT / "request_ledger.jsonl"
GROQ_CHECKPOINT_PATH = GROQ_CACHE_ROOT / "checkpoint.json"
GROQ_STATUS_PATH = ROOT / "reports" / "groq_provider_status.json"
GROQ_REPORT_PATH = ROOT / "reports" / "groq_semantic_batch.json"
GROQ_OUTPUT_PATH = ROOT / "graph" / "candidates" / "groq_semantic_extractions.jsonl"
GROQ_RELATIONSHIP_PATH = ROOT / "graph" / "candidates" / "groq_semantic_relationships.jsonl"
GROQ_ENTITY_PATH = ROOT / "graph" / "candidates" / "groq_semantic_entities.jsonl"
GROQ_EVENT_PATH = ROOT / "graph" / "candidates" / "groq_semantic_events.jsonl"
GROQ_BENCHMARK_PATH = ROOT / "reports" / "groq_benchmark.json"
GROQ_TASK_LEDGER_PATH = GROQ_CACHE_ROOT / "task_ledger.jsonl"
GROQ_REPLAY_REPORT_PATH = ROOT / "reports" / "groq_historical_replay.json"
GROQ_REPLAY_OUTPUT_PATH = ROOT / "graph" / "candidates" / "groq_semantic_replay.jsonl"
GROQ_RECONCILIATION_REPORT_PATH = ROOT / "reports" / "groq_live_pilot_reconciliation.json"
PROMPT_VERSION = "groq-oss-semantic-v2"
SCHEMA_VERSION = "groq-oss-json-schema-v2"
DEFAULT_BASE_URL = "https://api.groq.com/openai/v1"
DEFAULT_MODEL = "openai/gpt-oss-120b"
DEFAULT_REASONING_EFFORT = "low"
UNRESOLVED_ENTITY_TYPE = "Unresolved"
TASK_STATUSES = {
    "pending", "in_progress", "completed_nonempty", "completed_empty",
    "missing_result", "invalid_result", "retry_required", "blocked_quota", "failed",
}
# Structural graph edges are compiled deterministically from the corpus
# hierarchy.  Model extraction is restricted to the remaining ontology
# predicates so that the schema and the materializer cannot silently invent a
# second vocabulary.
STRUCTURAL_PREDICATES = {"PART_OF", "BELONGS_TO_WORK"}

# Runtime counters are deliberately diagnostic only.  They let bounded task
# imports prove whether ontology/registry setup is being repeated without
# changing any extraction or promotion behavior.
_ONTOLOGY_DEFINITION_LOADS = 0
_ONTOLOGY_FINGERPRINT_CALCULATIONS = 0


@lru_cache(maxsize=1)
def _ontology_definition() -> dict:
    """Load the project ontology without maintaining a second predicate list."""
    global _ONTOLOGY_DEFINITION_LOADS
    _ONTOLOGY_DEFINITION_LOADS += 1
    path = ROOT / "ontology.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"node_types": {}, "predicates": {}, "predicate_aliases": {}}


def _ontology_node_types() -> set[str]:
    definition = _ontology_definition()
    return set(definition.get("node_types", {}))


def _ontology_predicates() -> set[str]:
    definition = _ontology_definition()
    predicates = set(definition.get("predicates", {}))
    # Include declared alias spellings for backwards-compatible parsing, while
    # keeping the canonical extraction schema sourced from ontology.json.
    predicates.update(definition.get("predicate_aliases", {}))
    return predicates


def _semantic_predicates() -> set[str]:
    """Return ontology predicates suitable for contextual extraction."""
    return _ontology_predicates() - STRUCTURAL_PREDICATES


@lru_cache(maxsize=1)
def _ontology_fingerprint() -> str | None:
    global _ONTOLOGY_FINGERPRINT_CALCULATIONS
    _ONTOLOGY_FINGERPRINT_CALCULATIONS += 1
    return _file_sha(ROOT / "ontology.json")


def ontology_runtime_metrics() -> dict[str, int]:
    """Return cache-backed ontology initialization counts for import reports."""

    return {
        "ontology_definition_loads": _ONTOLOGY_DEFINITION_LOADS,
        "ontology_fingerprint_calculations": _ONTOLOGY_FINGERPRINT_CALCULATIONS,
    }


def _schema_type(*types: str) -> dict:
    return {"type": types[0]} if len(types) == 1 else {"type": list(types)}


def _nullable_string() -> dict:
    return {"type": ["string", "null"]}


def _span_schema() -> dict:
    return {
        "type": ["array", "null"],
        "items": {"type": "integer", "minimum": 0},
        "minItems": 2,
        "maxItems": 2,
    }


def _structured_response_schema() -> dict:
    """Return the strict response schema sent to GPT-OSS.

    All fields are required so an empty extraction is represented explicitly by
    empty arrays, never by an omitted or malformed passage result.  The
    ontology remains the source of predicate and entity-type vocabulary.
    """
    entity_types = sorted(_ontology_node_types() | {UNRESOLVED_ENTITY_TYPE})
    predicates = sorted(_semantic_predicates())
    entity = {
        "type": "object", "additionalProperties": False,
        "properties": {
            "surface": {"type": "string"},
            "entity_type": {"type": "string", "enum": entity_types},
            "proposed_identity": _nullable_string(),
            "identity_candidates": {"type": "array", "items": {"type": "string"}},
            "evidence_quote": {"type": "string"},
            "evidence_span": _span_schema(),
            "ambiguity": {"type": "string"},
            "aliases": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["surface", "entity_type", "proposed_identity", "identity_candidates",
                     "evidence_quote", "evidence_span", "ambiguity", "aliases"],
    }
    relationship = {
        "type": "object", "additionalProperties": False,
        "properties": {
            "predicate": {"type": "string", "enum": predicates},
            "subject_surface": {"type": "string"},
            "object_surface": {"type": "string"},
            "subject_proposed_identity": _nullable_string(),
            "object_proposed_identity": _nullable_string(),
            "subject_entity_type": {"type": "string", "enum": entity_types},
            "object_entity_type": {"type": "string", "enum": entity_types},
            "subject_identity_candidates": {"type": "array", "items": {"type": "string"}},
            "object_identity_candidates": {"type": "array", "items": {"type": "string"}},
            "evidence_quote": {"type": "string"},
            "evidence_span": _span_schema(),
            "negated": {"type": "boolean"},
            "modality": {"type": "string"},
            "reported_speech": {"type": "boolean"},
            "attribution": _nullable_string(),
            "direction": {"type": "string"},
            "alternative_interpretations": {"type": "array", "items": {"type": "string"}},
            "unknown_entity_candidates": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["predicate", "subject_surface", "object_surface",
                     "subject_proposed_identity", "object_proposed_identity",
                     "subject_entity_type", "object_entity_type",
                     "subject_identity_candidates", "object_identity_candidates",
                     "evidence_quote", "evidence_span", "negated", "modality",
                     "reported_speech", "attribution", "direction",
                     "alternative_interpretations", "unknown_entity_candidates"],
    }
    event = {
        "type": "object", "additionalProperties": False,
        "properties": {
            "event_type": {"type": "string"},
            "description": {"type": "string"},
            "participants": {"type": "array", "items": {"type": "string"}},
            "evidence_quote": {"type": "string"},
            "evidence_span": _span_schema(),
            "negated": {"type": "boolean"},
            "modality": {"type": "string"},
            "reported_speech": {"type": "boolean"},
        },
        "required": ["event_type", "description", "participants", "evidence_quote",
                     "evidence_span", "negated", "modality", "reported_speech"],
    }
    result = {
        "type": "object", "additionalProperties": False,
        "properties": {
            "passage_id": {"type": "string"},
            "entities": {"type": "array", "items": entity},
            "relationships": {"type": "array", "items": relationship},
            "events": {"type": "array", "items": event},
        },
        "required": ["passage_id", "entities", "relationships", "events"],
    }
    return {
        "type": "object", "additionalProperties": False,
        "properties": {"results": {"type": "array", "items": result}},
        "required": ["results"],
    }


@lru_cache(maxsize=1)
def _schema_fingerprint() -> str:
    return sha(json.dumps(_structured_response_schema(), ensure_ascii=False, sort_keys=True))


def _nonempty_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _valid_flat_relationship(value: Any) -> bool:
    """Recognize historical flat rows only when all required fields are valid."""
    if not isinstance(value, dict):
        return False
    required = ("passage_id", "subject_surface", "predicate", "object_surface", "evidence_quote")
    return all(_nonempty_string(value.get(key)) for key in required)


def _canonical_result(value: Any) -> tuple[dict | None, str | None]:
    if not isinstance(value, dict) or not _nonempty_string(value.get("passage_id")):
        return None, "result_missing_passage_id"
    arrays = ("entities", "relationships", "events")
    if any(not isinstance(value.get(key), list) for key in arrays):
        return None, "result_arrays_missing_or_malformed"
    for relation in value["relationships"]:
        if not isinstance(relation, dict):
            return None, "relationship_not_object"
        if not _valid_flat_relationship({**relation, "passage_id": value["passage_id"]}):
            return None, "relationship_required_field_missing"
    for entity in value["entities"]:
        if not isinstance(entity, dict) or not _nonempty_string(entity.get("surface")):
            return None, "entity_required_field_missing"
    for event in value["events"]:
        if not isinstance(event, dict) or not _nonempty_string(event.get("event_type")):
            return None, "event_required_field_missing"
    return {"passage_id": value["passage_id"], "entities": value["entities"],
            "relationships": value["relationships"], "events": value["events"]}, None


def normalize_extraction_response(value: Any, submitted_passage_ids: Iterable[str]) -> dict:
    """Normalize canonical and historical Groq responses into one representation.

    The original parsed object is returned untouched under ``original``.  A
    response with missing or malformed results is never converted into a valid
    empty extraction.  ``status`` is ``valid`` only when every submitted ID is
    represented exactly once and all rows validate.
    """
    submitted = [str(value) for value in submitted_passage_ids if value is not None]
    submitted_set = set(submitted)
    original = value
    errors: list[str] = []
    rows: list[dict] = []
    raw_rows: list[Any]
    if isinstance(value, dict) and isinstance(value.get("results"), list):
        raw_rows = value["results"]
    elif _valid_flat_relationship(value):
        raw_rows = [value]
    elif isinstance(value, list):
        raw_rows = value
    else:
        raw_rows = []
        errors.append("missing_results_array")

    # A top-level empty results array is not a valid empty extraction for a
    # nonempty submission; each passage must have its own explicit row.
    if not raw_rows and submitted_set:
        errors.append("no_passage_results")

    grouped: dict[str, dict] = {}
    duplicate_ids: list[str] = []
    unexpected_ids: list[str] = []
    for raw in raw_rows:
        canonical, error = _canonical_result(raw)
        if canonical is None:
            if _valid_flat_relationship(raw):
                passage_id = str(raw["passage_id"])
                canonical = {"passage_id": passage_id, "entities": [],
                             "relationships": [dict(raw)], "events": []}
            else:
                errors.append(error or "malformed_result")
                continue
        passage_id = str(canonical["passage_id"])
        if passage_id not in submitted_set:
            unexpected_ids.append(passage_id)
            continue
        if passage_id in grouped:
            duplicate_ids.append(passage_id)
            continue
        grouped[passage_id] = canonical

    missing_ids = sorted(submitted_set - set(grouped))
    if duplicate_ids:
        errors.append("duplicate_passage_ids")
    if unexpected_ids:
        errors.append("unexpected_passage_ids")
    if missing_ids:
        errors.append("missing_passage_ids")
    if not submitted_set and not errors and not grouped:
        # No submitted passages is a valid empty request, but still requires
        # the explicit schema shape rather than an arbitrary object.
        errors.append("no_submitted_passage_ids")
    status = "valid" if not errors and len(grouped) == len(submitted_set) else (
        "partial" if grouped and not any(error in {"malformed_result", "result_missing_passage_id",
                                                   "result_arrays_missing_or_malformed", "duplicate_passage_ids",
                                                   "unexpected_passage_ids"} for error in errors)
        else "invalid")
    canonical_shape = isinstance(value, dict) and isinstance(value.get("results"), list)
    return {
        "status": status,
        "parse_status": "structured_json" if status == "valid" and canonical_shape and any(
            row["entities"] or row["relationships"] or row["events"] for row in grouped.values()
        ) else "valid_empty" if status == "valid" and all(
            not row["entities"] and not row["relationships"] and not row["events"] for row in grouped.values()
        ) else "structured_json" if status == "valid" else "partial_result" if status == "partial" else "invalid_result",
        "results": [grouped[key] for key in sorted(grouped)],
        "missing_passage_ids": missing_ids,
        "duplicate_passage_ids": sorted(set(duplicate_ids)),
        "unexpected_passage_ids": sorted(set(unexpected_ids)),
        "errors": sorted(set(errors)),
        "original": original,
    }


# American spelling is the public name used by the provider and tests; retain
# the British alias for older local callers.
normalise_extraction_response = normalize_extraction_response
_normalize_extraction_response = normalize_extraction_response
_normalise_response = normalize_extraction_response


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


def _file_sha(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def _env_status() -> dict:
    key = os.environ.get("GROQ_API_KEY")
    base_url = os.environ.get("GROQ_BASE_URL", DEFAULT_BASE_URL)
    model = os.environ.get("GROQ_MODEL", DEFAULT_MODEL)
    effort = os.environ.get("GROQ_REASONING_EFFORT", DEFAULT_REASONING_EFFORT)
    permission = os.environ.get("GROQ_REMOTE_PROCESSING_AUTHORIZED", "")
    zero_cost = os.environ.get("GROQ_ZERO_COST_CONFIRMED", "")
    max_authorized_usd = _safe_float(os.environ.get("GROQ_MAX_AUTHORIZED_USD"), 0.0)
    return {
        "provider": "groq",
        "api_key_present": bool(key),
        "api_key_length": len(key) if key else 0,
        "base_url": base_url,
        "model": model,
        "reasoning_effort": effort,
        "remote_processing_authorized": permission.casefold() in {"1", "true", "yes"},
        "remote_permission_env_present": bool(permission),
        "zero_cost_confirmed": zero_cost.casefold() in {"1", "true", "yes"},
        "zero_cost_confirmation_env_present": bool(zero_cost),
        "max_authorized_inference_usd": max_authorized_usd,
        "max_requests_per_run": _safe_int(os.environ.get("GROQ_MAX_REQUESTS_PER_RUN"), 0),
        "max_tokens_per_run": _safe_int(os.environ.get("GROQ_MAX_TOKENS_PER_RUN"), 0),
        "sdk_available": False,
        "sdk_version": None,
        "credentials_exposed": False,
    }


def _load_checkpoint() -> dict:
    defaults = {
        "version": "groq-quota-checkpoint-v2",
        "created_at": _now(),
        "updated_at": _now(),
        # Backward-compatible lifetime counters.
        "request_count": 0,
        "cache_hit_count": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "estimated_cost_usd": 0.0,
        "cost_status": "unverified_zero_authorized_budget",
        "last_status": "not_started",
        "last_error": None,
        "rate_limit_headers": {},
        "quota_windows": {"requests": {}, "tokens": {}},
        "rate_limited_until": None,
        "quota_exhausted": False,
        "quota_reset_at": None,
        "current_run": {"run_id": None, "request_attempts": 0, "successful_requests": 0,
                        "cache_hits": 0, "input_tokens": 0, "output_tokens": 0,
                        "reasoning_tokens": 0, "total_tokens": 0,
                        "reserved_input_tokens": 0, "reserved_output_tokens": 0},
        "daily": {"window_start": None, "reset_at": None, "request_attempts": 0,
                  "successful_requests": 0, "input_tokens": 0, "output_tokens": 0,
                  "reasoning_tokens": 0, "total_tokens": 0},
    }
    if GROQ_CHECKPOINT_PATH.exists():
        try:
            loaded = json.loads(GROQ_CHECKPOINT_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                loaded["version"] = "groq-quota-checkpoint-v2"
                for key, default in defaults.items():
                    if key not in loaded:
                        loaded[key] = default
                if not isinstance(loaded.get("current_run"), dict):
                    loaded["current_run"] = defaults["current_run"]
                else:
                    for key, default in defaults["current_run"].items():
                        loaded["current_run"].setdefault(key, default)
                # A process cannot resume an in-flight SDK call after a
                # restart.  Reservations left by an older failed process are
                # therefore released during checkpoint migration; lifetime
                # request/token counters remain untouched.
                if loaded.get("last_status") in {"request_failed", "rate_limited",
                                                  "quota_exhausted_checkpoint_preserved"}:
                    loaded["current_run"]["reserved_input_tokens"] = 0
                    loaded["current_run"]["reserved_output_tokens"] = 0
                if not isinstance(loaded.get("daily"), dict):
                    loaded["daily"] = defaults["daily"]
                else:
                    for key, default in defaults["daily"].items():
                        loaded["daily"].setdefault(key, default)
                return loaded
        except (OSError, json.JSONDecodeError):
            pass
    return defaults


def _save_checkpoint(state: dict) -> None:
    state["updated_at"] = _now()
    GROQ_CHECKPOINT_PATH.parent.mkdir(parents=True, exist_ok=True)
    write_json(GROQ_CHECKPOINT_PATH, state)


def provider_status() -> dict:
    status = _env_status()
    try:
        import openai
        status["sdk_available"] = True
        status["sdk_version"] = getattr(openai, "__version__", None)
    except Exception as exc:  # pragma: no cover - environment-dependent
        status["sdk_error"] = type(exc).__name__
    checkpoint = _load_checkpoint()
    status.update({
        "status": (
            "ready_for_remote_zero_cost_gated"
            if status["api_key_present"] and status["zero_cost_confirmed"]
            and status["remote_processing_authorized"]
            and status["max_authorized_inference_usd"] == 0
            else "ready_for_synthetic_only"
            if status["api_key_present"] and status["zero_cost_confirmed"] and status["max_authorized_inference_usd"] == 0
            else "blocked_credentials_not_inherited" if not status["api_key_present"]
            else "blocked_zero_cost_confirmation_missing"
        ),
        "checkpoint": checkpoint,
        "checkpoint_path": str(GROQ_CHECKPOINT_PATH.relative_to(ROOT)),
        "request_ledger_path": str(GROQ_LEDGER_PATH.relative_to(ROOT)),
        "task_ledger_path": str(GROQ_TASK_LEDGER_PATH.relative_to(ROOT)),
        "prompt_version": PROMPT_VERSION,
        "schema_version": SCHEMA_VERSION,
        "schema_sha256": _schema_fingerprint(),
        "remote_canonical_text_gate": (
            "requires --allow-remote-corpus, GROQ_REMOTE_PROCESSING_AUTHORIZED=true, "
            "GROQ_ZERO_COST_CONFIRMED=true and GROQ_MAX_AUTHORIZED_USD=0"
        ),
        "external_transmission": False,
    })
    write_json(GROQ_STATUS_PATH, status)
    return status


def _response_content(response: Any) -> str:
    choices = getattr(response, "choices", None) or []
    if not choices:
        return ""
    message = getattr(choices[0], "message", None)
    content = getattr(message, "content", "") if message is not None else ""
    if isinstance(content, list):
        return "".join(str(part.get("text", "")) if isinstance(part, dict) else str(part) for part in content)
    return str(content or "")


def _usage(response: Any) -> dict:
    usage = getattr(response, "usage", None)
    if usage is None:
        return {"prompt_tokens": 0, "completion_tokens": 0, "reasoning_tokens": 0, "total_tokens": 0}
    def value(name: str) -> int:
        raw = getattr(usage, name, 0)
        try:
            return int(raw or 0)
        except (TypeError, ValueError):
            return 0
    prompt = value("prompt_tokens")
    completion = value("completion_tokens") or value("output_tokens")
    details = getattr(usage, "completion_tokens_details", None) or getattr(usage, "output_tokens_details", None)
    reasoning = value("reasoning_tokens")
    if not reasoning and details is not None:
        reasoning = int(getattr(details, "reasoning_tokens", 0) or 0)
    total = value("total_tokens") or prompt + completion
    return {"prompt_tokens": prompt, "completion_tokens": completion,
            "reasoning_tokens": reasoning, "total_tokens": total}


def _headers(response: Any) -> dict:
    """Extract provider headers from SDK responses and raw HTTP wrappers."""
    selected = {}
    sources = [response]
    for attribute in ("response", "_response", "http_response", "raw_response"):
        value = getattr(response, attribute, None) if response is not None else None
        if value is not None:
            sources.append(value)
    for source in sources:
        headers = getattr(source, "headers", source if hasattr(source, "items") else {}) or {}
        for key, value in (headers.items() if hasattr(headers, "items") else []):
            lower = str(key).casefold()
            if lower.startswith("x-ratelimit") or lower in {
                    "retry-after", "request-id", "x-request-id"}:
                selected[str(key)] = str(value)
        request_id = getattr(source, "request_id", None) or getattr(source, "_request_id", None)
        if request_id and not any(str(key).casefold() in {"request-id", "x-request-id"}
                                  for key in selected):
            selected["request-id"] = str(request_id)
    return selected


_DURATION_COMPONENT = re.compile(r"(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>ms|s|m|h|d)?", re.I)


def _parse_duration_seconds(value: Any) -> float | None:
    """Parse provider duration headers without truncating compound values.

    Groq emits values such as ``1h12m0s`` and ``31.529s``.  A bare number is
    interpreted as seconds, matching ``Retry-After`` semantics; milliseconds,
    fractional values and day/hour/minute compounds are all supported.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if float(value) >= 0 else None
    text = str(value).strip()
    if not text:
        return None
    position = 0
    total = 0.0
    matched = False
    for match in _DURATION_COMPONENT.finditer(text):
        if text[position:match.start()].strip():
            return None
        matched = True
        amount = float(match.group("value"))
        unit = (match.group("unit") or "s").casefold()
        multiplier = {"ms": 0.001, "s": 1.0, "m": 60.0,
                      "h": 3600.0, "d": 86400.0}[unit]
        total += amount * multiplier
        position = match.end()
    if not matched or text[position:].strip():
        return None
    return total


def _header_value(headers: dict[str, Any], name: str) -> str | None:
    target = name.casefold()
    for key, value in (headers or {}).items():
        if str(key).casefold() == target:
            return str(value)
    return None


def _reset_epoch(value: Any, now: float | None = None) -> tuple[float | None, float | None]:
    """Return (epoch, parsed_duration_seconds) for a reset header."""
    now = time.time() if now is None else now
    parsed = _parse_duration_seconds(value)
    if parsed is None:
        return None, None
    raw_text = str(value).strip()
    # A numeric epoch is occasionally returned by OpenAI-compatible gateways.
    if re.fullmatch(r"\d+(?:\.\d+)?", raw_text) and parsed > 10_000_000:
        return parsed, None
    return now + parsed, parsed


def _sanitize_error_text(value: Any) -> str:
    text = str(value or "").strip()
    secret = os.environ.get("GROQ_API_KEY")
    if secret:
        text = text.replace(secret, "[REDACTED]")
    text = re.sub(r"(?i)(bearer\s+)[^\s,;]+", r"\1[REDACTED]", text)
    text = re.sub(r"(?i)(api[_-]?key\s*[:=]\s*)[^\s,;]+", r"\1[REDACTED]", text)
    return text[:1200]


def _provider_error(exc: Exception, *, model: str, reasoning_effort: str,
                    max_tokens: int) -> dict:
    response = getattr(exc, "response", None)
    status_code = getattr(exc, "status_code", None) or getattr(response, "status_code", None)
    headers = _headers(response)
    body = getattr(exc, "body", None)
    message = getattr(exc, "message", None) or body or str(exc)
    if isinstance(message, dict):
        message = message.get("message") or message.get("error") or json.dumps(message, ensure_ascii=False)
    status = int(status_code) if str(status_code).isdigit() else None
    name = type(exc).__name__
    lower = _sanitize_error_text(message).casefold()
    if status == 429 or name == "RateLimitError":
        category = "rate_limit"
    elif status in {401, 403}:
        category = "authentication_failure"
    elif status == 400 or name in {"BadRequestError", "InvalidRequestError"}:
        category = "schema_failure" if "schema" in lower or "json" in lower else "malformed_request"
    elif status == 422:
        category = "schema_failure"
    elif name in {"APITimeoutError", "TimeoutError"} or "timeout" in lower:
        category = "timeout"
    elif status is not None and status >= 500:
        category = "transient_server_failure"
    else:
        category = "provider_error"
    retry_after = _header_value(headers, "retry-after")
    request_id = (_header_value(headers, "request-id") or
                  _header_value(headers, "x-request-id"))
    return {
        "category": category, "exception_type": name, "http_status": status,
        "message": _sanitize_error_text(message), "headers": headers,
        "retry_after": retry_after,
        "retry_after_seconds": _parse_duration_seconds(retry_after),
        "request_id": request_id, "model": model,
        "reasoning_effort": reasoning_effort, "max_tokens": max_tokens,
        "prompt_version": PROMPT_VERSION, "schema_version": SCHEMA_VERSION,
    }


def _parse_json(raw: str) -> Any:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I | re.S).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char not in "[{":
            continue
        try:
            value, _ = decoder.raw_decode(text[index:])
            return value
        except json.JSONDecodeError:
            continue
    return None


def _results_from_json(value: Any) -> list[dict]:
    if isinstance(value, list):
        return [row for row in value if isinstance(row, dict)]
    if isinstance(value, dict):
        for key in ("results", "items", "extractions", "passages"):
            rows = value.get(key)
            if isinstance(rows, list):
                return [row for row in rows if isinstance(row, dict)]
        if value.get("passage_id"):
            return [value]
    return []


class _LegacyGroqProvider:
    """OpenAI-compatible Groq provider with local cache and quota ledger."""

    provider_id = "groq_openai_compatible_oss120b_v1"

    def __init__(self, *, model: str | None = None, reasoning_effort: str | None = None,
                 batch_size: int = 4, max_tokens: int = 1600, max_retries: int = 2,
                 client: Any = None):
        self.base_url = os.environ.get("GROQ_BASE_URL", DEFAULT_BASE_URL)
        self.api_key = os.environ.get("GROQ_API_KEY")
        self.model = model or os.environ.get("GROQ_MODEL", DEFAULT_MODEL)
        self.reasoning_effort = reasoning_effort or os.environ.get("GROQ_REASONING_EFFORT", DEFAULT_REASONING_EFFORT)
        self.batch_size = max(1, batch_size)
        self.max_tokens = max(64, max_tokens)
        self.max_retries = max(0, max_retries)
        self.client = client
        self.available = bool(client is not None)
        self.load_error = None
        if client is None:
            if not self.api_key:
                self.load_error = "GROQ_API_KEY is not inherited by the coding process"
            else:
                try:
                    from openai import OpenAI
                    self.client = OpenAI(api_key=self.api_key, base_url=self.base_url,
                                         max_retries=0, timeout=60.0)
                    self.available = True
                except Exception as exc:  # pragma: no cover - environment-dependent
                    self.load_error = f"{type(exc).__name__}: {exc}"
        self.checkpoint = _load_checkpoint()

    def _cache_key(self, items: list[dict]) -> str:
        payload = {
            "provider": self.provider_id,
            "model": self.model,
            "reasoning_effort": self.reasoning_effort,
            "prompt_version": PROMPT_VERSION,
            "items": [{"passage_id": item.get("passage", {}).get("id"),
                        "source_text_sha256": item.get("passage", {}).get("text_sha256"),
                        "candidate_id": (item.get("candidate") or {}).get("id")}
                       for item in items],
        }
        return sha(json.dumps(payload, ensure_ascii=False, sort_keys=True))

    def _prompt(self, items: list[dict]) -> list[dict]:
        payload = []
        for item in items:
            passage = item.get("passage") or {}
            candidate = item.get("candidate") or {}
            payload.append({
                "passage_id": passage.get("id"),
                "source_text_sha256": passage.get("text_sha256"),
                "section_type": passage.get("section_type"),
                "candidate": {
                    "id": candidate.get("id"),
                    "predicate": candidate.get("predicate"),
                    "subject": candidate.get("subject"),
                    "object": candidate.get("object"),
                    "subject_surface": (candidate.get("qualifiers") or {}).get("subject_surface"),
                    "object_surface": (candidate.get("qualifiers") or {}).get("object_surface"),
                    "evidence_quote": (candidate.get("evidence") or {}).get("quote"),
                },
                "content": passage.get("content", ""),
            })
        return payload

    def _system_prompt(self) -> str:
        return (
            "You extract evidence-backed Vaiṣṇava knowledge from supplied passages. "
            "Return a JSON object with a results array and no prose. Preserve each "
            "passage_id exactly. Extract only explicit relationships, including "
            "appositive phrases, subordinate clauses, parenthetical and nested "
            "genealogical descriptions. Distinguish an explicit instruction from "
            "an enduring teacher-disciple relationship. Do not infer from proximity, "
            "negated, hypothetical or merely reported claims. Preserve unknown "
            "entities as unknown_entity_candidates rather than substituting a nearby "
            "seed. For every relationship include predicate, subject_surface, "
            "object_surface, proposed identities (or null), evidence_quote, an exact "
            "evidence_span when possible, negated, modality, reported_speech, "
            "attribution, direction and alternative_interpretations. Include entities "
            "and events separately."
        )

    def _request(self, items: list[dict], cache_key: str, *, force: bool = False) -> dict:
        GROQ_RESPONSE_ROOT.mkdir(parents=True, exist_ok=True)
        cache_path = GROQ_RESPONSE_ROOT / f"{cache_key}.json"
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
            return {"status": "blocked_provider_unavailable", "error": self.load_error,
                    "cache_key": cache_key, "results": [], "usage": {}, "cache_hit": False}
        max_requests = _safe_int(os.environ.get("GROQ_MAX_REQUESTS_PER_RUN"), 0)
        max_tokens = _safe_int(os.environ.get("GROQ_MAX_TOKENS_PER_RUN"), 0)
        used_requests = self.checkpoint.get("request_count", 0)
        used_tokens = self.checkpoint.get("total_tokens", 0)
        if self.checkpoint.get("quota_exhausted") or (max_requests and used_requests >= max_requests) or (max_tokens and used_tokens >= max_tokens):
            self.checkpoint["last_status"] = "quota_exhausted_checkpoint_preserved"
            self.checkpoint["quota_exhausted"] = True
            _save_checkpoint(self.checkpoint)
            return {"status": "quota_exhausted_checkpoint_preserved", "cache_key": cache_key,
                    "results": [], "usage": {}, "cache_hit": False}
        messages = [
            {"role": "system", "content": self._system_prompt()},
            {"role": "user", "content": json.dumps({"passages": self._prompt(items)}, ensure_ascii=False)},
        ]
        last_error = None
        for attempt in range(self.max_retries + 1):
            try:
                response = self.client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    temperature=0,
                    max_tokens=self.max_tokens,
                    reasoning_effort=self.reasoning_effort,
                    response_format={"type": "json_schema", "json_schema": {
                        "name": "vedabase_semantic_extraction", "strict": True,
                        "schema": _structured_response_schema(),
                    }},
                )
                raw = _response_content(response)
                usage = _usage(response)
                headers = _headers(response)
                value = _parse_json(raw)
                record = {"status": "request_complete", "cache_key": cache_key,
                          "raw_response": raw, "parsed": value,
                          "results": _results_from_json(value), "usage": usage,
                          "headers": headers, "cache_hit": False,
                          "response_id": getattr(response, "id", None),
                          "retrieved_at": _now()}
                cache_path.write_text(json.dumps(record, ensure_ascii=False, sort_keys=True), encoding="utf-8")
                self._record_request(items, record)
                return record
            except Exception as exc:  # pragma: no cover - provider/network dependent
                last_error = exc
                run = self.checkpoint.setdefault("current_run", {})
                run["reserved_output_tokens"] = max(0, int(run.get("reserved_output_tokens", 0)) - self.max_tokens)
                run["reserved_input_tokens"] = max(0, int(run.get("reserved_input_tokens", 0)) - estimated_input_tokens)
                status_code = getattr(exc, "status_code", None)
                retryable = status_code in {429, 500, 502, 503, 504} or type(exc).__name__ in {"RateLimitError", "APITimeoutError"}
                if status_code == 429:
                    self.checkpoint["quota_exhausted"] = True
                if not retryable or attempt >= self.max_retries:
                    break
                retry_after = 0.0
                try:
                    retry_after = float(getattr(exc, "response", None).headers.get("retry-after", 0))
                except Exception:
                    retry_after = 0.0
                time.sleep(min(30.0, max(retry_after, 2.0 ** attempt)))
        self.checkpoint["last_status"] = "request_failed"
        self.checkpoint["last_error"] = type(last_error).__name__ if last_error else "unknown_error"
        _save_checkpoint(self.checkpoint)
        return {"status": "request_failed", "cache_key": cache_key, "results": [], "usage": {},
                "cache_hit": False, "error_type": type(last_error).__name__ if last_error else "unknown_error"}

    def _record_request(self, items: list[dict], record: dict) -> None:
        usage = record.get("usage") or {}
        self.checkpoint["request_count"] = self.checkpoint.get("request_count", 0) + 1
        self.checkpoint["input_tokens"] = self.checkpoint.get("input_tokens", 0) + int(usage.get("prompt_tokens", 0) or 0)
        self.checkpoint["output_tokens"] = self.checkpoint.get("output_tokens", 0) + int(usage.get("completion_tokens", 0) or 0)
        self.checkpoint["total_tokens"] = self.checkpoint.get("total_tokens", 0) + int(usage.get("total_tokens", 0) or 0)
        self.checkpoint["estimated_cost_usd"] = 0.0
        self.checkpoint["last_status"] = record.get("status")
        self.checkpoint["last_error"] = None
        self.checkpoint["rate_limit_headers"] = record.get("headers") or {}
        _save_checkpoint(self.checkpoint)
        GROQ_LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
        with GROQ_LEDGER_PATH.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps({
                "timestamp": _now(),
                "status": record.get("status"),
                "cache_key": record.get("cache_key"),
                "response_id": record.get("response_id"),
                "passage_ids": [item.get("passage", {}).get("id") for item in items],
                "source_hashes": [item.get("passage", {}).get("text_sha256") for item in items],
                "model": self.model,
                "reasoning_effort": self.reasoning_effort,
                "usage": usage,
                "headers": record.get("headers") or {},
                "external_transmission": True,
            }, ensure_ascii=False, sort_keys=True) + "\n")

    def extract_batch(self, items: list[dict], *, force: bool = False,
                      remote_authorized: bool = False) -> list[dict]:
        if not remote_authorized:
            return [{"id": "groq-extraction:" + sha(str(item.get("passage", {}).get("id")) + self.model)[:24],
                     "provider_id": self.provider_id, "model": self.model,
                     "passage_id": item.get("passage", {}).get("id"),
                     "source_text_sha256": item.get("passage", {}).get("text_sha256"),
                     "status": "blocked_remote_processing_not_authorized",
                     "parse_status": "not_run", "relationships": [], "entities": [], "events": [],
                     "review_status": "pending_review", "promotion_authorized": False,
                     "external_transmission": False} for item in items]
        rows = []
        for offset in range(0, len(items), self.batch_size):
            batch = items[offset:offset + self.batch_size]
            cache_key = self._cache_key(batch)
            response = self._request(batch, cache_key, force=force)
            by_passage = {str(row.get("passage_id")): row for row in response.get("results", []) if isinstance(row, dict)}
            for item in batch:
                passage = item.get("passage") or {}
                passage_id = passage.get("id")
                model_row = by_passage.get(str(passage_id))
                rows.append({
                    "id": "groq-extraction:" + sha(str(passage_id) + str(passage.get("text_sha256")) + self.model + PROMPT_VERSION)[:24],
                    "provider_id": self.provider_id,
                    "model": self.model,
                    "reasoning_effort": self.reasoning_effort,
                    "prompt_version": PROMPT_VERSION,
                    "passage_id": passage_id,
                    "source_text_sha256": passage.get("text_sha256"),
                    "candidate_id": (item.get("candidate") or {}).get("id"),
                    "status": response.get("status"),
                    "parse_status": "structured_json" if model_row is not None else "missing_passage_result",
                    "model_result": model_row or {},
                    "relationships": (model_row or {}).get("relationships", []),
                    "entities": (model_row or {}).get("entities", []),
                    "events": (model_row or {}).get("events", []),
                    "usage": response.get("usage") or {},
                    "cache_key": cache_key,
                    "cache_hit": bool(response.get("cache_hit")),
                    "raw_response_sha256": sha(response.get("raw_response", "")) if response.get("raw_response") else None,
                    "review_status": "pending_review",
                    "promotion_authorized": False,
                    "external_transmission": response.get("status") == "request_complete",
                })
        return rows


class _RepairedGroqProvider:
    """Strict, resumable implementation used by the public Groq provider."""

    provider_id = "groq_openai_compatible_oss120b_v2"

    def __init__(self, *, model: str | None = None, reasoning_effort: str | None = None,
                 batch_size: int = 1, max_tokens: int = 1600, max_retries: int = 2,
                 client: Any = None):
        self.base_url = os.environ.get("GROQ_BASE_URL", DEFAULT_BASE_URL)
        self.api_key = os.environ.get("GROQ_API_KEY")
        self.model = model or os.environ.get("GROQ_MODEL", DEFAULT_MODEL)
        self.model_revision = os.environ.get("GROQ_MODEL_REVISION")
        self.reasoning_effort = reasoning_effort or os.environ.get("GROQ_REASONING_EFFORT", DEFAULT_REASONING_EFFORT)
        self.batch_size = max(1, batch_size)
        self.max_tokens = max(64, max_tokens)
        self.max_retries = max(0, max_retries)
        self.client = client
        self.available = bool(client is not None)
        self.load_error = None
        if client is None:
            if not self.api_key:
                self.load_error = "GROQ_API_KEY is not inherited by the coding process"
            else:
                try:
                    from openai import OpenAI
                    self.client = OpenAI(api_key=self.api_key, base_url=self.base_url,
                                         max_retries=0, timeout=60.0)
                    self.available = True
                except Exception as exc:  # pragma: no cover - environment-dependent
                    self.load_error = f"{type(exc).__name__}: {exc}"
        self.checkpoint = _load_checkpoint()
        self.run_id = "run:" + sha(_now() + self.model + self.reasoning_effort)[:24]
        self.checkpoint["current_run"] = {
            "run_id": self.run_id, "request_attempts": 0, "successful_requests": 0,
            "cache_hits": 0, "input_tokens": 0, "output_tokens": 0,
            "reasoning_tokens": 0, "total_tokens": 0, "reserved_output_tokens": 0,
            "reserved_input_tokens": 0,
        }
        self._refresh_quota_window()
        _save_checkpoint(self.checkpoint)

    def _generation_settings(self) -> dict:
        return {"temperature": 0, "max_tokens": self.max_tokens,
                "reasoning_effort": self.reasoning_effort, "response_format": "json_schema"}

    def _task_key(self, item: dict) -> str:
        passage = item.get("passage") or {}
        candidate = item.get("candidate") or {}
        payload = {
            "provider": self.provider_id, "base_url": self.base_url,
            "model": self.model, "model_revision": self.model_revision,
            "reasoning_effort": self.reasoning_effort,
            "prompt_version": PROMPT_VERSION, "schema_version": SCHEMA_VERSION,
            "schema_sha256": _schema_fingerprint(), "ontology_sha256": _ontology_fingerprint(),
            "generation_settings": self._generation_settings(),
            "passage_id": passage.get("id"), "source_text_sha256": passage.get("text_sha256"),
            "content_sha256": passage.get("text_sha256") or sha(str(passage.get("content", ""))), "candidate": candidate,
        }
        return "task:" + sha(json.dumps(payload, ensure_ascii=False, sort_keys=True))[:32]

    def _cache_key(self, items: list[dict]) -> str:
        payload = {
            "provider": self.provider_id, "base_url": self.base_url,
            "model": self.model, "model_revision": self.model_revision,
            "reasoning_effort": self.reasoning_effort,
            "prompt_version": PROMPT_VERSION, "schema_version": SCHEMA_VERSION,
            "schema_sha256": _schema_fingerprint(), "ontology_sha256": _ontology_fingerprint(),
            "generation_settings": self._generation_settings(),
            "items": [{"task_key": self._task_key(item),
                        "passage_id": item.get("passage", {}).get("id"),
                        "source_text_sha256": item.get("passage", {}).get("text_sha256"),
                        "content_sha256": item.get("passage", {}).get("text_sha256") or sha(str(item.get("passage", {}).get("content", ""))),
                        "candidate_content_sha256": sha(json.dumps(item.get("candidate") or {}, ensure_ascii=False, sort_keys=True))}
                       for item in items],
        }
        return sha(json.dumps(payload, ensure_ascii=False, sort_keys=True))

    def _prompt(self, items: list[dict]) -> list[dict]:
        payload = []
        for item in items:
            passage = item.get("passage") or {}
            candidate = item.get("candidate") or {}
            payload.append({
                "passage_id": passage.get("id"),
                "source_text_sha256": passage.get("text_sha256"),
                "section_type": passage.get("section_type"),
                "candidate": {
                    "id": candidate.get("id"), "predicate": candidate.get("predicate"),
                    "subject": candidate.get("subject"), "object": candidate.get("object"),
                    "subject_surface": (candidate.get("qualifiers") or {}).get("subject_surface"),
                    "object_surface": (candidate.get("qualifiers") or {}).get("object_surface"),
                    "evidence_quote": (candidate.get("evidence") or {}).get("quote"),
                },
                "content": passage.get("content", ""),
            })
        return payload

    def _system_prompt(self) -> str:
        return (
            "Extract evidence-backed Vai\u1e63\u1e47ava knowledge from the supplied passages. "
            "Return only the strict JSON Schema object requested by the API. Include exactly one "
            "results item for every supplied passage_id, even when all three arrays are empty. "
            "Preserve each passage_id exactly. Extract only explicit relationships, including "
            "appositive phrases, subordinate clauses, parenthetical and nested genealogical "
            "descriptions. Distinguish explicit instructions from enduring teacher-disciple "
            "relationships. Do not infer from proximity, negated, hypothetical or merely reported "
            "claims. Preserve unknown identities as candidates rather than substituting a nearby "
            "seed. Every entity, relationship and event requires a nonempty verbatim evidence_quote."
        )

    def _response_format(self) -> dict:
        return {"type": "json_schema", "json_schema": {
            "name": "vedabase_semantic_extraction", "strict": True,
            "schema": _structured_response_schema(),
        }}

    @staticmethod
    def _estimate_tokens(items: list[dict]) -> int:
        return max(1, (len(json.dumps(items, ensure_ascii=False)) + 3) // 4)

    def _refresh_quota_window(self) -> None:
        now = time.time()
        windows = self.checkpoint.setdefault("quota_windows", {})
        for window in windows.values():
            if not isinstance(window, dict):
                continue
            reset_at = window.get("reset_at")
            try:
                reset_epoch = datetime.fromisoformat(str(reset_at).replace("Z", "+00:00")).timestamp() if reset_at else None
            except (TypeError, ValueError, OSError):
                reset_epoch = None
            if reset_epoch is not None and now >= reset_epoch:
                window["reset_at"] = None
                window["reset_seconds"] = None
                window["exhausted"] = False
                # Remaining values are unknown until the next provider
                # response; do not fabricate a refreshed allowance.
                window["remaining"] = None
        cooldown = self.checkpoint.get("rate_limited_until")
        try:
            if cooldown and now >= float(cooldown):
                self.checkpoint["rate_limited_until"] = None
        except (TypeError, ValueError):
            self.checkpoint["rate_limited_until"] = None
        active_exhaustion = any(bool(window.get("exhausted")) for window in windows.values()
                                if isinstance(window, dict))
        self.checkpoint["quota_exhausted"] = active_exhaustion
        reset_epochs = []
        for window in windows.values():
            if not isinstance(window, dict) or not window.get("reset_at"):
                continue
            try:
                reset_epochs.append(datetime.fromisoformat(str(window["reset_at"]).replace("Z", "+00:00")).timestamp())
            except (TypeError, ValueError, OSError):
                continue
        self.checkpoint["quota_reset_at"] = (
            datetime.fromtimestamp(min(reset_epochs), timezone.utc).isoformat()
            if reset_epochs else None
        )

    def _set_rate_limit_state(self, headers: dict) -> None:
        self.checkpoint["rate_limit_headers"] = headers or {}
        windows = self.checkpoint.setdefault("quota_windows", {})
        for kind in ("requests", "tokens"):
            window = windows.setdefault(kind, {})
            prefix = f"x-ratelimit-"
            limit_value = (_header_value(headers, prefix + "limit-" + kind) or
                           _header_value(headers, prefix + "limit-" + kind.rstrip("s")))
            remaining_value = (_header_value(headers, prefix + "remaining-" + kind) or
                               _header_value(headers, prefix + "remaining-" + kind.rstrip("s")))
            reset_value = (_header_value(headers, prefix + "reset-" + kind) or
                           _header_value(headers, prefix + "reset-" + kind.rstrip("s")))
            if limit_value is not None and str(limit_value).strip().isdigit():
                window["limit"] = int(limit_value)
            if remaining_value is not None:
                try:
                    window["remaining"] = int(float(remaining_value))
                except (TypeError, ValueError):
                    pass
            if reset_value is not None:
                epoch, duration = _reset_epoch(reset_value)
                if epoch is not None:
                    window["reset_at"] = datetime.fromtimestamp(epoch, timezone.utc).isoformat()
                    window["reset_seconds"] = duration
            window["updated_at"] = _now()
            if window.get("remaining") is not None:
                window["exhausted"] = int(window["remaining"]) <= 0
        retry_after = _header_value(headers, "retry-after")
        if retry_after is not None:
            epoch, duration = _reset_epoch(retry_after)
            if epoch is not None:
                self.checkpoint["rate_limited_until"] = epoch
                self.checkpoint["retry_after_seconds"] = duration
        self._refresh_quota_window()

    def _quota_block_reason(self, estimated_input_tokens: int = 0) -> str | None:
        self._refresh_quota_window()
        run = self.checkpoint.get("current_run", {})
        try:
            if self.checkpoint.get("rate_limited_until") and time.time() < float(self.checkpoint["rate_limited_until"]):
                return "provider_rate_limit_cooldown"
        except (TypeError, ValueError):
            pass
        max_requests = _safe_int(os.environ.get("GROQ_MAX_REQUESTS_PER_RUN"), 0)
        max_tokens = _safe_int(os.environ.get("GROQ_MAX_TOKENS_PER_RUN"), 0)
        if self.checkpoint.get("quota_exhausted"):
            return "provider_quota_window_exhausted"
        if max_requests and int(run.get("request_attempts", 0)) >= max_requests:
            return "run_request_limit_reached"
        reserved_output = int(run.get("reserved_output_tokens", 0) or 0)
        reserved_input = int(run.get("reserved_input_tokens", 0) or 0)
        if max_tokens and int(run.get("total_tokens", 0)) + reserved_output + reserved_input + estimated_input_tokens + self.max_tokens > max_tokens:
            return "run_token_limit_would_be_exceeded"
        input_limit = _safe_int(os.environ.get("GROQ_MAX_INPUT_TOKENS_PER_RUN"), 0)
        if input_limit and int(run.get("input_tokens", 0)) + reserved_input + estimated_input_tokens > input_limit:
            return "run_input_token_limit_would_be_exceeded"
        windows = self.checkpoint.get("quota_windows", {})
        request_window = windows.get("requests", {}) if isinstance(windows, dict) else {}
        token_window = windows.get("tokens", {}) if isinstance(windows, dict) else {}
        if request_window.get("remaining") is not None and int(request_window["remaining"]) <= 0:
            return "provider_request_window_exhausted"
        estimated_total = estimated_input_tokens + self.max_tokens
        if token_window.get("remaining") is not None and int(token_window["remaining"]) < estimated_total:
            return "provider_token_window_budget_insufficient"
        return None

    def _reserve_request(self, estimated_input_tokens: int) -> None:
        run = self.checkpoint.setdefault("current_run", {})
        run["request_attempts"] = int(run.get("request_attempts", 0)) + 1
        run["reserved_output_tokens"] = int(run.get("reserved_output_tokens", 0)) + self.max_tokens
        run["reserved_input_tokens"] = int(run.get("reserved_input_tokens", 0)) + estimated_input_tokens
        daily = self.checkpoint.setdefault("daily", {})
        daily["request_attempts"] = int(daily.get("request_attempts", 0)) + 1
        _save_checkpoint(self.checkpoint)

    def _release_request_reservation(self, estimated_input_tokens: int) -> None:
        run = self.checkpoint.setdefault("current_run", {})
        run["reserved_output_tokens"] = max(
            0, int(run.get("reserved_output_tokens", 0)) - self.max_tokens)
        run["reserved_input_tokens"] = max(
            0, int(run.get("reserved_input_tokens", 0)) - estimated_input_tokens)
        _save_checkpoint(self.checkpoint)

    def _response_normalization(self, record: dict, submitted_ids: list[str]) -> dict:
        parsed = record.get("parsed")
        if parsed is None and record.get("raw_response"):
            parsed = _parse_json(record.get("raw_response", ""))
        return normalize_extraction_response(parsed, submitted_ids)

    def _request(self, items: list[dict], cache_key: str, *, force: bool = False) -> dict:
        GROQ_RESPONSE_ROOT.mkdir(parents=True, exist_ok=True)
        cache_path = GROQ_RESPONSE_ROOT / f"{cache_key}.json"
        submitted_ids = [str((item.get("passage") or {}).get("id")) for item in items]
        if cache_path.exists() and not force:
            try:
                cached = json.loads(cache_path.read_text(encoding="utf-8"))
                normalized = self._response_normalization(cached, submitted_ids)
                run = self.checkpoint.setdefault("current_run", {})
                run["cache_hits"] = int(run.get("cache_hits", 0)) + 1
                self.checkpoint["cache_hit_count"] = int(self.checkpoint.get("cache_hit_count", 0)) + 1
                self.checkpoint["last_status"] = "cache_hit"
                _save_checkpoint(self.checkpoint)
                return {**cached, "cache_hit": True, "normalization": normalized}
            except (OSError, json.JSONDecodeError):
                pass
        if not self.available:
            return {"status": "blocked_provider_unavailable", "error": self.load_error,
                    "cache_key": cache_key, "results": [], "usage": {}, "cache_hit": False}
        estimated_input_tokens = self._estimate_tokens(items)
        reason = self._quota_block_reason(estimated_input_tokens)
        if reason:
            self.checkpoint["last_status"] = "quota_exhausted_checkpoint_preserved"
            _save_checkpoint(self.checkpoint)
            return {"status": "blocked_quota", "reason": reason, "cache_key": cache_key,
                    "results": [], "usage": {}, "cache_hit": False}
        messages = [
            {"role": "system", "content": self._system_prompt()},
            {"role": "user", "content": json.dumps({"passages": self._prompt(items)}, ensure_ascii=False)},
        ]
        last_error = None
        last_error_info: dict = {}
        for attempt in range(self.max_retries + 1):
            reserved = False
            try:
                self._reserve_request(estimated_input_tokens)
                reserved = True
                response = self.client.chat.completions.create(
                    model=self.model, messages=messages, temperature=0,
                    max_tokens=self.max_tokens, reasoning_effort=self.reasoning_effort,
                    response_format=self._response_format(),
                )
                raw = _response_content(response)
                usage = _usage(response)
                headers = _headers(response)
                value = _parse_json(raw)
                choices = getattr(response, "choices", None) or []
                choice = choices[0] if choices else None
                message = getattr(choice, "message", None) if choice is not None else None
                if value is None and message is not None:
                    value = getattr(message, "parsed", None)
                record = {"status": "request_complete", "cache_key": cache_key,
                          "raw_response": raw, "parsed": value,
                          "results": _results_from_json(value), "usage": usage,
                          "headers": headers, "cache_hit": False,
                          "response_id": getattr(response, "id", None),
                          "finish_reason": getattr(choice, "finish_reason", None),
                          "refusal": getattr(message, "refusal", None) if message is not None else None,
                          "schema_version": SCHEMA_VERSION, "prompt_version": PROMPT_VERSION,
                          "retrieved_at": _now()}
                write_path = cache_path if not cache_path.exists() else GROQ_RESPONSE_ROOT / f"{cache_key}-{time.time_ns()}.json"
                write_path.write_text(json.dumps(record, ensure_ascii=False, sort_keys=True), encoding="utf-8")
                self._record_request(items, record, estimated_input_tokens)
                record["normalization"] = normalize_extraction_response(value, submitted_ids)
                return record
            except Exception as exc:  # pragma: no cover - provider/network dependent
                last_error = exc
                if reserved:
                    # A failed attempt must not consume a reservation.  This
                    # is separate from lifetime request-attempt accounting.
                    self._release_request_reservation(estimated_input_tokens)
                last_error_info = _provider_error(
                    exc, model=self.model, reasoning_effort=self.reasoning_effort,
                    max_tokens=self.max_tokens)
                self._record_failure(items, cache_key, last_error_info, attempt)
                status_code = last_error_info.get("http_status")
                category = last_error_info.get("category")
                retryable = category in {"rate_limit", "timeout", "transient_server_failure"}
                if category == "rate_limit":
                    self._set_rate_limit_state(last_error_info.get("headers") or {})
                    if not self.checkpoint.get("rate_limited_until"):
                        # A provider may omit Retry-After and reset headers.
                        # Preserve a bounded cooldown, not a fabricated daily
                        # reset or an unbounded quota block.
                        cooldown = time.time() + 60
                        self.checkpoint["rate_limited_until"] = cooldown
                        self.checkpoint["retry_after_seconds"] = 60.0
                    self.checkpoint["last_status"] = "rate_limited"
                    self.checkpoint["last_error"] = last_error_info
                    _save_checkpoint(self.checkpoint)
                    break
                if not retryable or attempt >= self.max_retries:
                    break
                retry_after = float(last_error_info.get("retry_after_seconds") or 0.0)
                time.sleep(min(30.0, max(retry_after, 2.0 ** attempt)))
        self.checkpoint["last_status"] = "request_failed"
        self.checkpoint["last_error"] = last_error_info or {
            "category": "provider_error", "exception_type": type(last_error).__name__
            if last_error else "unknown_error", "model": self.model,
            "reasoning_effort": self.reasoning_effort, "max_tokens": self.max_tokens,
        }
        _save_checkpoint(self.checkpoint)
        return {"status": "request_failed", "cache_key": cache_key, "results": [], "usage": {},
                "cache_hit": False, "error_type": type(last_error).__name__ if last_error else "unknown_error",
                "error_category": last_error_info.get("category", "provider_error"),
                "error": last_error_info.get("message"), "http_status": last_error_info.get("http_status"),
                "headers": last_error_info.get("headers") or {},
                "request_id": last_error_info.get("request_id"),
                "retry_after_seconds": last_error_info.get("retry_after_seconds")}

    def _record_failure(self, items: list[dict], cache_key: str,
                        error_info: dict, attempt: int) -> None:
        """Persist sanitized provider diagnostics without credentials or text."""
        self.checkpoint["last_error"] = error_info
        self.checkpoint["last_error_attempt"] = attempt
        GROQ_LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
        with GROQ_LEDGER_PATH.open("a", encoding="utf-8", newline="") as handle:
            handle.write(json.dumps({
                "timestamp": _now(), "status": "request_failed",
                "cache_key": cache_key, "passage_ids": [item.get("passage", {}).get("id") for item in items],
                "source_hashes": [item.get("passage", {}).get("text_sha256") for item in items],
                "model": self.model, "base_url": self.base_url,
                "reasoning_effort": self.reasoning_effort, "prompt_version": PROMPT_VERSION,
                "schema_version": SCHEMA_VERSION, "attempt": attempt,
                "error": error_info, "external_transmission": True,
            }, ensure_ascii=False, sort_keys=True) + "\n")

    def _record_request(self, items: list[dict], record: dict,
                        estimated_input_tokens: int = 0) -> None:
        usage = record.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens", 0) or 0)
        output_tokens = int(usage.get("completion_tokens", 0) or 0)
        reasoning_tokens = int(usage.get("reasoning_tokens", 0) or 0)
        total_tokens = int(usage.get("total_tokens", 0) or 0)
        run = self.checkpoint.setdefault("current_run", {})
        run["successful_requests"] = int(run.get("successful_requests", 0)) + 1
        run["input_tokens"] = int(run.get("input_tokens", 0)) + prompt_tokens
        run["output_tokens"] = int(run.get("output_tokens", 0)) + output_tokens
        run["reasoning_tokens"] = int(run.get("reasoning_tokens", 0)) + reasoning_tokens
        run["total_tokens"] = int(run.get("total_tokens", 0)) + total_tokens
        run["reserved_output_tokens"] = max(0, int(run.get("reserved_output_tokens", 0)) - self.max_tokens)
        run["reserved_input_tokens"] = max(
            0, int(run.get("reserved_input_tokens", 0)) - int(estimated_input_tokens or 0))
        lifetime = self.checkpoint
        lifetime["request_count"] = int(lifetime.get("request_count", 0)) + 1
        lifetime["input_tokens"] = int(lifetime.get("input_tokens", 0)) + prompt_tokens
        lifetime["output_tokens"] = int(lifetime.get("output_tokens", 0)) + output_tokens
        lifetime["reasoning_tokens"] = int(lifetime.get("reasoning_tokens", 0)) + reasoning_tokens
        lifetime["total_tokens"] = int(lifetime.get("total_tokens", 0)) + total_tokens
        daily = self.checkpoint.setdefault("daily", {})
        daily["successful_requests"] = int(daily.get("successful_requests", 0)) + 1
        daily["input_tokens"] = int(daily.get("input_tokens", 0)) + prompt_tokens
        daily["output_tokens"] = int(daily.get("output_tokens", 0)) + output_tokens
        daily["reasoning_tokens"] = int(daily.get("reasoning_tokens", 0)) + reasoning_tokens
        daily["total_tokens"] = int(daily.get("total_tokens", 0)) + total_tokens
        self._set_rate_limit_state(record.get("headers") or {})
        lifetime["cost_status"] = "unverified_zero_authorized_budget"
        lifetime["last_status"] = record.get("status")
        lifetime["last_error"] = None
        _save_checkpoint(lifetime)
        GROQ_LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
        with GROQ_LEDGER_PATH.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps({
                "timestamp": _now(), "status": record.get("status"),
                "cache_key": record.get("cache_key"), "response_id": record.get("response_id"),
                "passage_ids": [item.get("passage", {}).get("id") for item in items],
                "source_hashes": [item.get("passage", {}).get("text_sha256") for item in items],
                "model": self.model, "base_url": self.base_url,
                "reasoning_effort": self.reasoning_effort, "prompt_version": PROMPT_VERSION,
                "schema_version": SCHEMA_VERSION, "usage": usage,
                "headers": record.get("headers") or {},
                "finish_reason": record.get("finish_reason"), "refusal": record.get("refusal"),
                "external_transmission": True,
            }, ensure_ascii=False, sort_keys=True) + "\n")

    def _task_rows(self) -> dict[str, dict]:
        latest = {}
        if GROQ_TASK_LEDGER_PATH.exists():
            for row in _iter_jsonl(GROQ_TASK_LEDGER_PATH):
                if row.get("task_key"):
                    latest[row["task_key"]] = row
        return latest

    def _write_task(self, task_key: str, item: dict, status: str, row: dict,
                    response: dict | None = None) -> None:
        if status not in TASK_STATUSES:
            raise ValueError(f"unsupported Groq task status: {status}")
        GROQ_TASK_LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
        record = {"task_key": task_key, "status": status,
                  "passage_id": (item.get("passage") or {}).get("id"),
                  "source_text_sha256": (item.get("passage") or {}).get("text_sha256"),
                  "model": self.model, "base_url": self.base_url,
                  "prompt_version": PROMPT_VERSION, "schema_version": SCHEMA_VERSION,
                  "ontology_sha256": _ontology_fingerprint(), "updated_at": _now(),
                  "row": row, "cache_key": (response or {}).get("cache_key"),
                  "normalization_errors": (response or {}).get("normalization", {}).get("errors", [])}
        with GROQ_TASK_LEDGER_PATH.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")

    def _make_row(self, item: dict, response: dict, model_row: dict | None,
                  normalization: dict, task_status: str | None = None) -> dict:
        passage = item.get("passage") or {}
        passage_id = passage.get("id")
        arrays = model_row or {"entities": [], "relationships": [], "events": []}
        if task_status is None:
            if response.get("finish_reason") in {"length", "max_tokens"}:
                task_status = "retry_required"
            elif response.get("status") == "blocked_quota":
                task_status = "blocked_quota"
            elif response.get("status") != "request_complete":
                task_status = "failed"
            elif model_row is None:
                task_status = "missing_result" if passage_id in normalization.get("missing_passage_ids", []) else "invalid_result"
            elif normalization.get("status") == "invalid":
                task_status = "invalid_result"
            elif any(arrays.get(key) for key in ("entities", "relationships", "events")):
                task_status = "completed_nonempty"
            else:
                task_status = "completed_empty"
        parse_status = {
            "completed_nonempty": "structured_json", "completed_empty": "valid_empty",
            "missing_result": "missing_passage_result", "invalid_result": "invalid_result",
            "retry_required": "retry_required",
            "blocked_quota": "blocked_quota", "failed": "request_failed",
        }.get(task_status, "not_run")
        return {
            "id": "groq-extraction:" + sha(str(passage_id) + str(passage.get("text_sha256")) + self.model + PROMPT_VERSION)[:24],
            "provider_id": self.provider_id, "base_url": self.base_url,
            "model": self.model, "model_revision": self.model_revision,
            "reasoning_effort": self.reasoning_effort, "prompt_version": PROMPT_VERSION,
            "schema_version": SCHEMA_VERSION, "schema_sha256": _schema_fingerprint(),
            "passage_id": passage_id, "source_text_sha256": passage.get("text_sha256"),
            "candidate_id": (item.get("candidate") or {}).get("id"),
            "status": response.get("status"), "task_status": task_status,
            "parse_status": parse_status, "model_result": model_row or {},
            "relationships": arrays.get("relationships", []), "entities": arrays.get("entities", []),
            "events": arrays.get("events", []), "usage": response.get("usage") or {},
            "cache_key": response.get("cache_key"), "cache_hit": bool(response.get("cache_hit")),
            "raw_response_sha256": sha(response.get("raw_response", "")) if response.get("raw_response") else None,
            "normalization_errors": normalization.get("errors", []),
            "missing_passage_ids": normalization.get("missing_passage_ids", []),
            "duplicate_passage_ids": normalization.get("duplicate_passage_ids", []),
            "unexpected_passage_ids": normalization.get("unexpected_passage_ids", []),
            "finish_reason": response.get("finish_reason"), "refusal": response.get("refusal"),
            "response_id": response.get("response_id"),
            "error": response.get("error"), "error_category": response.get("error_category"),
            "http_status": response.get("http_status"), "request_id": response.get("request_id"),
            "retry_after_seconds": response.get("retry_after_seconds"),
            "review_status": "pending_review", "promotion_authorized": False,
            "external_transmission": response.get("status") == "request_complete",
        }

    def extract_batch(self, items: list[dict], *, force: bool = False,
                      remote_authorized: bool = False) -> list[dict]:
        if not remote_authorized:
            return [{"id": "groq-extraction:" + sha(str(item.get("passage", {}).get("id")) + self.model)[:24],
                     "provider_id": self.provider_id, "model": self.model,
                     "passage_id": item.get("passage", {}).get("id"),
                     "source_text_sha256": item.get("passage", {}).get("text_sha256"),
                     "status": "blocked_remote_processing_not_authorized", "task_status": "failed",
                     "parse_status": "not_run", "relationships": [], "entities": [], "events": [],
                     "review_status": "pending_review", "promotion_authorized": False,
                     "external_transmission": False} for item in items]
        task_rows = self._task_rows()
        rows_by_id: dict[str, dict] = {}
        pending: list[dict] = []
        for item in items:
            task_key = self._task_key(item)
            prior = task_rows.get(task_key)
            if prior and prior.get("status") in {"completed_nonempty", "completed_empty"} and not force:
                prior_row = dict(prior.get("row") or {})
                prior_row["cache_hit"] = True
                prior_row["task_reused"] = True
                rows_by_id[str((item.get("passage") or {}).get("id"))] = prior_row
            else:
                pending.append(item)
        for item in pending:
            self._write_task(self._task_key(item), item, "pending",
                             {"passage_id": (item.get("passage") or {}).get("id")})
        for offset in range(0, len(pending), self.batch_size):
            batch = pending[offset:offset + self.batch_size]
            for item in batch:
                self._write_task(self._task_key(item), item, "in_progress",
                                 {"passage_id": (item.get("passage") or {}).get("id")})
            cache_key = self._cache_key(batch)
            response = self._request(batch, cache_key, force=force)
            submitted_ids = [str((i.get("passage") or {}).get("id")) for i in batch]
            normalization = response.get("normalization") or self._response_normalization(response, submitted_ids)
            by_passage = {str(row.get("passage_id")): row for row in normalization.get("results", [])}
            missing_items = [item for item in batch if str((item.get("passage") or {}).get("id")) not in by_passage]
            if missing_items and response.get("status") == "request_complete":
                retry_response = self._request(missing_items, self._cache_key(missing_items), force=False)
                retry_norm = retry_response.get("normalization") or self._response_normalization(retry_response, [str((i.get("passage") or {}).get("id")) for i in missing_items])
                for retry_row in retry_norm.get("results", []):
                    by_passage[str(retry_row.get("passage_id"))] = retry_row
                normalization = {**normalization,
                                 "missing_passage_ids": sorted(set(normalization.get("missing_passage_ids", [])) - set(by_passage)),
                                 "errors": sorted(set(normalization.get("errors", [])) | set(retry_norm.get("errors", [])))}
            for item in batch:
                passage_id = str((item.get("passage") or {}).get("id"))
                model_row = by_passage.get(passage_id)
                row = self._make_row(item, response, model_row, normalization)
                rows_by_id[passage_id] = row
                self._write_task(self._task_key(item), item, row["task_status"], row, response)
        return [rows_by_id[str((item.get("passage") or {}).get("id"))] for item in items]


# Keep one provider symbol for all existing callers while the former provider
# implementation remains available in source history for artifact inspection.
GroqProvider = _RepairedGroqProvider


def _registry_maps() -> tuple[dict[str, list[dict]], dict[str, list[dict]]]:
    accepted: dict[str, list[dict]] = {}
    candidates: dict[str, list[dict]] = {}
    for path, target in ((REGISTRY_FILES["accepted"], accepted), (ROOT / "registry" / "candidate_entities.jsonl", candidates)):
        for row in _iter_jsonl(path):
            values = [row.get("canonical_name"), row.get("label"), *(row.get("aliases") or []),
                      *(row.get("alternative_names") or [])]
            for value in values:
                key = normalize_surface(str(value or ""))
                if key:
                    target.setdefault(key, []).append(row)
    return accepted, candidates


def _normalise_predicate(predicate: str | None, subject: str | None, object_: str | None) -> tuple[str | None, str | None, str | None, str | None]:
    value = str(predicate or "").strip().upper().replace("-", "_").replace(" ", "_")
    if value == "CHILD_OF":
        return "PARENT_OF", object_, subject, "inverse_child_of"
    if value in {"TAUGHT_BY", "INSTRUCTED_BY"}:
        return "TEACHER_OF" if value == "TAUGHT_BY" else "INSTRUCTS", object_, subject, "inverse_taught_by"
    if value == "TEACHES":
        return "TEACHER_OF", subject, object_, "teaches_to_teacher_of"
    if value == "STUDENT_OF":
        return "DISCIPLE_OF", subject, object_, "student_of_disciple_of"
    aliases = _ontology_definition().get("predicate_aliases", {})
    value = aliases.get(value, value)
    return (value if value in _semantic_predicates() else None), subject, object_, None


def _surface_entity(surface: str | None, passage: dict, role: str, proposed_type: str | None,
                    accepted: dict[str, list[dict]], candidates: dict[str, list[dict]],
                    entity_rows: dict[str, dict]) -> tuple[str | None, dict]:
    clean = str(surface or "").strip()
    key = normalize_surface(clean)
    accepted_rows = accepted.get(key, [])
    accepted_ids = sorted({row.get("id") for row in accepted_rows if row.get("id")})
    candidate_rows = candidates.get(key, [])
    candidate_ids = sorted({row.get("id") for row in candidate_rows if row.get("id")})
    if len(accepted_ids) == 1:
        return accepted_ids[0], {"surface": clean, "resolution_status": "accepted_registry_identity", "candidate_ids": []}
    if len(candidate_ids) == 1:
        return candidate_ids[0], {"surface": clean, "resolution_status": "existing_candidate_identity", "candidate_ids": candidate_ids}
    if not clean:
        return None, {"surface": clean, "resolution_status": "missing_surface", "candidate_ids": candidate_ids}
    entity_id = "candidate:groq-entity:" + sha(normalize_surface(clean) + passage.get("id", "") + role)[:24]
    mention = {
        "passage_id": passage.get("id"), "quote": clean, "span": None,
        "text_sha256": passage.get("text_sha256"), "section_type": passage.get("section_type"),
        "source_url": passage.get("url"),
    }
    entity_rows.setdefault(entity_id, {
        "id": entity_id, "canonical_name": clean, "label": clean, "aliases": [clean],
        "type": proposed_type or "Personality", "entity_type": proposed_type or "Personality",
        "candidate_state": "groq_model_candidate", "verification_status": "pending_review",
        "discovery_methods": ["groq_model_v1"], "identity_resolution_candidates": candidate_ids,
        "ambiguity_status": "unresolved_identity" if candidate_ids else "new_entity_candidate",
        "supporting_source_mentions": [mention], "promotion_authorized": False,
    })
    return entity_id, {"surface": clean, "resolution_status": "new_or_ambiguous_model_candidate",
                      "candidate_ids": candidate_ids}


def _evidence_for_relation(relation: dict, passage: dict) -> tuple[dict, bool]:
    content = str(passage.get("content", ""))
    quote = str(relation.get("evidence_quote") or relation.get("quote") or "")
    span = relation.get("evidence_span") or relation.get("span")
    exact = False
    if isinstance(span, list) and len(span) == 2:
        try:
            exact = 0 <= int(span[0]) <= int(span[1]) <= len(content) and content[int(span[0]):int(span[1])] == quote
        except (TypeError, ValueError):
            exact = False
    if not exact and quote:
        start = content.find(quote)
        if start >= 0:
            span = [start, start + len(quote)]
            exact = content[start:start + len(quote)] == quote
    if not isinstance(span, list) or len(span) != 2:
        span = [0, 0]
    evidence = {
        "passage_id": passage.get("id"), "section_type": passage.get("section_type"),
        "source_url": passage.get("url"), "text_sha256": passage.get("text_sha256"),
        "span": span, "quote": quote,
    }
    return evidence, exact and passage.get("text_sha256") == sha(content)


def materialize_model_candidates(rows: list[dict], passages: dict[str, dict]) -> tuple[list[dict], list[dict], list[dict]]:
    accepted, candidates = _registry_maps()
    entity_rows: dict[str, dict] = {}
    relation_rows = []
    event_rows = []
    for row in rows:
        passage = passages.get(row.get("passage_id"))
        if not passage:
            continue
        result = row.get("model_result") or {}
        # Preserve explicitly extracted entities even when a passage has no
        # relationship endpoint.  Previously only relationship endpoints could
        # create candidate entities, which silently discarded agent-authored
        # discoveries from otherwise valid structured results.
        for index, entity in enumerate(result.get("entities", []) if isinstance(result, dict) else []):
            if not isinstance(entity, dict):
                continue
            surface = (entity.get("surface") or entity.get("canonical_name") or
                       entity.get("label") or entity.get("name"))
            if not str(surface or "").strip():
                continue
            entity_id, resolution = _surface_entity(
                surface, passage, f"entity_{index}",
                entity.get("entity_type") or entity.get("type"),
                accepted, candidates, entity_rows,
            )
            # A single pre-existing candidate identity is returned by
            # ``_surface_entity`` without creating a row.  Keep a local
            # evidence-bearing candidate view for explicit agent entities;
            # accepted registry IDs remain resolved and are not duplicated.
            if entity_id and entity_id.startswith("candidate:") and entity_id not in entity_rows:
                entity_rows[entity_id] = {
                    "id": entity_id, "canonical_name": str(surface).strip(),
                    "label": str(surface).strip(), "aliases": [str(surface).strip()],
                    "type": entity.get("entity_type") or entity.get("type") or "Personality",
                    "entity_type": entity.get("entity_type") or entity.get("type") or "Personality",
                    "candidate_state": "agent_or_model_entity_candidate",
                    "verification_status": "pending_review",
                    "discovery_methods": ["agent_local_source_review_v1"],
                    "identity_resolution_candidates": resolution.get("candidate_ids", []),
                    "ambiguity_status": "unresolved_identity" if resolution.get("candidate_ids") else "new_entity_candidate",
                    "supporting_source_mentions": [], "promotion_authorized": False,
                }
            if not entity_id or entity_id not in entity_rows:
                continue
            evidence, evidence_valid = _evidence_for_relation_v2(entity, passage)
            row_data = entity_rows[entity_id]
            row_data.update({
                "canonical_name": str(surface).strip(),
                "label": str(surface).strip(),
                "type": entity.get("entity_type") or entity.get("type") or row_data.get("type"),
                "entity_type": entity.get("entity_type") or entity.get("type") or row_data.get("entity_type"),
                "candidate_state": "agent_or_model_entity_candidate",
                "verification_status": "model_evidence_validated_pending_review" if evidence_valid else "model_evidence_invalid_pending_review",
                "supporting_source_mentions": [{**(row_data.get("supporting_source_mentions") or [{}])[0],
                                                 "quote": evidence.get("quote"),
                                                 "span": evidence.get("span"),
                                                 "text_sha256": evidence.get("text_sha256")}],
                "evidence": evidence,
                "entity_resolution": resolution,
            })
        for index, relation in enumerate(result.get("relationships", []) if isinstance(result, dict) else []):
            if not isinstance(relation, dict):
                continue
            subject_surface = relation.get("subject_surface")
            object_surface = relation.get("object_surface")
            predicate, subject_surface, object_surface, direction_rule = _normalise_predicate(
                relation.get("predicate"), subject_surface, object_surface)
            if not predicate:
                continue
            subject_id, subject_resolution = _surface_entity(subject_surface, passage, "subject",
                                                             relation.get("subject_entity_type"), accepted, candidates, entity_rows)
            object_id, object_resolution = _surface_entity(object_surface, passage, "object",
                                                           relation.get("object_entity_type"), accepted, candidates, entity_rows)
            evidence, evidence_valid = _evidence_for_relation(relation, passage)
            negated = bool(relation.get("negated"))
            modality = relation.get("modality") or "asserted"
            relation_rows.append({
                "id": "candidate:groq-relationship:" + sha(passage.get("id", "") + str(index) + json.dumps(relation, ensure_ascii=False, sort_keys=True))[:24],
                "subject": subject_id, "predicate": predicate, "object": object_id,
                "source_passage_id": passage.get("id"), "review_status": "pending_review",
                "promotion_authorized": False,
                "verification_status": "model_evidence_validated_pending_review" if evidence_valid else "model_evidence_invalid_pending_review",
                "extraction_method": "groq_model_v1", "evidence_class": "model_extracted_candidate",
                "evidence": evidence,
                "qualifiers": {
                    "section_type": passage.get("section_type"),
                    "subject_surface": subject_surface, "object_surface": object_surface,
                    "subject_proposed_identity": relation.get("subject_proposed_identity"),
                    "object_proposed_identity": relation.get("object_proposed_identity"),
                    "unknown_entity_candidates": relation.get("unknown_entity_candidates") or [],
                    "negated": negated, "modality": modality,
                    "reported_speech": relation.get("reported_speech"),
                    "attribution": relation.get("attribution"),
                    "direction": relation.get("direction"),
                    "alternative_interpretations": relation.get("alternative_interpretations") or [],
                    "direction_normalization": direction_rule,
                    "subject_resolution": subject_resolution, "object_resolution": object_resolution,
                },
                "candidate_reason": "model_output_requires_independent_review" if evidence_valid else "model_evidence_span_not_validated",
                "semantic_verification_recommendation": "review_required",
            })
        for index, event in enumerate(result.get("events", []) if isinstance(result, dict) else []):
            if isinstance(event, dict):
                event_rows.append({
                    "id": "event:candidate:groq:" + sha(passage.get("id", "") + str(index) + json.dumps(event, ensure_ascii=False, sort_keys=True))[:24],
                    "event_type": event.get("event_type") or event.get("type"),
                    "source_passage_id": passage.get("id"), "content": event.get("description") or event.get("evidence_quote"),
                    "review_status": "pending_review", "promotion_authorized": False,
                    "extraction_method": "groq_model_v1", "evidence": _evidence_for_relation(event, passage)[0],
                })
    return relation_rows, list(entity_rows.values()), event_rows


def _evidence_for_relation_v2(relation: dict, passage: dict) -> tuple[dict, bool]:
    content = str(passage.get("content", ""))
    quote = str(relation.get("evidence_quote") or relation.get("quote") or "").strip()
    expected_hash = passage.get("text_sha256")
    actual_hash = sha(content)
    span_value = relation.get("evidence_span") if relation.get("evidence_span") is not None else relation.get("span")
    span = None
    exact = False
    ambiguity = False
    if not quote:
        reason = "evidence_quote_empty"
    elif expected_hash != actual_hash:
        reason = "source_hash_mismatch"
    elif isinstance(span_value, list) and len(span_value) == 2:
        try:
            start, end = int(span_value[0]), int(span_value[1])
            span = [start, end]
            exact = 0 <= start < end <= len(content) and content[start:end] == quote
            reason = "exact_span" if exact else "evidence_span_mismatch"
        except (TypeError, ValueError):
            reason = "evidence_span_malformed"
    else:
        occurrences = [match.start() for match in re.finditer(re.escape(quote), content)]
        if len(occurrences) == 1:
            start = occurrences[0]
            span = [start, start + len(quote)]
            exact = True
            reason = "derived_unique_span"
        elif len(occurrences) > 1:
            ambiguity = True
            reason = "evidence_quote_repeated_without_span"
        else:
            reason = "evidence_quote_not_found"
    evidence = {
        "passage_id": passage.get("id"), "section_type": passage.get("section_type"),
        "source_url": passage.get("url"), "text_sha256": expected_hash,
        "span": span, "quote": quote, "evidence_status": reason,
        "evidence_ambiguity": ambiguity,
    }
    return evidence, bool(exact and not ambiguity and expected_hash == actual_hash and quote)


def _evidence_for_entity(entity: dict, passage: dict) -> tuple[dict, bool]:
    return _evidence_for_relation(entity, passage)


def _surface_entity_v2(surface: str | None, passage: dict, role: str, proposed_type: str | None,
                       identity_candidates: list[str] | None, evidence: dict, accepted: dict[str, list[dict]],
                       candidates: dict[str, list[dict]], entity_rows: dict[str, dict]) -> tuple[str | None, dict]:
    clean = str(surface or "").strip()
    key = normalize_surface(clean)
    type_value = proposed_type if proposed_type in _ontology_node_types() else UNRESOLVED_ENTITY_TYPE
    # A concept/practice explanation may be about the source section itself.
    # Resolve an explicit passage-level identity to the canonical passage node
    # rather than manufacturing a Personality from the surface phrase.
    if type_value in {"TextSection", "Passage"}:
        passage_keys = {normalize_surface(str(passage.get("id") or "")),
                        normalize_surface(str(passage.get("reference") or ""))}
        identity_keys = {normalize_surface(str(value)) for value in (identity_candidates or []) if value}
        if key in passage_keys or normalize_surface(str(passage.get("id") or "")) in identity_keys:
            return passage.get("id"), {"surface": clean, "resolution_status": "passage_level_subject",
                                       "candidate_ids": [], "entity_type": "TextSection"}
    accepted_ids = sorted({row.get("id") for row in accepted.get(key, []) if row.get("id")})
    candidate_ids = sorted({row.get("id") for row in candidates.get(key, []) if row.get("id")})
    model_ids = sorted({str(value) for value in (identity_candidates or []) if value})
    all_identity_ids = sorted(set(accepted_ids + candidate_ids + model_ids))
    if not clean:
        return None, {"surface": clean, "resolution_status": "missing_surface", "candidate_ids": all_identity_ids}
    # Do not collapse a contextually typed mention into a registry row whose
    # ontology type disagrees with the source reading.  For example, the
    # generic phrase "Personality of Godhead" may have been discovered as a
    # philosophical term upstream, while this passage uses it as a divine
    # manifestation in a genealogical clause.  Preserve that distinction as a
    # typed candidate for review instead of silently coercing the mention.
    if type_value != UNRESOLVED_ENTITY_TYPE:
        registry_rows = accepted.get(key, []) + candidates.get(key, [])
        conflicting_types = sorted({str(row.get("type") or row.get("entity_type"))
                                     for row in registry_rows
                                     if row.get("id") in all_identity_ids and
                                     (row.get("type") or row.get("entity_type")) and
                                     (row.get("type") or row.get("entity_type")) != type_value})
        if conflicting_types:
            entity_id = "candidate:groq-typed-entity:" + sha(
                normalize_surface(clean) + passage.get("id", "") + role + type_value)[:24]
            mention = {**evidence, "surface": clean, "role": role}
            entity_rows.setdefault(entity_id, {
                "id": entity_id, "canonical_name": clean, "label": clean, "aliases": [clean],
                "type": type_value, "entity_type": type_value,
                "candidate_state": "contextual_type_conflict_candidate",
                "verification_status": "pending_review",
                "discovery_methods": ["agent_local_source_review_v1"],
                "identity_resolution_candidates": all_identity_ids,
                "ambiguity_status": "contextual_type_conflict",
                "supporting_source_mentions": [mention], "evidence": evidence,
                "promotion_authorized": False,
            })
            entity_rows[entity_id].setdefault("evidence", evidence)
            return entity_id, {"surface": clean,
                               "resolution_status": "contextual_type_conflict",
                               "candidate_ids": all_identity_ids,
                               "registry_types": conflicting_types,
                               "proposed_type": type_value}
    # A model may repeat the canonical ID already present in the accepted
    # registry.  That is confirmation of the same endpoint, not an ambiguity;
    # do not manufacture a candidate identity merely because the model echoed
    # the known ID in ``subject_identity``/``object_identity``.
    if len(accepted_ids) == 1 and model_ids and accepted_ids[0] in model_ids:
        return accepted_ids[0], {
            "surface": clean,
            "resolution_status": "model_identity_matches_accepted_registry",
            "candidate_ids": sorted(set(candidate_ids)),
        }
    if (len(accepted_ids) == 1 and not candidate_ids and
            (not model_ids or set(model_ids).issubset(set(accepted_ids)))):
        return accepted_ids[0], {"surface": clean, "resolution_status": "accepted_registry_identity", "candidate_ids": []}
    if len(all_identity_ids) == 1 and not accepted_ids:
        return all_identity_ids[0], {"surface": clean, "resolution_status": "existing_candidate_identity", "candidate_ids": all_identity_ids}
    entity_id = "candidate:groq-entity:" + sha(normalize_surface(clean) + passage.get("id", "") + role)[:24]
    mention = {**evidence, "surface": clean, "role": role}
    entity_rows.setdefault(entity_id, {
        "id": entity_id, "canonical_name": clean, "label": clean, "aliases": [clean],
        "type": type_value, "entity_type": type_value,
        "candidate_state": "groq_model_candidate", "verification_status": "pending_review",
        "discovery_methods": ["groq_model_v2"], "identity_resolution_candidates": all_identity_ids,
        "ambiguity_status": "unresolved_identity" if all_identity_ids else "new_entity_candidate",
        "supporting_source_mentions": [mention], "evidence": evidence,
        "promotion_authorized": False,
    })
    # Keep a direct evidence envelope on every materialized entity row.  The
    # source mention list is useful for aggregation, but downstream integrity
    # gates must be able to validate a candidate without reconstructing
    # evidence from a nested mention.
    entity_rows[entity_id].setdefault("evidence", evidence)
    return entity_id, {"surface": clean,
                      "resolution_status": "ambiguous_or_new_model_candidate" if all_identity_ids else "new_model_candidate",
                      "candidate_ids": all_identity_ids}


def _normalise_relation_fields(relation: dict) -> tuple[dict, str | None, str | None, str | None, str | None]:
    predicate = relation.get("predicate")
    subject_surface = relation.get("subject_surface")
    object_surface = relation.get("object_surface")
    normalized_predicate, normalized_subject, normalized_object, direction_rule = _normalise_predicate(
        predicate, subject_surface, object_surface)
    normalized = dict(relation)
    normalized["predicate"] = normalized_predicate
    normalized["subject_surface"] = normalized_subject
    normalized["object_surface"] = normalized_object
    if direction_rule in {"inverse_child_of", "inverse_taught_by"}:
        # Swap every endpoint-specific field, not just the display surfaces.
        # This keeps types, identity hints and any future subject/object
        # metadata attached to the endpoint after inverse normalization.
        endpoint_pairs: set[tuple[str, str]] = set()
        for key in relation:
            if key.startswith("subject_"):
                counterpart = "object_" + key[len("subject_"):]
                if counterpart in relation:
                    endpoint_pairs.add((key, counterpart))
            elif key.startswith("object_"):
                counterpart = "subject_" + key[len("object_"):]
                if counterpart in relation:
                    endpoint_pairs.add((counterpart, key))
        endpoint_pairs.update({("subject_surface", "object_surface")})
        for left, right in endpoint_pairs:
            normalized[left], normalized[right] = relation.get(right), relation.get(left)
    return normalized, normalized_predicate, normalized_subject, normalized_object, direction_rule


def _registry_entity_types(accepted: dict[str, list[dict]],
                           candidates: dict[str, list[dict]]) -> dict[str, str]:
    """Flatten registry aliases into the endpoint type map used by validation."""
    entity_types: dict[str, str] = {}
    for rows in (accepted.values(), candidates.values()):
        for bucket in rows:
            for row in bucket:
                entity_id = row.get("id")
                entity_type = row.get("type") or row.get("entity_type")
                if entity_id and entity_type:
                    entity_types.setdefault(entity_id, entity_type)
    return entity_types


def _model_qualifiers(relation: dict, passage: dict, predicate: str,
                      subject_surface: str | None, object_surface: str | None,
                      subject_resolution: dict, object_resolution: dict,
                      direction_rule: str | None, negated: bool, modality: str) -> dict:
    """Build a provider-neutral qualifier envelope without asserting entailment."""
    reported_speech = relation.get("reported_speech")
    # The ontology treats this as an epistemic/context flag, not a free-form
    # model string.  Older/local task rows may omit it; derive a conservative
    # boolean from the source section rather than emitting ``null`` and
    # failing structural validation.
    if not isinstance(reported_speech, bool):
        reported_speech = passage.get("section_type") in {"translation", "synonyms"}
    qualifiers = {
        "section_type": passage.get("section_type"),
        "subject_surface": subject_surface, "object_surface": object_surface,
        "subject_proposed_identity": relation.get("subject_proposed_identity") or relation.get("subject_identity"),
        "object_proposed_identity": relation.get("object_proposed_identity") or relation.get("object_identity"),
        "unknown_entity_candidates": relation.get("unknown_entity_candidates") or [],
        "negated": negated, "modality": relation.get("modality") or modality,
        "reported_speech": reported_speech,
        "attribution": relation.get("attribution"),
        "direction": relation.get("direction"),
        "alternative_interpretations": relation.get("alternative_interpretations") or [],
        "direction_normalization": direction_rule,
        "subject_resolution": subject_resolution, "object_resolution": object_resolution,
        # These fields are extraction context, not semantic proof.  A stable
        # passage identifier is safe to retain as narrative context; missing
        # predicate-specific facts remain missing and fail structural gates.
        "narrative_context": relation.get("narrative_context") or passage.get("reference") or passage.get("id"),
        "relation_rule": relation.get("relation_rule") or "groq_model_relation",
    }
    if predicate == "INSTRUCTS":
        qualifiers["speaker"] = relation.get("speaker") or subject_surface
        qualifiers["listener"] = relation.get("listener") or object_surface
    if predicate == "PARTICIPATES_IN":
        qualifiers["event_role"] = relation.get("event_role")
    if predicate == "OCCURRED_AT":
        qualifiers["location_basis"] = relation.get("location_basis")
    if predicate == "MANIFESTATION_OF":
        qualifiers["theological_scope"] = relation.get("theological_scope")
    if predicate == "EXPLAINS_CONCEPT":
        qualifiers["definition_scope"] = relation.get("definition_scope")
    if predicate == "DESCRIBES_PRACTICE":
        qualifiers["practice_scope"] = relation.get("practice_scope")
    if predicate == "CAUSES":
        qualifiers["causal_marker"] = relation.get("causal_marker")
    if predicate == "RECEIVES_BOON":
        qualifiers["grantor"] = relation.get("grantor")
    if predicate == "RECEIVES_CURSE":
        qualifiers["cursers"] = relation.get("cursers")
    return qualifiers


def _validate_model_relationships(relation_rows: list[dict], entity_rows: list[dict],
                                  passages: dict[str, dict], accepted: dict[str, list[dict]],
                                  candidates: dict[str, list[dict]]) -> None:
    """Apply the same ontology/evidence contract used by deterministic rows.

    Structural validation is deliberately separate from semantic entailment:
    a row can be ontology-valid while still requiring independent review.
    Invalid or unresolved model rows remain in the candidate audit layer and
    cannot be published as graph assertions.
    """
    entity_types = _registry_entity_types(accepted, candidates)
    for passage_id, passage in passages.items():
        if passage_id:
            entity_types.setdefault(passage_id, "TextSection")
    for row in entity_rows:
        entity_id = row.get("id")
        entity_type = row.get("type") or row.get("entity_type")
        if entity_id and entity_type:
            entity_types[entity_id] = entity_type
        resolved_id = row.get("resolved_entity_id")
        if resolved_id and entity_type:
            entity_types.setdefault(resolved_id, entity_type)

    valid_rows, invalid_rows = validate_candidate_rows(relation_rows, entity_types, passages.get)
    invalid_ids = {row.get("id") for row in invalid_rows}
    for row in relation_rows:
        row["semantic_review"] = {
            "required": True, "status": "pending_review", "entailment_verified": False,
            "promotion_authorized": False,
        }
        if row.get("id") in invalid_ids:
            diagnostics = row.get("ontology_validation") or {"valid": False, "error": "structural validation failed"}
            row["assertion_eligible"] = False
            row["review_status"] = "audit_only"
            row["verification_status"] = "candidate_requires_structural_review"
            row["candidate_reason"] = "ontology_validation_failed"
        else:
            diagnostics = row.get("ontology_validation") or {"valid": True}
            # The model may supply an assertive, unambiguous row, but this
            # gate does not grant semantic acceptance.
            row["assertion_eligible"] = bool(row.get("assertion_eligible"))
            if row["assertion_eligible"]:
                row["verification_status"] = "candidate_structurally_valid_pending_semantic_review"
                row["candidate_reason"] = "ontology_valid_requires_semantic_review"


def _materialize_model_candidates_v2(
    rows: list[dict], passages: dict[str, dict],
    *, registry_maps: tuple[dict[str, list[dict]], dict[str, list[dict]]] | None = None,
) -> tuple[list[dict], list[dict], list[dict]]:
    # A caller processing a bounded batch can supply one loaded registry
    # context.  The default remains backward-compatible for existing callers.
    accepted, candidates = registry_maps if registry_maps is not None else _registry_maps()
    entity_rows: dict[str, dict] = {}
    relation_rows: list[dict] = []
    event_rows: list[dict] = []
    non_assertive = {"hypothetical", "conditional", "speculative", "uncertain", "negated"}
    for row in rows:
        passage = passages.get(row.get("passage_id"))
        if not passage:
            continue
        result = row.get("model_result") or {}
        normalized_input = {"results": [result]} if all(
            isinstance(result.get(key), list) for key in ("entities", "relationships", "events")
        ) else result
        normalized = normalize_extraction_response(normalized_input, [str(row.get("passage_id"))])
        normalized_rows = normalized.get("results", [])
        result = normalized_rows[0] if normalized_rows else {
            "entities": row.get("entities") or [], "relationships": row.get("relationships") or [],
            "events": row.get("events") or [], "passage_id": row.get("passage_id"),
        }
        # Entity discovery is independent from relationship discovery.
        for index, entity in enumerate(result.get("entities", [])):
            if not isinstance(entity, dict):
                continue
            evidence, evidence_valid = _evidence_for_entity(entity, passage)
            if not evidence_valid:
                continue
            surface = entity.get("surface") or entity.get("entity_surface") or entity.get("canonical_name")
            entity_id, resolution = _surface_entity_v2(
                surface, passage, "entity", entity.get("entity_type"),
                list(entity.get("identity_candidates") or []) + ([entity.get("proposed_identity")] if entity.get("proposed_identity") else []),
                evidence, accepted, candidates, entity_rows)
            if entity_id:
                if entity_id in entity_rows:
                    entity_rows[entity_id]["supporting_source_mentions"][-1]["entity_index"] = index
                    entity_rows[entity_id]["standalone_entity_mention"] = True
                else:
                    # Preserve a source-linked model entity even when it
                    # resolves to an already accepted/candidate registry ID.
                    # Previously only newly manufactured IDs were returned,
                    # silently discarding standalone known entities.
                    resolved_row = next((candidate_row for bucket in accepted.values() for candidate_row in bucket
                                         if candidate_row.get("id") == entity_id), None)
                    if resolved_row is None:
                        resolved_row = next((candidate_row for bucket in candidates.values() for candidate_row in bucket
                                             if candidate_row.get("id") == entity_id), None)
                    entity_type = ((resolved_row or {}).get("type") or
                                   (resolved_row or {}).get("entity_type") or
                                   entity.get("entity_type") or UNRESOLVED_ENTITY_TYPE)
                    mention_id = "mention:groq-entity:" + sha(
                        passage.get("id", "") + str(index) + str(entity_id) + str(surface))[:24]
                    entity_rows[mention_id] = {
                        "id": mention_id, "resolved_entity_id": entity_id,
                        "canonical_name": surface, "label": surface, "aliases": [surface] if surface else [],
                        "type": entity_type, "entity_type": entity_type,
                        "candidate_state": "known_entity_mention",
                        "verification_status": "evidence_validated_pending_review",
                        "discovery_methods": ["groq_model_v2"],
                        "identity_resolution_candidates": resolution.get("candidate_ids", []),
                        "ambiguity_status": "resolved_existing_identity",
                        "supporting_source_mentions": [{**evidence, "surface": surface, "role": "entity",
                                                         "entity_index": index}],
                        "evidence": evidence,
                        "standalone_entity_mention": True,
                        "promotion_authorized": False,
                    }
        for index, raw_relation in enumerate(result.get("relationships", [])):
            if not isinstance(raw_relation, dict):
                continue
            relation, predicate, subject_surface, object_surface, direction_rule = _normalise_relation_fields(raw_relation)
            if not predicate:
                continue
            evidence, evidence_valid = _evidence_for_relation(relation, passage)
            negated = bool(relation.get("negated"))
            modality = str(relation.get("modality") or "asserted").casefold()
            assertive = not negated and modality not in non_assertive
            subject_id = object_id = None
            subject_resolution = {"resolution_status": "not_materialized"}
            object_resolution = {"resolution_status": "not_materialized"}
            if evidence_valid and assertive:
                subject_id, subject_resolution = _surface_entity_v2(
                    subject_surface, passage, "subject", relation.get("subject_entity_type"),
                    list(relation.get("subject_identity_candidates") or []) + ([relation.get("subject_identity")] if relation.get("subject_identity") else []),
                    evidence, accepted, candidates, entity_rows)
                object_id, object_resolution = _surface_entity_v2(
                    object_surface, passage, "object", relation.get("object_entity_type"),
                    list(relation.get("object_identity_candidates") or []) + ([relation.get("object_identity")] if relation.get("object_identity") else []),
                    evidence, accepted, candidates, entity_rows)
            ambiguous = any("ambiguous" in str(resolution.get("resolution_status", ""))
                            for resolution in (subject_resolution, object_resolution))
            eligible = bool(evidence_valid and assertive and subject_id and object_id and not ambiguous)
            relation_rows.append({
                "id": "candidate:groq-relationship:" + sha(passage.get("id", "") + str(index) + json.dumps(raw_relation, ensure_ascii=False, sort_keys=True))[:24],
                "subject": subject_id, "predicate": predicate, "object": object_id,
                "source_passage_id": passage.get("id"), "review_status": "pending_review" if eligible else "audit_only",
                "promotion_authorized": False, "assertion_eligible": eligible,
                "verification_status": "model_evidence_validated_pending_review" if evidence_valid else "model_evidence_invalid_pending_review",
                "extraction_method": "groq_model_v2", "evidence_class": "model_extracted_candidate",
                "evidence": evidence,
                "qualifiers": _model_qualifiers(
                    relation, passage, predicate, subject_surface, object_surface,
                    subject_resolution, object_resolution, direction_rule, negated, modality),
                "candidate_reason": (
                    "model_output_requires_independent_review" if eligible else
                    "non_assertive_or_ambiguous_claim" if evidence_valid else
                    "model_evidence_span_not_validated"),
                "semantic_verification_recommendation": "review_required",
            })
        for index, event in enumerate(result.get("events", [])):
            if not isinstance(event, dict):
                continue
            evidence, evidence_valid = _evidence_for_relation(event, passage)
            event_rows.append({
                "id": "event:candidate:groq:" + sha(passage.get("id", "") + str(index) + json.dumps(event, ensure_ascii=False, sort_keys=True))[:24],
                "event_type": event.get("event_type") or event.get("type"),
                "source_passage_id": passage.get("id"), "content": event.get("description") or event.get("evidence_quote"),
                "review_status": "pending_review" if evidence_valid else "audit_only", "promotion_authorized": False,
                "extraction_method": "groq_model_v2", "verification_status": "evidence_validated" if evidence_valid else "evidence_invalid",
                "evidence": evidence,
            })
    entity_values = list(entity_rows.values())
    _validate_model_relationships(relation_rows, entity_values, passages, accepted, candidates)
    return relation_rows, entity_values, event_rows


# The repaired implementation supersedes the legacy materializer while keeping
# its name stable for pipeline and test callers.
_evidence_for_relation = _evidence_for_relation_v2


class SemanticMaterializationContext:
    """Session-scoped registry/materializer context for bounded imports.

    The context loads the accepted and candidate registries exactly once and
    then materializes a whole result batch in one call.  It does not cache
    extracted assertions or bypass any per-record evidence/ontology checks.
    """

    def __init__(self) -> None:
        self.accepted, self.candidates = _registry_maps()
        self.registry_load_count = 1
        self.registry_file_count = 2
        self.materializer_initialization_count = 1
        self.materializer_call_count = 0

    def materialize(self, rows: list[dict], passages: dict[str, dict]) -> tuple[list[dict], list[dict], list[dict]]:
        self.materializer_call_count += 1
        return _materialize_model_candidates_v2(
            rows, passages, registry_maps=(self.accepted, self.candidates))


def materialize_model_candidates(
    rows: list[dict], passages: dict[str, dict], *,
    context: SemanticMaterializationContext | None = None,
) -> tuple[list[dict], list[dict], list[dict]]:
    """Materialize candidates, optionally reusing a session-scoped context."""

    if context is not None:
        return context.materialize(rows, passages)
    return _materialize_model_candidates_v2(rows, passages)


def _priority_items(limit: int, *, model: str | None = None,
                    reasoning_effort: str | None = None, batch_size: int = 1,
                    max_tokens: int = 1600) -> list[dict]:
    passages = {row.get("id"): row for row in _iter_jsonl(ROOT / "corpus" / "passages.jsonl")}
    strict = {row.get("id"): row for row in _iter_jsonl(ROOT / "graph" / "candidates" / "semantic_relationships.jsonl")}
    accepted_ids = {row.get("candidate_id") for row in _iter_jsonl(ROOT / "graph" / "review" / "accepted_relationships.jsonl")}
    ordered = []
    seen = set()
    def add(candidate: dict | None, priority: int):
        if not candidate:
            return
        passage = passages.get(candidate.get("source_passage_id"))
        if not passage or passage.get("id") in seen:
            return
        seen.add(passage.get("id"))
        ordered.append({"passage": passage, "candidate": candidate, "priority": priority})
    for candidate_id in sorted(accepted_ids):
        add(strict.get(candidate_id), 1)
    for candidate in sorted(strict.values(), key=lambda row: row.get("id", "")):
        add(candidate, 2)
    for candidate in _iter_jsonl(ROOT / "graph" / "candidates" / "open_world_relationships.jsonl"):
        add(candidate, 3)
    for candidate in _iter_jsonl(ROOT / "graph" / "candidates" / "events.jsonl"):
        add(candidate, 5)
    return ordered[:max(0, limit)]


def run_semantic_batch(*, max_passages: int = 100, batch_size: int = 4,
                       max_tokens: int = 1600,
                       allow_remote_corpus: bool = False, force: bool = False,
                       model: str | None = None, reasoning_effort: str | None = None,
                       processing_limit: int | None = None) -> dict:
    started = time.perf_counter()
    if processing_limit is not None:
        max_passages = processing_limit
    if max_passages <= 0:
        raise ValueError("max_passages must be positive")
    status = provider_status()
    permission = (
        allow_remote_corpus
        and status.get("remote_processing_authorized", False)
        and status.get("zero_cost_confirmed", False)
        and status.get("max_authorized_inference_usd", 0.0) == 0.0
    )
    items = _priority_items(max_passages, model=model, reasoning_effort=reasoning_effort,
                            batch_size=batch_size, max_tokens=max_tokens)
    provider = GroqProvider(model=model, reasoning_effort=reasoning_effort,
                            batch_size=batch_size, max_tokens=max_tokens)
    rows = provider.extract_batch(items, force=force, remote_authorized=permission)
    passages = {item["passage"]["id"]: item["passage"] for item in items}
    relations, entities, events = materialize_model_candidates(rows, passages)
    # A blocked run must not replace a prior successful checkpoint with empty
    # files.  Successful/structured runs publish the model-candidate layer;
    # blocked status is represented only in the report and checkpoint.
    if permission and provider.available:
        write_jsonl(GROQ_OUTPUT_PATH, rows)
        write_jsonl(GROQ_RELATIONSHIP_PATH, relations)
        write_jsonl(GROQ_ENTITY_PATH, entities)
        write_jsonl(GROQ_EVENT_PATH, events)
    checkpoint = _load_checkpoint()
    report = {
        "version": "groq-semantic-batch-v1", "status": "complete" if permission and provider.available else (
            "blocked_remote_processing_not_authorized" if not permission else "blocked_provider_unavailable"),
        "provider_id": provider.provider_id, "model": provider.model,
        "reasoning_effort": provider.reasoning_effort, "prompt_version": PROMPT_VERSION,
        "requested_passages": max_passages, "selected_passages": len(items),
        "queue_counts": dict(Counter(item.get("queue", "unknown") for item in items)),
        "batch_size": batch_size, "max_tokens": max_tokens,
        "rows": len(rows), "structured_rows": sum(row.get("parse_status") == "structured_json" for row in rows),
        "relationship_candidates": len(relations), "entity_candidates": len(entities), "event_candidates": len(events),
        "accepted_relationships": 0, "provisionally_accepted": 0,
        "review_status": "pending_review_all_model_candidates", "promotion_authorized": False,
        "permission_gate_requested": allow_remote_corpus, "permission_gate_satisfied": permission,
        "zero_cost_gate_satisfied": (
            status.get("zero_cost_confirmed", False)
            and status.get("max_authorized_inference_usd", 0.0) == 0.0
        ),
        "external_transmission": any(row.get("external_transmission") for row in rows),
        "cache_hits": sum(bool(row.get("cache_hit")) for row in rows),
        "request_count": checkpoint.get("request_count", 0), "total_tokens": checkpoint.get("total_tokens", 0),
        "estimated_cost_usd": checkpoint.get("estimated_cost_usd", 0.0),
        "quota_exhausted": checkpoint.get("quota_exhausted", False),
        "outputs": {"extractions": str(GROQ_OUTPUT_PATH.relative_to(ROOT)),
                    "relationships": str(GROQ_RELATIONSHIP_PATH.relative_to(ROOT)),
                    "entities": str(GROQ_ENTITY_PATH.relative_to(ROOT)),
                    "events": str(GROQ_EVENT_PATH.relative_to(ROOT))},
        "runtime_seconds": round(time.perf_counter() - started, 3),
        "limitations": [
            "Model output remains candidate-only and cannot enter accepted assertions without the existing review lifecycle.",
            "Canonical text transmission requires explicit permission gate and inherited credentials.",
            "Remote calls also require explicit zero-cost confirmation because the authorized inference budget is $0.",
            "Estimated cost remains zero because no provider price is assumed; quota headers and token counts are retained.",
        ],
    }
    write_json(GROQ_REPORT_PATH, report)
    return report


def _atomic_write_jsonl(path: Path, rows: list[dict]) -> None:
    """Stage and atomically publish a JSONL artifact after basic validation."""
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError(f"non-object artifact row for {path}")
        serialized.append(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="", delete=False,
                                    dir=path.parent, prefix=path.name + ".stage-") as handle:
        staged = Path(handle.name)
        handle.writelines(serialized)
    try:
        # Re-read the staged file before publication so malformed output cannot
        # replace a previous successful candidate artifact.
        for line in staged.read_text(encoding="utf-8").splitlines():
            if line.strip():
                parsed = json.loads(line)
                if not isinstance(parsed, dict):
                    raise ValueError(f"invalid staged JSONL row for {path}")
        os.replace(staged, path)
    except Exception:
        try:
            staged.unlink()
        except OSError:
            pass
        raise


def _load_jsonl_rows(path: Path) -> list[dict]:
    return list(_iter_jsonl(path)) if path.exists() else []


def _normalize_extraction_row(row: dict) -> dict:
    """Normalize v1 flat, v2 nested and ledger rows into one durable shape.

    The first Groq pilot predated ``task_status`` and stored one flat
    relationship object in ``model_result``.  Treating those rows as failed
    during a later v2 run silently erased the pilot's candidates.  This
    normalizer is deliberately conservative: only a structurally valid
    response becomes completed; missing or malformed results remain retryable.
    """
    source = dict(row or {})
    passage_id = source.get("passage_id")
    if passage_id is None:
        model_result = source.get("model_result") or {}
        if isinstance(model_result, dict):
            passage_id = model_result.get("passage_id")
    passage_id = str(passage_id) if passage_id is not None else None
    raw = source.get("model_result")
    if raw is None and any(key in source for key in ("relationships", "entities", "events")):
        raw = {"passage_id": passage_id,
               "entities": source.get("entities") or [],
               "relationships": source.get("relationships") or [],
               "events": source.get("events") or []}
    if raw is None and _valid_flat_relationship(source):
        raw = source
    if isinstance(raw, dict) and passage_id and not raw.get("passage_id") and not isinstance(raw.get("results"), list):
        raw = {**raw, "passage_id": passage_id}
    submitted = [passage_id] if passage_id else []
    normalization_input = raw
    if isinstance(raw, dict) and all(isinstance(raw.get(key), list)
                                     for key in ("entities", "relationships", "events")):
        normalization_input = {"results": [raw]}
    normalized = normalize_extraction_response(normalization_input, submitted) if raw is not None else {
        "status": "invalid", "parse_status": "invalid_result", "results": [],
        "missing_passage_ids": submitted, "duplicate_passage_ids": [],
        "unexpected_passage_ids": [], "errors": ["missing_results_array"], "original": raw,
    }
    result = next((value for value in normalized.get("results", [])
                   if str(value.get("passage_id")) == str(passage_id)), None)
    existing_status = str(source.get("task_status") or "").strip()
    if existing_status in TASK_STATUSES:
        task_status = existing_status
    elif result is not None and normalized.get("status") == "valid":
        task_status = (
            "completed_nonempty" if any(result.get(key) for key in ("entities", "relationships", "events"))
            else "completed_empty")
    elif str(source.get("status")) == "blocked_quota":
        task_status = "blocked_quota"
    elif str(source.get("status")) in {"request_failed", "failed"}:
        task_status = "failed"
    elif normalized.get("missing_passage_ids"):
        task_status = "missing_result"
    else:
        task_status = "invalid_result"
    parse_status = {
        "completed_nonempty": "structured_json", "completed_empty": "valid_empty",
        "missing_result": "missing_passage_result", "invalid_result": "invalid_result",
        "retry_required": "retry_required", "blocked_quota": "blocked_quota",
        "failed": "request_failed",
    }.get(task_status, source.get("parse_status") or "not_run")
    arrays = result or ({"entities": source.get("entities") or [],
                         "relationships": source.get("relationships") or [],
                         "events": source.get("events") or []}
                        if existing_status in {"completed_nonempty", "completed_empty"}
                        else {"entities": [], "relationships": [], "events": []})
    source_hint = str(source.get("source_format") or "")
    source_format = source_hint if source_hint.startswith("historical") else (
        "historical_flat_v1" if _valid_flat_relationship(raw) else
        ("nested_v2" if result is not None else source_hint or "unparsed"))
    normalized_row = dict(source)
    normalized_row.update({
        "passage_id": passage_id, "task_status": task_status, "parse_status": parse_status,
        "model_result": result or (source.get("model_result") if existing_status in {"completed_nonempty", "completed_empty"} else {}),
        "relationships": arrays.get("relationships", []),
        "entities": arrays.get("entities", []), "events": arrays.get("events", []),
        "normalization_errors": sorted(set((source.get("normalization_errors") or []) +
                                            normalized.get("errors", []))),
        "missing_passage_ids": normalized.get("missing_passage_ids", []),
        "duplicate_passage_ids": normalized.get("duplicate_passage_ids", []),
        "unexpected_passage_ids": normalized.get("unexpected_passage_ids", []),
        "source_format": source_format,
        "historical_normalized": bool(source.get("historical_normalized")) or
        source_format.startswith("historical") or not bool(source.get("task_status")),
    })
    if passage_id and not normalized_row.get("id"):
        normalized_row["id"] = "groq-extraction:" + sha(
            passage_id + str(normalized_row.get("source_text_sha256") or "") +
            str(normalized_row.get("model") or DEFAULT_MODEL) +
            str(normalized_row.get("prompt_version") or "groq-oss-semantic-v1"))[:24]
    if not normalized_row.get("provider_id"):
        normalized_row["provider_id"] = "groq_openai_compatible_oss120b_v1" if source_format == "historical_flat_v1" else "groq_openai_compatible_oss120b_v2"
    if not normalized_row.get("prompt_version"):
        normalized_row["prompt_version"] = "groq-oss-semantic-v1" if source_format == "historical_flat_v1" else PROMPT_VERSION
    normalized_row.setdefault("review_status", "pending_review")
    normalized_row.setdefault("promotion_authorized", False)
    return normalized_row


def _historical_cache_rows(passages: dict[str, dict]) -> list[dict]:
    """Recover canonical parsed cache results not copied into the v2 ledger."""
    recovered: list[dict] = []
    for cache_path in sorted(GROQ_RESPONSE_ROOT.glob("*.json")):
        try:
            record = json.loads(cache_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if record.get("status") != "request_complete":
            continue
        parsed = record.get("parsed")
        rows = _results_from_json(parsed)
        if not rows and _valid_flat_relationship(parsed):
            rows = [parsed]
        for result in rows:
            if not isinstance(result, dict):
                continue
            passage_id = result.get("passage_id")
            passage = passages.get(passage_id)
            if not passage or str(passage_id).startswith("synthetic-"):
                continue
            cache_prompt = record.get("prompt_version")
            cache_format = "historical_cache_v1" if not cache_prompt or str(cache_prompt).endswith("-v1") else "cache_v2"
            recovered.append({
                "id": "groq-cache-extraction:" + sha(str(cache_path) + str(passage_id))[:24],
                "provider_id": record.get("provider_id") or "groq_openai_compatible_oss120b_v1",
                "model": record.get("model") or DEFAULT_MODEL,
                "prompt_version": record.get("prompt_version") or "groq-oss-semantic-v1",
                "schema_version": record.get("schema_version") or SCHEMA_VERSION,
                "passage_id": passage_id, "source_text_sha256": passage.get("text_sha256"),
                "status": "request_complete", "model_result": result,
                "raw_response_sha256": sha(record.get("raw_response", "")) if record.get("raw_response") else None,
                "usage": record.get("usage") or {}, "headers": record.get("headers") or {},
                "response_id": record.get("response_id"), "cache_key": record.get("cache_key"),
                "external_transmission": True, "source_format": cache_format,
                "historical_cache_path": str(cache_path.relative_to(ROOT)),
            })
    return recovered


def _merge_extraction_rows(previous: list[dict], current: list[dict]) -> list[dict]:
    """Merge normalized rows without allowing a later v2 run to erase v1."""
    merged = {}
    for row in previous:
        normalized = _normalize_extraction_row(row)
        if normalized.get("passage_id"):
            merged[str(normalized["passage_id"])] = normalized
    successful = {"completed_nonempty", "completed_empty"}
    for row in current:
        normalized = _normalize_extraction_row(row)
        key = str(normalized.get("passage_id"))
        if key == "None":
            continue
        old = merged.get(key)
        if normalized.get("task_status") == "completed_nonempty":
            merged[key] = normalized
        elif normalized.get("task_status") == "completed_empty":
            if old is None or old.get("task_status") != "completed_nonempty":
                merged[key] = normalized
        elif old is None or old.get("task_status") not in successful:
            merged[key] = normalized
    return [merged[key] for key in sorted(merged)]


def _candidate_evidence_key(row: dict) -> str:
    evidence = row.get("evidence") or {}
    qualifiers = row.get("qualifiers") or {}
    payload = {
        "source_passage_id": row.get("source_passage_id"),
        "text_sha256": evidence.get("text_sha256"),
        "span": evidence.get("span"), "quote": evidence.get("quote"),
        "subject": row.get("subject") or qualifiers.get("subject_surface"),
        "predicate": row.get("predicate"),
        "object": row.get("object") or qualifiers.get("object_surface"),
        "event_type": row.get("event_type"),
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def _merge_candidate_rows(previous: list[dict], current: list[dict]) -> tuple[list[dict], int]:
    """Evidence-level deduplicate while retaining support provenance."""
    merged: list[dict] = []
    by_key: dict[str, dict] = {}
    duplicate_count = 0
    for source_name, rows in (("existing", previous), ("reconciled", current)):
        for row in rows:
            if not isinstance(row, dict):
                continue
            candidate = dict(row)
            key = _candidate_evidence_key(candidate)
            if key in by_key:
                target = by_key[key]
                provenance = {
                    "source": source_name, "id": candidate.get("id"),
                    "extraction_method": candidate.get("extraction_method"),
                    "source_passage_id": candidate.get("source_passage_id"),
                }
                supports = target.setdefault("supporting_extractions", [])
                if candidate.get("id") == target.get("id") or provenance in supports:
                    continue
                duplicate_count += 1
                target["duplicate_support_count"] = int(target.get("duplicate_support_count", 0)) + 1
                if provenance not in supports:
                    supports.append(provenance)
                continue
            candidate.setdefault("duplicate_support_count", 0)
            candidate.setdefault("supporting_extractions", [])
            by_key[key] = candidate
            merged.append(candidate)
    return merged, duplicate_count


def _annotate_candidate_sources(collections: tuple[list[dict], ...], rows: list[dict]) -> None:
    """Attach the exact normalized extraction row that supplied each candidate."""
    by_passage = {str(row.get("passage_id")): row for row in rows if row.get("passage_id")}
    for collection in collections:
        for candidate in collection:
            passage_id = candidate.get("source_passage_id")
            source = by_passage.get(str(passage_id))
            if not source:
                continue
            candidate["source_provider_id"] = source.get("provider_id")
            candidate["source_prompt_version"] = source.get("prompt_version")
            candidate["source_extraction_id"] = source.get("id")
            candidate["reconciliation_method"] = "common_extraction_normalizer"
            if str(source.get("source_format", "")).startswith("historical"):
                candidate["extraction_method"] = "groq_model_v1_reconciled"
            else:
                candidate["extraction_method"] = "groq_model_v2"


def _priority_items_v2(limit: int, provider: _RepairedGroqProvider, *, force: bool = False) -> list[dict]:
    passages = {row.get("id"): row for row in _iter_jsonl(ROOT / "corpus" / "passages.jsonl")}
    strict = {row.get("id"): row for row in _iter_jsonl(ROOT / "graph" / "candidates" / "semantic_relationships.jsonl")}
    accepted_ids = {row.get("candidate_id") for row in _iter_jsonl(ROOT / "graph" / "review" / "accepted_relationships.jsonl")}
    task_rows = provider._task_rows()
    # Migrate completed historical extraction rows into the duplicate guard.
    # The owner pilot used provider v1 before the v2 task ledger existed; its
    # eight structured rows must not be sent again merely because the provider
    # implementation version changed.  Missing/invalid rows remain retryable.
    historical_rows = {
        (str(row.get("passage_id")), str(row.get("source_text_sha256"))): row
        for row in _merge_extraction_rows(
            _load_jsonl_rows(GROQ_OUTPUT_PATH), _historical_cache_rows(passages))
        if row.get("passage_id")
    }
    ordered: list[dict] = []
    seen: set[str] = set()

    def add(candidate: dict | None, priority: int, queue_name: str) -> None:
        candidate = candidate or {}
        passage_id = candidate.get("source_passage_id")
        passage = passages.get(passage_id) if passage_id else None
        if not passage:
            return
        if passage_id in seen:
            return
        item = {"passage": passage, "candidate": candidate, "priority": priority, "queue": queue_name}
        if not force and task_rows.get(provider._task_key(item), {}).get("status") in {"completed_nonempty", "completed_empty"}:
            seen.add(passage_id)
            return
        historical = historical_rows.get((str(passage_id), str(passage.get("text_sha256"))))
        if (not force and historical and historical.get("status") == "request_complete"
                and historical.get("parse_status") in {"structured_json", "valid_empty"}):
            seen.add(passage_id)
            return
        seen.add(passage_id)
        ordered.append(item)

    for candidate_id in sorted(accepted_ids):
        add(strict.get(candidate_id), 1, "existing_relationship_adjudication")
    for candidate in sorted(strict.values(), key=lambda row: row.get("id", "")):
        add(candidate, 2, "existing_relationship_adjudication")
    for candidate in _iter_jsonl(ROOT / "graph" / "candidates" / "open_world_relationships.jsonl"):
        add(candidate, 3, "open_world_relationship_extraction")
    for candidate in _iter_jsonl(ROOT / "graph" / "candidates" / "events.jsonl"):
        add(candidate, 4, "event_extraction")
    # Open-world coverage: deterministic seeds are a prioritization hint, not a
    # prerequisite.  Every remaining canonical passage can be selected.  Keep
    # deterministic queue labels so later runs can target unknown identities,
    # events, concepts or general coverage independently.
    for passage in sorted(passages.values(), key=lambda row: row.get("id", "")):
        text = str(passage.get("content", ""))
        if re.search(r"\b(?:means|defined as|definition|known as|philosophical|absolute truth|concept)\b", text, re.I):
            queue_name, priority = "philosophical_theological_concept_extraction", 5
        elif re.search(r"\b(?:battle|married|marriage|killed|boon|curse|vow|pastime|appeared|disappeared)\b", text, re.I):
            queue_name, priority = "event_extraction", 5
        elif re.search(r"\b[A-Z][A-Za-z\u0100-\u024f]+(?:\s+[A-Z][A-Za-z\u0100-\u024f]+)+\b", text):
            queue_name, priority = "unknown_identity_discovery", 5
        else:
            queue_name, priority = "remaining_corpus_coverage", 6
        item = {"passage": passage, "candidate": {}, "priority": priority, "queue": queue_name}
        if passage.get("id") in seen:
            continue
        if not force and task_rows.get(provider._task_key(item), {}).get("status") in {"completed_nonempty", "completed_empty"}:
            seen.add(passage.get("id"))
            continue
        historical = historical_rows.get((str(passage.get("id")), str(passage.get("text_sha256"))))
        if (not force and historical and historical.get("status") == "request_complete"
                and historical.get("parse_status") in {"structured_json", "valid_empty"}):
            seen.add(passage.get("id"))
            continue
        seen.add(passage.get("id"))
        ordered.append(item)
    ordered.sort(key=lambda row: (row.get("priority", 99), row.get("passage", {}).get("id", "")))
    return ordered[:max(0, limit)]


def _run_semantic_batch_v2(*, max_passages: int = 100, batch_size: int = 1,
                           max_tokens: int = 1600, allow_remote_corpus: bool = False,
                           force: bool = False, model: str | None = None,
                           reasoning_effort: str | None = None,
                           zero_cost_confirmed: bool | None = None) -> dict:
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
        allow_remote_corpus and status.get("remote_processing_authorized", False)
        and zero_cost_gate
    )
    provider = GroqProvider(model=model, reasoning_effort=reasoning_effort,
                            batch_size=batch_size, max_tokens=max_tokens)
    items = _priority_items_v2(max_passages, provider, force=force)
    rows = provider.extract_batch(items, force=force, remote_authorized=permission)
    passages = {row.get("id"): row for row in _iter_jsonl(ROOT / "corpus" / "passages.jsonl")}
    previous_rows = _merge_extraction_rows(
        _load_jsonl_rows(GROQ_OUTPUT_PATH), _historical_cache_rows(passages))
    merged_rows = _merge_extraction_rows(previous_rows, rows) if permission and provider.available else previous_rows
    successful_rows = [row for row in merged_rows if row.get("task_status") in {"completed_nonempty", "completed_empty"}]
    relations, entities, events = materialize_model_candidates(successful_rows, passages)
    existing_relations = _load_jsonl_rows(GROQ_RELATIONSHIP_PATH)
    existing_entities = _load_jsonl_rows(GROQ_ENTITY_PATH)
    existing_events = _load_jsonl_rows(GROQ_EVENT_PATH)
    relations, relation_duplicates = _merge_candidate_rows(existing_relations, relations)
    entities, entity_duplicates = _merge_candidate_rows(existing_entities, entities)
    events, event_duplicates = _merge_candidate_rows(existing_events, events)
    _annotate_candidate_sources((relations, entities, events), successful_rows)
    new_successes = sum(row.get("task_status") in {"completed_nonempty", "completed_empty"} for row in rows)
    raw_relationship_proposals = sum(len(row.get("relationships") or []) for row in successful_rows)
    recovered_cache_rows = sum(1 for row in previous_rows if row.get("source_format") == "historical_flat_v1")
    if permission and provider.available and (new_successes or recovered_cache_rows):
        _atomic_write_jsonl(GROQ_OUTPUT_PATH, merged_rows)
        _atomic_write_jsonl(GROQ_RELATIONSHIP_PATH, relations)
        _atomic_write_jsonl(GROQ_ENTITY_PATH, entities)
        _atomic_write_jsonl(GROQ_EVENT_PATH, events)
    checkpoint = _load_checkpoint()
    task_status_counts = dict(Counter(row.get("task_status", "unknown") for row in rows))
    run_usage = checkpoint.get("current_run", {})
    complete = bool(permission and provider.available and rows and not any(
        key in task_status_counts for key in {"missing_result", "invalid_result", "retry_required", "blocked_quota", "failed"}))
    if not permission:
        run_status = "blocked_remote_processing_not_authorized"
    elif not provider.available:
        run_status = "blocked_provider_unavailable"
    elif not rows:
        run_status = "no_unprocessed_tasks"
    elif complete:
        run_status = "complete"
    else:
        run_status = "partial"
    report = {
        "version": "groq-semantic-batch-v2", "status": run_status,
        "provider_id": provider.provider_id, "base_url": provider.base_url,
        "model": provider.model, "model_revision": provider.model_revision,
        "reasoning_effort": provider.reasoning_effort, "prompt_version": PROMPT_VERSION,
        "schema_version": SCHEMA_VERSION, "schema_sha256": _schema_fingerprint(),
        "requested_passages": max_passages, "selected_passages": len(items),
        "batch_size": batch_size, "max_tokens": max_tokens, "rows": len(rows),
        "queue_counts": dict(Counter(item.get("queue", "unknown") for item in items)),
        "open_world_queue_enabled": True,
        "task_status_counts": task_status_counts,
        "structured_rows": sum(row.get("parse_status") == "structured_json" for row in rows),
        "valid_empty_rows": sum(row.get("parse_status") == "valid_empty" for row in rows),
        "relationship_candidates": len(relations), "entity_candidates": len(entities), "event_candidates": len(events),
        "raw_relationship_proposals": raw_relationship_proposals,
        "historical_rows_recovered": recovered_cache_rows,
        "candidate_deduplication": {"relationships": relation_duplicates,
                                     "entities": entity_duplicates, "events": event_duplicates},
        "new_successful_tasks": new_successes, "cumulative_extraction_rows": len(merged_rows),
        "accepted_relationships": 0, "provisionally_accepted": 0,
        "review_status": "pending_review_all_model_candidates", "promotion_authorized": False,
        "permission_gate_requested": allow_remote_corpus, "permission_gate_satisfied": permission,
        "zero_cost_gate_satisfied": zero_cost_gate,
        "zero_cost_confirmation_argument": zero_cost_confirmed,
        "external_transmission": any(row.get("external_transmission") for row in rows),
        "cache_hits": sum(bool(row.get("cache_hit")) for row in rows),
        "current_run_usage": run_usage, "lifetime_usage": {key: checkpoint.get(key) for key in (
            "request_count", "input_tokens", "output_tokens", "total_tokens", "cache_hit_count")},
        "cost_status": checkpoint.get("cost_status", "unverified_zero_authorized_budget"),
        "authorized_budget_usd": status.get("max_authorized_inference_usd", 0.0),
        "quota_exhausted": checkpoint.get("quota_exhausted", False),
        "quota_reset_at": checkpoint.get("quota_reset_at"),
        "outputs": {"extractions": str(GROQ_OUTPUT_PATH.relative_to(ROOT)),
                    "relationships": str(GROQ_RELATIONSHIP_PATH.relative_to(ROOT)),
                    "entities": str(GROQ_ENTITY_PATH.relative_to(ROOT)),
                    "events": str(GROQ_EVENT_PATH.relative_to(ROOT)),
                    "task_ledger": str(GROQ_TASK_LEDGER_PATH.relative_to(ROOT))},
        "runtime_seconds": round(time.perf_counter() - started, 3),
        "limitations": [
            "Model output remains candidate-only and cannot enter accepted assertions without the existing review lifecycle.",
            "Canonical text transmission requires explicit permission gate and inherited credentials.",
            "Cost is not independently verified; only the explicit zero-authorized-budget gate and provider usage are recorded.",
        ],
    }
    write_json(GROQ_REPORT_PATH, report)
    return report


# All pipeline callers use the repaired cumulative implementation.
run_semantic_batch = _run_semantic_batch_v2


def replay_historical() -> dict:
    """Replay historical Groq records without making any provider requests."""
    extraction_rows = _load_jsonl_rows(GROQ_OUTPUT_PATH)
    submitted_ids = [str(row.get("passage_id")) for row in extraction_rows if row.get("passage_id")]
    flat_results: list[dict] = []
    source_rows = []
    for row in extraction_rows:
        model_result = row.get("model_result") or {}
        if isinstance(model_result, dict) and _valid_flat_relationship(model_result):
            flat_results.append(dict(model_result))
        elif isinstance(model_result, dict) and isinstance(model_result.get("results"), list):
            flat_results.extend(model_result["results"])
        source_rows.append({"passage_id": row.get("passage_id"), "parse_status": row.get("parse_status"),
                           "source_text_sha256": row.get("source_text_sha256")})
    normalized = normalize_extraction_response({"results": flat_results}, submitted_ids)
    passages = {row.get("id"): row for row in _iter_jsonl(ROOT / "corpus" / "passages.jsonl")}
    proposals = []
    for result in normalized.get("results", []):
        passage = passages.get(result.get("passage_id"))
        for index, relation in enumerate(result.get("relationships", [])):
            evidence, evidence_valid = _evidence_for_relation(relation, passage or {})
            reasons = []
            if not passage:
                disposition = "rejected"
                reasons.append("passage_not_found")
            elif not evidence_valid:
                disposition = "rejected"
                reasons.append(evidence.get("evidence_status", "evidence_invalid"))
            elif relation.get("negated") or str(relation.get("modality", "factual")).casefold() in {"hypothetical", "conditional", "speculative", "negated"}:
                disposition = "rejected"
                reasons.append("non_assertive_claim")
            elif not relation.get("subject_identity") or not relation.get("object_identity"):
                disposition = "requires_contextual_review"
                reasons.append("model_identity_unresolved")
            else:
                disposition = "retained"
                reasons.append("evidence_span_and_source_hash_validated_candidate_only")
            proposals.append({
                "id": "replay:groq:" + sha(str(result.get("passage_id")) + str(index) + json.dumps(relation, ensure_ascii=False, sort_keys=True))[:24],
                "passage_id": result.get("passage_id"), "predicate": relation.get("predicate"),
                "subject_surface": relation.get("subject_surface"), "object_surface": relation.get("object_surface"),
                "subject_identity": relation.get("subject_identity"), "object_identity": relation.get("object_identity"),
                "evidence": evidence, "disposition": disposition, "reasons": reasons,
                "semantic_review_required": disposition == "retained",
                "source_row_status": next((row.get("parse_status") for row in source_rows if row.get("passage_id") == result.get("passage_id")), None),
            })
    report = {
        "version": "groq-historical-replay-v1", "status": "offline_replay_complete",
        "api_requests": 0, "source_artifact": str(GROQ_OUTPUT_PATH.relative_to(ROOT)),
        "submitted_passages": len(submitted_ids), "normalized_results": len(normalized.get("results", [])),
        "missing_passage_ids": normalized.get("missing_passage_ids", []),
        "normalization_errors": normalized.get("errors", []),
        "proposal_count": len(proposals),
        "disposition_counts": dict(Counter(row["disposition"] for row in proposals)),
        "proposals": proposals,
        "limitations": [
            "Replay validates response normalization and source evidence only; retained rows remain model candidates.",
            "No historical proposal is promoted into accepted graph assertions.",
        ],
    }
    _atomic_write_jsonl(GROQ_REPLAY_OUTPUT_PATH, proposals)
    write_json(GROQ_REPLAY_REPORT_PATH, report)
    return report


def reconcile_live_extractions() -> dict:
    """Reconcile all local provider artifacts without making another API call.

    Historical v1 flat rows and current v2 nested rows pass through the same
    normalizer.  Existing candidate artifacts are merged at evidence level,
    never replaced by an incomplete reconstruction.
    """
    started = time.perf_counter()
    passages = {row.get("id"): row for row in _iter_jsonl(ROOT / "corpus" / "passages.jsonl")}
    source_rows = _merge_extraction_rows(
        _load_jsonl_rows(GROQ_OUTPUT_PATH), _historical_cache_rows(passages))
    normalized_rows = [_normalize_extraction_row(row) for row in source_rows]
    successful_rows = [row for row in normalized_rows
                       if row.get("task_status") in {"completed_nonempty", "completed_empty"}]
    relations_new, entities_new, events_new = materialize_model_candidates(successful_rows, passages)
    relations, relation_duplicates = _merge_candidate_rows(
        _load_jsonl_rows(GROQ_RELATIONSHIP_PATH), relations_new)
    entities, entity_duplicates = _merge_candidate_rows(
        _load_jsonl_rows(GROQ_ENTITY_PATH), entities_new)
    events, event_duplicates = _merge_candidate_rows(
        _load_jsonl_rows(GROQ_EVENT_PATH), events_new)
    _annotate_candidate_sources((relations, entities, events), successful_rows)
    _atomic_write_jsonl(GROQ_OUTPUT_PATH, normalized_rows)
    _atomic_write_jsonl(GROQ_RELATIONSHIP_PATH, relations)
    _atomic_write_jsonl(GROQ_ENTITY_PATH, entities)
    _atomic_write_jsonl(GROQ_EVENT_PATH, events)
    evidence_valid = sum(bool((row.get("evidence_validation") or {}).get("valid")) for row in relations)
    structurally_valid = sum(bool((row.get("ontology_validation") or {}).get("valid")) for row in relations)
    status_counts = Counter(row.get("task_status", "unknown") for row in normalized_rows)
    raw_relationship_proposals = sum(len(row.get("relationships") or []) for row in successful_rows)
    historical_rows = [row for row in normalized_rows
                       if str(row.get("source_format", "")).startswith("historical")]
    incomplete_rows = [row for row in normalized_rows
                       if row.get("task_status") not in {"completed_nonempty", "completed_empty"}]
    report = {
        "version": "groq-live-pilot-reconciliation-v2",
        "status": "offline_reconciliation_complete",
        "api_requests": 0,
        "source_artifact": str(GROQ_OUTPUT_PATH.relative_to(ROOT)),
        "source_rows": len(source_rows),
        "normalized_rows": len(normalized_rows), "successful_rows": len(successful_rows),
        "task_status_counts": dict(status_counts),
        "missing_passage_rows": status_counts.get("missing_result", 0),
        "missing_passage_ids": sorted({str(row.get("passage_id")) for row in incomplete_rows
                                        if row.get("task_status") == "missing_result"}),
        "incomplete_rows": len(incomplete_rows),
        "relationship_candidates": len(relations),
        "entity_candidates": len(entities),
        "event_candidates": len(events),
        "raw_relationship_proposals": raw_relationship_proposals,
        "historical_rows_recovered": len(historical_rows),
        "candidate_deduplication": {"relationships": relation_duplicates,
                                     "entities": entity_duplicates, "events": event_duplicates},
        "evidence_valid_relationship_candidates": evidence_valid,
        "structurally_valid_relationship_candidates": structurally_valid,
        "source_provider_versions": sorted({str(row.get("provider_id")) for row in normalized_rows if row.get("provider_id")}),
        "source_prompt_versions": sorted({str(row.get("prompt_version")) for row in normalized_rows if row.get("prompt_version")}),
        "source_formats": dict(Counter(str(row.get("source_format")) for row in normalized_rows)),
        "historical_usage": _load_checkpoint(),
        "external_transmission": any(bool(row.get("external_transmission")) for row in source_rows),
        "promotion_authorized": False,
        "candidate_only": True,
        "outputs": {
            "relationships": str(GROQ_RELATIONSHIP_PATH.relative_to(ROOT)),
            "entities": str(GROQ_ENTITY_PATH.relative_to(ROOT)),
            "events": str(GROQ_EVENT_PATH.relative_to(ROOT)),
        },
        "limitations": [
            "This pass performs only local normalization, evidence validation and candidate reconciliation; it does not repeat inference.",
            "Incomplete, blocked and failed tasks remain outside the materialized candidate set and are retryable.",
            "All reconciled outputs remain pending review and are not accepted assertions.",
        ],
        "runtime_seconds": round(time.perf_counter() - started, 3),
    }
    write_json(GROQ_RECONCILIATION_REPORT_PATH, report)
    return report


SYNTHETIC_CASES = [
    {"id": "synthetic-1", "content": "Brahma is the father of Narada.", "expected": [("PARENT_OF", "Brahma", "Narada")]},
    {"id": "synthetic-2", "content": "Narada spoke to Vyasa, the son of Parashara.", "expected": [("PARENT_OF", "Parashara", "Vyasa")]},
    {"id": "synthetic-3", "content": "Ravana was a devotee of Lord Siva.", "expected": [("DEVOTEE_OF", "Ravana", "Lord Siva")]},
    {"id": "synthetic-4", "content": "X was not a devotee of Y.", "expected": []},
    {"id": "synthetic-5", "content": "If Arjuna were the teacher of Karna, this would be hypothetical.", "expected": []},
    {"id": "synthetic-6", "content": "Brahma instructed Narada in transcendental knowledge.", "expected": [("INSTRUCTS", "Brahma", "Narada")]},
]


def run_benchmark(*, execute: bool = False, model: str | None = None,
                  reasoning_effort: str | None = None) -> dict:
    """Write a bounded benchmark plan without silently spending quota.

    The owner-provided six-case benchmark is recorded as prior evidence.  A
    live run is opt-in and uses synthetic text only; held-out metrics are
    computed from the separate last two cases when execution is enabled.
    """
    status = provider_status()
    configurations = [
        {"model": model or DEFAULT_MODEL, "reasoning_effort": reasoning_effort or "low", "batch_size": 1},
        {"model": model or DEFAULT_MODEL, "reasoning_effort": "medium", "batch_size": 1},
        {"model": model or DEFAULT_MODEL, "reasoning_effort": reasoning_effort or "low", "batch_size": 4},
        {"model": "openai/gpt-oss-20b", "reasoning_effort": reasoning_effort or "low", "batch_size": 1},
    ]
    zero_cost_ready = (
        status.get("api_key_present", False)
        and status.get("zero_cost_confirmed", False)
        and status.get("max_authorized_inference_usd", 0.0) == 0.0
    )
    benchmark_status = "planned_no_live_requests" if not execute else (
        "blocked_credentials_not_inherited" if not status.get("api_key_present", False)
        else "blocked_zero_cost_confirmation_missing" if not zero_cost_ready
        else "ready_for_live_synthetic_benchmark"
    )
    report = {
        "version": "groq-benchmark-v1", "status": benchmark_status,
        "synthetic_cases": len(SYNTHETIC_CASES), "development_case_ids": [row["id"] for row in SYNTHETIC_CASES[:4]],
        "held_out_case_ids": [row["id"] for row in SYNTHETIC_CASES[4:]],
        "configurations": configurations, "live_requests": 0,
        "owner_reported_prior_benchmark": {"valid_structured_json": 6, "cases": 6, "correct_outcomes": 5,
                                            "emitted_relationships_correct": 3, "expected_relationships_discovered": 3,
                                            "expected_relationships": 4, "false_positive_relationships": 0,
                                            "total_tokens": 2189,
                                            "missed_case": "Narada spoke to Vyasa, the son of Parashara."},
        "precision": None, "recall": None, "tokens_per_correct_relationship": None,
        "external_transmission": False, "promotion_authorized": False,
        "zero_cost_gate_satisfied": zero_cost_ready,
        "status_detail": status,
        "limitations": [
            "The supplied benchmark is owner-reported prior evidence, not independently rerun in this process.",
            "GPT-OSS-20B has no separate live benchmark result yet.",
            "A live benchmark is opt-in and synthetic-only; it never sends canonical text.",
        ],
    }
    if execute and zero_cost_ready:
        synthetic_items = [{
            "passage": {"id": case["id"], "content": case["content"],
                        "text_sha256": sha(case["content"]), "section_type": "synthetic",
                        "url": None},
            "candidate": {"id": "synthetic-candidate:" + case["id"],
                          "predicate": None, "qualifiers": {}, "evidence": {}}
        } for case in SYNTHETIC_CASES]
        results = []
        for config in configurations:
            provider = GroqProvider(model=config["model"], reasoning_effort=config["reasoning_effort"],
                                    batch_size=config["batch_size"])
            rows = provider.extract_batch(synthetic_items, remote_authorized=True)
            expected = {(case["id"], predicate, subject.casefold(), object_.casefold())
                        for case in SYNTHETIC_CASES for predicate, subject, object_ in case["expected"]}
            emitted = set()
            false_positive = 0
            non_assertive_false_positive = 0
            structured = 0
            evidence_valid = 0
            for row in rows:
                if row.get("parse_status") == "structured_json":
                    structured += 1
                passage_id = row.get("passage_id")
                for relation in row.get("relationships") or []:
                    predicate_name, subject, object_, _ = _normalise_predicate(
                        relation.get("predicate"), relation.get("subject_surface"), relation.get("object_surface"))
                    if relation.get("negated") or str(relation.get("modality", "asserted")).casefold() in {"hypothetical", "conditional", "speculative"}:
                        non_assertive_false_positive += 1
                        continue
                    key = (passage_id, predicate_name, str(subject or "").casefold(), str(object_ or "").casefold())
                    emitted.add(key)
                    if key not in expected:
                        false_positive += 1
                    evidence_valid += int(_evidence_for_relation(relation, next(
                        item["passage"] for item in synthetic_items if item["passage"]["id"] == passage_id))[1])
            tp = len(emitted & expected)
            run_usage = dict(provider.checkpoint.get("current_run", {}))
            correct_tokens = int(run_usage.get("total_tokens", 0) or 0)
            results.append({
                "configuration": config, "status": "complete" if provider.available else "blocked_provider_unavailable",
                "structured_outputs": structured, "true_positive_relationships": tp,
                "valid_empty_outputs": sum(row.get("parse_status") == "valid_empty" for row in rows),
                "expected_relationships": len(expected), "false_positive_relationships": false_positive + non_assertive_false_positive,
                "non_assertive_false_positive_relationships": non_assertive_false_positive,
                "relationships_emitted": len(emitted), "evidence_valid_relationships": evidence_valid,
                "usage": run_usage,
                "tokens_per_correct_relationship": (correct_tokens / tp) if tp else None,
                "external_transmission": bool(provider.available),
            })
        report["status"] = "live_synthetic_benchmark_complete"
        report["live_requests"] = sum(result.get("usage", {}).get("request_attempts", 0) for result in results)
        report["results"] = results
        report["external_transmission"] = any(result.get("external_transmission") for result in results)
    write_json(GROQ_BENCHMARK_PATH, report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["status", "benchmark", "semantic", "replay", "reconcile"])
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--allow-remote-corpus", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--max-passages", type=int, default=100)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--max-tokens", type=int, default=1600)
    parser.add_argument("--model")
    parser.add_argument("--reasoning-effort")
    args = parser.parse_args()
    if args.command == "status":
        result = provider_status()
    elif args.command == "benchmark":
        result = run_benchmark(execute=args.execute, model=args.model, reasoning_effort=args.reasoning_effort)
    elif args.command == "replay":
        result = replay_historical()
    elif args.command == "reconcile":
        result = reconcile_live_extractions()
    else:
        result = run_semantic_batch(max_passages=args.max_passages, batch_size=args.batch_size,
                                    max_tokens=args.max_tokens,
                                    allow_remote_corpus=args.allow_remote_corpus, force=args.force,
                                    model=args.model, reasoning_effort=args.reasoning_effort)
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
