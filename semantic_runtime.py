"""Shared runtime primitives for the terminal semantic extraction runner.

This module deliberately contains no ledger, corpus, or graph writer.  It only
prepares immutable source windows, schedules bounded requests, adapts providers,
and records enough metadata for the runner to resume safely.  ``semantic_runner``
remains the sole owner of task claims and candidate persistence.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Any, Callable, Iterable, Mapping, Sequence
import urllib.error
import urllib.request


ROOT = Path(__file__).resolve().parent
FIELDS = (
    "entities", "relationships", "events", "teachings", "references",
    "causal_claims", "cross_text_links", "unresolved_relationships",
)


# This text is part of the versioned extraction contract.  It is supplied to
# the serializer (so its bytes are included in compression metrics) and to the
# provider prompt (so a provider never has to infer the response shape from
# surrounding code).  Keep the contract deliberately explicit: empty arrays
# are valid, omitted arrays are not.
EXTRACTION_INSTRUCTIONS = (
    "You are the Vedabase semantic extraction engine. Read every target passage "
    "using its complete target text and the supplied shared_context references. "
    "Return ONLY one JSON object matching the supplied JSON Schema; do not return "
    "Markdown, code fences, explanations, or a second object. The top-level object "
    "must contain a results array with exactly one result for every target. Each "
    "result must contain task_id, passage_id, source_hash, candidate_only=true, and "
    "an extraction object. The extraction object must contain all eight arrays, even "
    "when an array is empty: entities, relationships, events, teachings, references, "
    "causal_claims, cross_text_links, unresolved_relationships. Never omit an array. "
    "Use only claims supported by the target or its context; do not invent facts, "
    "resolve an unknown identity by guessing, or promote a candidate. Every emitted "
    "item requires an exact evidence quote and [start,end] character offsets into "
    "the target text, plus the target source_hash. Evidence from context-only text "
    "must not be attributed to the target. Echo every task_id, passage_id, and "
    "source_hash exactly. Preserve speaker, listener, attribution, reported speech, "
    "explicit-versus-inferred status, and competing theological interpretations when "
    "the source supports them. Follow the ontology vocabulary supplied in the request."
)


def canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256(value: str | bytes) -> str:
    if isinstance(value, str):
        value = value.encode("utf-8")
    return hashlib.sha256(value).hexdigest()


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _resident_memory_mb() -> float | None:
    try:
        import psutil  # type: ignore
        return round(psutil.Process().memory_info().rss / (1024 * 1024), 3)
    except Exception:
        return None


def _ontology_fingerprint() -> str:
    path = ROOT / "ontology.json"
    return file_sha256(path) if path.exists() else "missing"


@dataclass(frozen=True)
class ExtractionConfig:
    """All inputs that can change model output or request scheduling."""

    provider: str = "codex"
    model: str = "codex-cli-default"
    model_revision: str = ""
    reasoning_effort: str = "low"
    prompt_version: str = "semantic-runner-p0p1-v1"
    schema_version: str = "phase6-semantic-extraction-v2"
    extraction_rule_version: str = "phase6-contextual-rules-v2"
    ontology_version: str = ""
    context_policy: str = "chapter_aware_shared_v1"
    context_window: int = 32768
    max_input_tokens: int = 24000
    max_output_tokens: int = 1800
    max_batch_size: int = 10
    estimator: str = "conservative_chars_per_four"

    def __post_init__(self) -> None:
        if not self.ontology_version:
            object.__setattr__(self, "ontology_version", _ontology_fingerprint())

    @classmethod
    def from_environment(cls, provider: str, model: str | None = None, **overrides: Any) -> "ExtractionConfig":
        provider = str(provider).lower().replace("-", "_")
        defaults = {
            "codex": ("codex-cli-default", 32768),
            "groq": (os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b"), 32768),
            "openai": (os.environ.get("KG_LLM_MODEL", "gpt-4o-mini"), 32768),
            "openai_compatible": (os.environ.get("KG_LLM_MODEL", "configured-model"), 32768),
            "local": (os.environ.get("LOCAL_LLM_MODEL", "qwen3:4b"), 8192),
        }
        default_model, default_window = defaults.get(provider, ("configured-model", 16384))
        values: dict[str, Any] = {
            "provider": provider,
            "model": model or default_model,
            "model_revision": os.environ.get("KG_LLM_MODEL_REVISION", ""),
            "reasoning_effort": os.environ.get("KG_LLM_REASONING_EFFORT", os.environ.get("GROQ_REASONING_EFFORT", "low")),
            "context_window": int(os.environ.get("KG_LLM_CONTEXT_WINDOW", default_window)),
            "max_input_tokens": int(os.environ.get("KG_LLM_MAX_INPUT_TOKENS", min(default_window - 2000, 24000))),
            "max_output_tokens": int(os.environ.get("KG_LLM_MAX_OUTPUT_TOKENS", 1800)),
            "max_batch_size": int(os.environ.get("KG_LLM_MAX_BATCH_SIZE", 10)),
        }
        values.update(overrides)
        return cls(**values)

    def as_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["provider_capabilities"] = {
            "structured_json": self.provider in {"codex", "groq", "openai", "openai_compatible", "local"},
            "sampling_parameters": ["temperature", "max_output_tokens"],
            "reasoning_effort_configured": bool(self.reasoning_effort),
            "token_estimator": self.estimator,
            "remote_source_transmission": self.provider != "local",
        }
        return value

    @property
    def fingerprint(self) -> str:
        return sha256(canonical(self.as_dict()))


class TokenEstimator:
    """Provider-aware token estimator with an explicit conservative fallback."""

    def __init__(self, model: str = "", tokenizer: Callable[[str], int] | None = None):
        self.model = model
        self._tokenizer = tokenizer
        self.mode = "exact_callback" if tokenizer else "conservative_chars_per_four"
        if tokenizer is None:
            try:
                import tiktoken  # type: ignore
                encoding = tiktoken.encoding_for_model(model) if model else tiktoken.get_encoding("cl100k_base")
                self._tokenizer = lambda text: len(encoding.encode(text))
                self.mode = "tiktoken"
            except Exception:
                self._tokenizer = None

    def count(self, value: str) -> int:
        if not value:
            return 0
        if self._tokenizer is not None:
            try:
                return max(1, int(self._tokenizer(value)))
            except Exception:
                pass
        # Four characters is deliberately conservative for English and
        # transliterated Sanskrit; max() prevents under-counting very short text.
        return max(1, math.ceil(len(value.encode("utf-8")) / 4), len(value.split()))

    def json_count(self, value: Any) -> int:
        return self.count(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def _copy(value: Any) -> Any:
    # Source windows are JSON-compatible and this avoids mutating the adapter's
    # cached dictionaries while replacing local hint/context fields with refs.
    return json.loads(json.dumps(value, ensure_ascii=False))


class SharedContextSerializer:
    """Compress overlapping context without collapsing source locations."""

    schema_version = "shared-context-request-v1"

    @staticmethod
    def compatibility_key(window: Mapping[str, Any]) -> tuple[str, str, str]:
        return (
            str(window.get("work_id") or ""),
            str(window.get("edition_id") or ""),
            str(window.get("chapter_key") or ""),
        )

    @staticmethod
    def _hint_ref(hints: Any, shared: dict[str, Any]) -> str | None:
        # Preserve the distinction between an omitted hint field and an
        # explicit empty hint list; reconstruction must be byte-for-byte
        # equivalent for validation and evidence auditing.
        if not isinstance(hints, list):
            return None
        ref = "hint:" + sha256(canonical(hints))[:32]
        previous = shared.get(ref)
        if previous is None:
            shared[ref] = _copy(hints)
        elif canonical(previous) != canonical(hints):
            # This is extraordinarily unlikely, but preserve data if a digest
            # collision or malformed producer occurs.
            suffix = 1
            while f"{ref}:{suffix}" in shared:
                suffix += 1
            ref = f"{ref}:{suffix}"
            shared[ref] = _copy(hints)
        return ref

    def compress(
        self,
        windows: Sequence[Mapping[str, Any]],
        ontology: tuple[Sequence[str], Sequence[str]],
        *,
        instructions: str = EXTRACTION_INSTRUCTIONS,
        config_fingerprint: str = "",
    ) -> dict[str, Any]:
        started = time.perf_counter()
        memory_before = _resident_memory_mb()
        shared_context: dict[str, Any] = {}
        shared_hints: dict[str, Any] = {}
        targets: list[dict[str, Any]] = []
        context_occurrences = 0
        for source_window in windows:
            window = _copy(source_window)
            target = _copy(window.get("target") or {})
            target_hint_ref = self._hint_ref(target.pop("hints", None), shared_hints)
            if target_hint_ref:
                target["hint_ref"] = target_hint_ref
            refs: list[str] = []
            for context in window.get("context") or []:
                context_occurrences += 1
                context_copy = _copy(context)
                hint_ref = self._hint_ref(context_copy.pop("hints", None), shared_hints)
                if hint_ref:
                    context_copy["hint_ref"] = hint_ref
                context_ref = "context:" + sha256(canonical({
                    "passage_id": context_copy.get("passage_id"),
                    "source_hash": context_copy.get("source_hash"),
                    "text": context_copy.get("text"),
                }))[:32]
                existing = shared_context.get(context_ref)
                if existing is None:
                    shared_context[context_ref] = context_copy
                elif canonical(existing) != canonical(context_copy):
                    suffix = 1
                    while f"{context_ref}:{suffix}" in shared_context:
                        suffix += 1
                    context_ref = f"{context_ref}:{suffix}"
                    shared_context[context_ref] = context_copy
                refs.append(context_ref)
            target_row = {key: value for key, value in window.items() if key not in {"target", "context"}}
            target_row["target"] = target
            target_row["context_refs"] = refs
            targets.append(target_row)

        # The ontology vocabulary is identical for compatible targets.  Keep
        # one copy at request scope, but record only fields actually present so
        # reconstruction remains lossless for hand-authored windows.
        shared_request_fields: dict[str, Any] = {}
        for field in ("allowed_entity_types", "allowed_predicates", "predicate_vocabulary"):
            values = [row.get(field) for row in windows]
            if values and values[0] is not None and all(canonical(value) == canonical(values[0]) for value in values):
                shared_request_fields[field] = _copy(values[0])
                for target_row in targets:
                    target_row.pop(field, None)

        payload = {
            "schema_version": self.schema_version,
            "config_fingerprint": config_fingerprint,
            "instructions": instructions,
            "ontology": {
                "allowed_entity_types": list(ontology[0]),
                "allowed_predicates": list(ontology[1]),
            },
            "shared_hints": shared_hints,
            "shared_context": shared_context,
            "shared_request_fields": shared_request_fields,
            "targets": targets,
        }
        metrics = self.metrics(windows, payload, context_occurrences)
        metrics["compression_runtime_ms"] = round((time.perf_counter() - started) * 1000, 3)
        memory_after = _resident_memory_mb()
        metrics["compression_memory_delta_mb"] = (round(memory_after - memory_before, 3)
                                                   if memory_before is not None and memory_after is not None else None)
        payload["metrics"] = metrics
        payload["target_count"] = len(targets)
        return payload

    def reconstruct(self, payload: Mapping[str, Any]) -> list[dict[str, Any]]:
        shared_context = payload.get("shared_context") or {}
        shared_hints = payload.get("shared_hints") or {}
        shared_request_fields = payload.get("shared_request_fields") or {}
        restored: list[dict[str, Any]] = []
        for row in payload.get("targets") or []:
            value = _copy(row)
            target = value.get("target") or {}
            hint_ref = target.pop("hint_ref", None)
            if hint_ref:
                target["hints"] = _copy(shared_hints[hint_ref])
            refs = value.pop("context_refs", [])
            context_rows: list[dict[str, Any]] = []
            for ref in refs:
                context = _copy(shared_context[ref])
                hint_ref = context.pop("hint_ref", None)
                if hint_ref:
                    context["hints"] = _copy(shared_hints[hint_ref])
                context_rows.append(context)
            value["target"] = target
            value["context"] = context_rows
            for field, field_value in shared_request_fields.items():
                value.setdefault(field, _copy(field_value))
            restored.append(value)
        return restored

    def verify_reconstruction(self, windows: Sequence[Mapping[str, Any]], payload: Mapping[str, Any]) -> None:
        expected = [_copy(item) for item in windows]
        actual = self.reconstruct(payload)
        if len(expected) != len(actual):
            raise ValueError("shared-context target count changed during compression")
        for index, (left, right) in enumerate(zip(expected, actual)):
            if canonical(left) != canonical(right):
                raise ValueError(f"shared-context reconstruction mismatch at target {index}")

    @staticmethod
    def metrics(windows: Sequence[Mapping[str, Any]], payload: Mapping[str, Any], context_occurrences: int) -> dict[str, Any]:
        original = json.dumps(list(windows), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        compressed = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        context_unique = len(payload.get("shared_context") or {})
        original_context = sum(len(json.dumps(item.get("context") or [], ensure_ascii=False, separators=(",", ":")).encode("utf-8")) for item in windows)
        shared_context = len(json.dumps(payload.get("shared_context") or {}, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        return {
            "original_bytes": len(original),
            "compressed_bytes": len(compressed),
            "bytes_reduction_ratio": round(1 - len(compressed) / max(1, len(original)), 6),
            "original_tokens_estimate": max(1, math.ceil(len(original) / 4)),
            "compressed_tokens_estimate": max(1, math.ceil(len(compressed) / 4)),
            "token_reduction_ratio": round(1 - math.ceil(len(compressed) / 4) / max(1, math.ceil(len(original) / 4)), 6),
            "context_occurrences": context_occurrences,
            "unique_contexts": context_unique,
            "context_duplication_ratio": round(1 - context_unique / max(1, context_occurrences), 6),
            "component_bytes": {
                "original_context": original_context,
                "shared_context": shared_context,
                "ontology_once": len(json.dumps(payload.get("ontology") or {}, ensure_ascii=False).encode("utf-8")),
                "instructions_once": len(str(payload.get("instructions") or "").encode("utf-8")),
            },
        }


@dataclass(frozen=True)
class BatchPlan:
    windows: tuple[dict[str, Any], ...]
    payload: dict[str, Any]
    configured_batch_size: int
    split_reason: str | None

    @property
    def actual_passages(self) -> int:
        return len(self.windows)

    @property
    def metrics(self) -> dict[str, Any]:
        return self.payload.get("metrics") or {}


class AdaptiveMicrobatchScheduler:
    """Token-aware, chapter-aware scheduler with deterministic safe splitting."""

    def __init__(self, config: ExtractionConfig, serializer: SharedContextSerializer | None = None,
                 estimator: TokenEstimator | None = None):
        self.config = config
        self.serializer = serializer or SharedContextSerializer()
        self.estimator = estimator or TokenEstimator(config.model)

    def _limit(self, count: int) -> int:
        return min(
            int(self.config.max_input_tokens),
            max(1, int(self.config.context_window) - int(self.config.max_output_tokens) * max(1, count)),
        )

    def _effective_size(self, windows: Sequence[Mapping[str, Any]], requested: int) -> int:
        if not windows:
            return 0
        target_tokens = [int((item.get("target") or {}).get("token_count") or self.estimator.count((item.get("target") or {}).get("text", ""))) for item in windows]
        if max(target_tokens) > 5000:
            return 1
        if max(target_tokens) > 2500:
            return min(requested, 2)
        if max(target_tokens) > 1400:
            return min(requested, 5)
        return min(requested, self.config.max_batch_size)

    def plan(self, windows: Sequence[Mapping[str, Any]], ontology: tuple[Sequence[str], Sequence[str]],
             *, batch_size: int | None = None, instructions: str = EXTRACTION_INSTRUCTIONS) -> list[BatchPlan]:
        requested = max(1, min(40, int(batch_size or self.config.max_batch_size)))
        groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
        for window in windows:
            groups.setdefault(self.serializer.compatibility_key(window), []).append(_copy(window))
        plans: list[BatchPlan] = []
        for compatible in groups.values():
            current: list[dict[str, Any]] = []
            for window in compatible:
                effective = self._effective_size(current + [window], requested)
                candidate = current + [window]
                payload = self.serializer.compress(candidate, ontology, instructions=instructions,
                                                   config_fingerprint=self.config.fingerprint)
                input_tokens = self.estimator.json_count(payload)
                if current and (len(candidate) > effective or input_tokens > self._limit(len(candidate))):
                    finalized = self.serializer.compress(current, ontology, instructions=instructions,
                                                         config_fingerprint=self.config.fingerprint)
                    self.serializer.verify_reconstruction(current, finalized)
                    reason = "batch_size" if len(candidate) > effective else "input_token_limit"
                    plans.append(BatchPlan(tuple(current), finalized, requested, reason))
                    current = [window]
                    payload = self.serializer.compress(current, ontology, instructions=instructions,
                                                       config_fingerprint=self.config.fingerprint)
                    input_tokens = self.estimator.json_count(payload)
                if input_tokens > self._limit(1):
                    raise ValueError(f"single passage exceeds safe token budget: {window.get('passage_id')}")
                current = current or []
                if not current or current[-1].get("passage_id") != window.get("passage_id"):
                    current.append(window)
            if current:
                payload = self.serializer.compress(current, ontology, instructions=instructions,
                                                   config_fingerprint=self.config.fingerprint)
                self.serializer.verify_reconstruction(current, payload)
                plans.append(BatchPlan(tuple(current), payload, requested, None))
        return plans


class ProviderUnavailable(RuntimeError):
    category = "provider_unavailable"

    def __init__(self, message: str, *, diagnostics: Mapping[str, Any] | None = None):
        super().__init__(message)
        self.diagnostics = dict(diagnostics or {})


class ProviderTransientError(RuntimeError):
    category = "transient_provider_error"

    def __init__(self, message: str, *, diagnostics: Mapping[str, Any] | None = None):
        super().__init__(message)
        self.diagnostics = dict(diagnostics or {})


class ProviderResponseError(RuntimeError):
    category = "invalid_schema"

    def __init__(self, message: str, *, diagnostics: Mapping[str, Any] | None = None):
        super().__init__(message)
        self.diagnostics = dict(diagnostics or {})


def provider_error_diagnostics(stderr: str | bytes | None, returncode: int,
                               *, elapsed_ms: int | None = None) -> dict[str, Any]:
    """Classify bounded stderr metadata without retaining the echoed prompt."""
    if isinstance(stderr, str):
        raw = stderr.encode("utf-8", errors="replace")
        text = stderr
    elif isinstance(stderr, bytes):
        raw = stderr
        text = stderr.decode("utf-8", errors="replace")
    else:
        raw = b""
        text = ""
    # Codex echoes the full request to stderr.  Only inspect explicit ERROR
    # lines; scanning the whole stream produces false codes from source text.
    lines = [line.strip() for line in text.splitlines()]
    explicit_errors = [line for line in lines if line.startswith("ERROR:") or " ERROR:" in line]
    error_lines = explicit_errors[-8:]
    # Some CLI/provider versions emit a compact JSON error without an ERROR:
    # prefix. Parse only short, standalone objects from the tail; never parse
    # or retain the echoed request body.
    structured_errors: list[str] = []
    for line in lines[-80:]:
        if not (line.startswith("{") and line.endswith("}") and len(line) <= 2000):
            continue
        try:
            value = json.loads(line)
        except (TypeError, json.JSONDecodeError):
            continue
        if isinstance(value, dict) and any(key in value for key in ("error", "code", "type", "status", "message")):
            structured_errors.append(line)
    error_lines = (error_lines + structured_errors)[-8:]
    if not error_lines:
        error_lines = [line for line in lines[-80:]
                       if re.search(r"\b(fatal|panic|connection refused|timed out)\b", line, re.IGNORECASE)][-3:]
    error_text = "\n".join(error_lines)
    codes = sorted(set(re.findall(r"(?:code|type|status)[\"'=:\s]+([A-Za-z0-9_.-]{2,80})",
                                  error_text, re.IGNORECASE)))[:20]
    lowered = error_text.lower()
    if any(token in lowered for token in ("401", "403", "unauthorized", "authentication", "auth_failed", "invalid api key", "forbidden")):
        failure_class = "authentication"
    elif any(token in lowered for token in ("quota", "usage limit", "usage_limit", "credits exhausted", "allowance", "billing")):
        failure_class = "usage_limit"
    elif any(token in lowered for token in ("429", "rate limit", "rate_limit", "too many requests", "retry-after", "throttl")):
        failure_class = "rate_limit"
    elif any(token in lowered for token in ("timed out", "timeout", "deadline exceeded")):
        failure_class = "timeout"
    elif any(token in lowered for token in ("connection", "dns", "network", "refused", "temporarily unavailable", "503", "502", "504")):
        failure_class = "network"
    elif error_lines:
        failure_class = "provider_error"
    else:
        failure_class = "subprocess_failure"
    retry_after = None
    match = re.search(r"retry[-_ ]after[^0-9]*([0-9]+(?:\.[0-9]+)?)", error_text, re.IGNORECASE)
    if match:
        try:
            retry_after = float(match.group(1))
        except ValueError:
            retry_after = None
    safe_lines = []
    for line in error_lines[:3]:
        line = re.sub(r"(?i)(api[_-]?key|authorization|token|secret)\s*[:=]\s*[^\s,}]+", r"\1=<redacted>", line)
        line = re.sub(r"(?i)\b(?:sk|secret|token)[-_][A-Za-z0-9_.-]+\b", "<redacted>", line)
        safe_lines.append(line[:500])
    return {"returncode": int(returncode), "elapsed_ms": int(elapsed_ms) if elapsed_ms is not None else None,
            "stderr_bytes": len(raw),
            "stderr_sha256": sha256(raw) if raw else None, "diagnostic_codes": codes,
            "failure_class": failure_class, "retry_after_seconds": retry_after,
            "sanitized_error_lines": safe_lines}


def provider_failure_info(error: BaseException) -> tuple[str, bool, float | None]:
    """Return (reason, recoverable, retry_after) for provider-side failures."""
    diagnostics = getattr(error, "diagnostics", {})
    reason = str(diagnostics.get("failure_class") or "") if isinstance(diagnostics, dict) else ""
    if not reason:
        message = str(error).lower()
        if any(token in message for token in ("auth", "unauthorized", "api key", "forbidden")):
            reason = "authentication"
        elif any(token in message for token in ("quota", "usage", "allowance", "credit")):
            reason = "usage_limit"
        elif any(token in message for token in ("rate", "429", "thrott")):
            reason = "rate_limit"
        elif any(token in message for token in ("timeout", "network", "connection", "unavailable")):
            reason = "network"
        else:
            reason = "provider_error"
    recoverable = reason in {"rate_limit", "network", "timeout", "provider_error", "subprocess_failure", "transient"}
    retry_after = diagnostics.get("retry_after_seconds") if isinstance(diagnostics, dict) else None
    return reason, recoverable, float(retry_after) if isinstance(retry_after, (int, float)) else None


class CircuitOpenError(ProviderUnavailable):
    category = "circuit_open"


class CircuitBreaker:
    """Shared provider breaker for all controller worker threads."""

    def __init__(self, failure_threshold: int = 5, cooldown_seconds: float = 30.0):
        self.failure_threshold = max(1, int(failure_threshold))
        self.cooldown_seconds = max(0.0, float(cooldown_seconds))
        self._lock = threading.Lock()
        self.consecutive_failures = 0
        self.opened_at: float | None = None
        self.last_reason: str | None = None
        self.trip_count = 0
        self.probe_in_flight = False

    def before_call(self) -> None:
        with self._lock:
            if self.opened_at is None:
                return
            elapsed = time.monotonic() - self.opened_at
            if elapsed < self.cooldown_seconds:
                raise CircuitOpenError(
                    f"provider circuit open ({self.last_reason or 'provider_failure'})",
                    diagnostics={"failure_class": "circuit_open", "last_reason": self.last_reason,
                                 "cooldown_remaining_seconds": round(self.cooldown_seconds - elapsed, 3)})
            if self.probe_in_flight:
                raise CircuitOpenError("provider circuit probe already in flight",
                                       diagnostics={"failure_class": "circuit_open"})
            self.probe_in_flight = True

    def record_success(self) -> None:
        with self._lock:
            self.consecutive_failures = 0
            self.opened_at = None
            self.last_reason = None
            self.probe_in_flight = False

    def record_failure(self, reason: str, recoverable: bool) -> None:
        with self._lock:
            self.probe_in_flight = False
            self.last_reason = reason
            if not recoverable:
                self.opened_at = time.monotonic()
                self.trip_count += 1
                return
            self.consecutive_failures += 1
            if self.consecutive_failures >= self.failure_threshold:
                self.opened_at = time.monotonic()
                self.trip_count += 1

    @property
    def is_open(self) -> bool:
        with self._lock:
            return self.opened_at is not None and (time.monotonic() - self.opened_at) < self.cooldown_seconds

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            remaining = None
            if self.opened_at is not None:
                remaining = max(0.0, self.cooldown_seconds - (time.monotonic() - self.opened_at))
            return {"failure_threshold": self.failure_threshold, "cooldown_seconds": self.cooldown_seconds,
                    "consecutive_failures": self.consecutive_failures, "open": bool(remaining and remaining > 0),
                    "cooldown_remaining_seconds": round(remaining, 3) if remaining is not None else None,
                    "last_reason": self.last_reason, "trip_count": self.trip_count}


class ContractValidationError(ValueError):
    """A provider row was parseable JSON but violated the response contract."""

    category = "invalid_schema"


def extraction_response_schema(target_count: int | None = None) -> dict[str, Any]:
    """Return the strict schema passed to providers that support JSON Schema.

    Category-specific item fields are closed for Codex strict mode; ontology
    membership and evidence semantics remain owned by the existing Phase 5B
    validator after parsing.
    """
    evidence = {
        "type": "object",
        "required": ["quote", "span", "source_hash"],
        "properties": {
            "quote": {"type": "string", "minLength": 1},
            "span": {"type": "array", "minItems": 2, "maxItems": 2,
                     "items": {"type": "integer", "minimum": 0}},
            "source_hash": {"type": "string", "pattern": "^[0-9a-fA-F]{64}$"},
        },
        "additionalProperties": False,
    }
    # Codex strict JSON Schema requires every declared property to be required
    # on every object.  Category-specific schemas therefore use nullable/string
    # and empty-array values for fields that do not apply, rather than allowing
    # undeclared or omitted keys.  This preserves expressive candidates while
    # keeping the envelope machine-checkable.
    def string() -> dict[str, Any]:
        return {"type": "string"}

    def nullable_string() -> dict[str, Any]:
        return {"type": ["string", "null"]}

    def strings() -> dict[str, Any]:
        return {"type": "array", "items": {"type": "string"}}

    def boolean() -> dict[str, Any]:
        return {"type": "boolean"}

    def item(properties: Mapping[str, Any]) -> dict[str, Any]:
        return {"type": "object", "properties": dict(properties),
                "required": list(properties), "additionalProperties": False}

    entity_item = item({
        "surface": string(), "entity_type": string(), "proposed_identity": nullable_string(),
        "identity_candidates": strings(), "ambiguity": string(), "aliases": strings(),
        "evidence": evidence,
    })
    relationship_item = item({
        "predicate": string(), "subject_surface": string(), "object_surface": string(),
        "subject_proposed_identity": nullable_string(), "object_proposed_identity": nullable_string(),
        "subject_entity_type": string(), "object_entity_type": string(),
        "subject_identity_candidates": strings(), "object_identity_candidates": strings(),
        "negated": boolean(), "modality": string(), "reported_speech": boolean(),
        "attribution": nullable_string(), "direction": string(),
        "alternative_interpretations": strings(), "unknown_entity_candidates": strings(),
        "evidence": evidence,
    })
    event_item = item({
        "event_type": string(), "description": string(), "participants": strings(),
        "negated": boolean(), "modality": string(), "reported_speech": boolean(),
        "evidence": evidence,
    })
    teaching_item = item({
        "teaching": string(), "speaker": nullable_string(), "listener": nullable_string(),
        "explicit": boolean(), "inferred": boolean(), "evidence": evidence,
    })
    reference_item = item({
        "reference_type": string(), "target": string(), "work": nullable_string(),
        "verse": nullable_string(), "evidence": evidence,
    })
    causal_item = item({
        "cause": string(), "effect": string(), "predicate": string(), "negated": boolean(),
        "modality": string(), "evidence": evidence,
    })
    cross_text_item = item({
        "source_work": string(), "target_work": string(), "source_reference": string(),
        "target_reference": string(), "evidence": evidence,
    })
    unresolved_item = item({
        "subject_surface": string(), "predicate": string(), "object_surface": string(),
        "reason": string(), "candidate_ids": strings(), "evidence": evidence,
    })
    item_schemas = {
        "entities": entity_item, "relationships": relationship_item, "events": event_item,
        "teachings": teaching_item, "references": reference_item, "causal_claims": causal_item,
        "cross_text_links": cross_text_item, "unresolved_relationships": unresolved_item,
    }
    extraction = {
        "type": "object",
        "required": list(FIELDS),
        "properties": {field: {"type": "array", "items": item_schemas[field]} for field in FIELDS},
        "additionalProperties": False,
    }
    result = {
        "type": "object",
        "required": ["task_id", "passage_id", "source_hash", "candidate_only", "extraction"],
        "properties": {
            "task_id": {"type": "string", "minLength": 1},
            "passage_id": {"type": "string", "minLength": 1},
            "source_hash": {"type": "string", "pattern": "^[0-9a-fA-F]{64}$"},
            "candidate_only": {"type": "boolean", "enum": [True]},
            "extraction": extraction,
        },
        "additionalProperties": False,
    }
    results: dict[str, Any] = {"type": "array", "items": result, "minItems": 1}
    if target_count is not None and target_count > 0:
        results["minItems"] = int(target_count)
        results["maxItems"] = int(target_count)
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "required": ["results"],
        "properties": {"results": results},
        "additionalProperties": False,
    }


def response_diagnostics(value: Any, *, raw: str | bytes | None = None,
                         error: str | None = None) -> dict[str, Any]:
    """Summarize a response shape without retaining source text or credentials."""
    if isinstance(raw, str):
        raw_bytes = raw.encode("utf-8", errors="replace")
    elif isinstance(raw, bytes):
        raw_bytes = raw
    else:
        raw_bytes = b""
    result: dict[str, Any] = {
        "raw_bytes": len(raw_bytes),
        "raw_sha256": sha256(raw_bytes) if raw_bytes else None,
        "top_level_type": type(value).__name__,
    }
    if isinstance(value, dict):
        result["top_level_keys"] = sorted(str(key) for key in value.keys())
        rows = value.get("results")
        if isinstance(rows, list):
            result["results_count"] = len(rows)
            result["result_shapes"] = [
                {"type": type(row).__name__,
                 "keys": sorted(str(key) for key in row.keys()) if isinstance(row, dict) else []}
                for row in rows[:20]
            ]
        else:
            result["results_count"] = None
    if error:
        result["parse_error"] = str(error)[:240]
    return result


def _parse_json_response(raw: str, *, target_count: int | None = None) -> dict[str, Any]:
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ProviderResponseError("model_output_not_json",
                                    diagnostics=response_diagnostics(None, raw=raw, error=str(exc))) from exc
    diagnostics = response_diagnostics(value, raw=raw)
    if not isinstance(value, dict) or not isinstance(value.get("results"), list):
        raise ProviderResponseError("missing_results_array", diagnostics=diagnostics)
    if target_count is not None and len(value["results"]) != int(target_count):
        raise ProviderResponseError("results_count_mismatch", diagnostics=diagnostics)
    value["provider_diagnostics"] = diagnostics
    return value


def build_prompt(payload: Mapping[str, Any], corrective_error: str | None = None) -> str:
    correction = ""
    if corrective_error:
        correction = ("\nCORRECTIVE VALIDATION ERROR FOR A PREVIOUS ATTEMPT:\n" + corrective_error +
                      "\nReturn a corrected result only; preserve exact source evidence.\n")
    instructions = payload.get("instructions") or EXTRACTION_INSTRUCTIONS
    return instructions + correction + "\nINPUT (shared context references are local to this request):\n" + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


class Provider:
    provider_id = "provider-base"

    def __init__(self, config: ExtractionConfig, timeout: int = 900):
        self.config = config
        self.timeout = timeout

    def infer(self, payload: Mapping[str, Any], *, corrective_error: str | None = None) -> dict[str, Any]:
        raise NotImplementedError

    def health_check(self) -> dict[str, Any]:
        return {"provider": self.provider_id, "status": "configured"}


class CodexProvider(Provider):
    provider_id = "codex_cli"

    def __init__(self, config: ExtractionConfig, timeout: int = 900, executable: str = "codex"):
        super().__init__(config, timeout)
        self.executable = self._resolve_executable(executable)

    @staticmethod
    def _resolve_executable(executable: str) -> str:
        """Prefer the current npm ``codex.cmd`` on Windows, then fall back safely."""
        requested = str(executable or "codex")
        path = Path(requested)
        if path.is_file():
            return str(path)
        if os.name == "nt" and requested.lower() in {"codex", "codex.cmd"}:
            # ``codex.cmd`` is often installed in the per-user npm directory
            # without that directory being on the Python process PATH.  Prefer
            # it over an older VS Code extension ``codex.exe`` when present.
            npm_candidates = [
                Path(os.environ.get("APPDATA", "")) / "npm" / "codex.cmd",
                Path(os.environ.get("USERPROFILE", "")) / "AppData" / "Roaming" / "npm" / "codex.cmd",
            ]
            for candidate in npm_candidates:
                if candidate.is_file():
                    return str(candidate)
        candidates = [requested]
        if os.name == "nt" and not Path(requested).suffix:
            # The npm shim is the version that is known to support --output-schema.
            candidates = [requested + ".cmd", requested + ".exe", requested]
        for candidate in candidates:
            found = shutil.which(candidate)
            if found:
                return found
        raise ProviderUnavailable("codex executable not found")

    def health_check(self) -> dict[str, Any]:
        try:
            process = subprocess.run([self.executable, "--version"], capture_output=True,
                                     encoding="utf-8", errors="replace", timeout=30, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ProviderUnavailable("codex health check failed") from exc
        if process.returncode != 0:
            raise ProviderUnavailable("codex health check returned nonzero")
        version = process.stdout.strip().splitlines()[-1] if process.stdout.strip() else "unknown"
        return {"provider": self.provider_id, "executable": self.executable, "version": version}

    def infer(self, payload: Mapping[str, Any], *, corrective_error: str | None = None) -> dict[str, Any]:
        prompt = build_prompt(payload, corrective_error)
        with tempfile.TemporaryDirectory(prefix="vedabase-semantic-runner-") as directory:
            output = Path(directory) / "response.json"
            schema_path = Path(directory) / "response.schema.json"
            schema_path.write_text(json.dumps(
                extraction_response_schema(len(payload.get("targets") or [])),
                ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            command = [self.executable, "exec", "--sandbox", "read-only", "--ephemeral",
                       "--skip-git-repo-check", "--color", "never",
                       "--config", 'approval_policy="never"',
                       "--output-schema", str(schema_path), "-o", str(output)]
            if self.config.model and self.config.model != "codex-cli-default":
                command += ["--model", self.config.model]
            command.append("-")
            started = time.monotonic()
            try:
                process = subprocess.run(command, cwd=directory, input=prompt,
                                         encoding="utf-8", errors="strict",
                                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                         timeout=self.timeout, check=False)
            except subprocess.TimeoutExpired as exc:
                elapsed_ms = int((time.monotonic() - started) * 1000)
                raise ProviderTransientError("codex_timeout", diagnostics={"failure_class": "timeout",
                                                                             "timeout_seconds": self.timeout,
                                                                             "elapsed_ms": elapsed_ms}) from exc
            if process.returncode != 0 or not output.exists():
                # Do not persist CLI stderr: authentication helpers and
                # provider diagnostics must never leak credentials to logs.
                diagnostics = provider_error_diagnostics(
                    process.stderr, process.returncode,
                    elapsed_ms=int((time.monotonic() - started) * 1000),
                )
                raise ProviderUnavailable(f"codex_exit_{process.returncode}", diagnostics=diagnostics)
            raw = output.read_text(encoding="utf-8")
        value = _parse_json_response(raw, target_count=len(payload.get("targets") or []))
        value["provider_usage"] = {
            "usage_available": False,
            "prompt_tokens": None,
            "completion_tokens": None,
            "total_tokens": None,
            "completion_tokens_estimate": max(1, math.ceil(len(raw.encode("utf-8")) / 4)),
        }
        return value


class OpenAICompatibleProvider(Provider):
    """Groq and other authorized OpenAI-compatible endpoints share this path."""

    provider_id = "openai_compatible"

    def __init__(self, config: ExtractionConfig, timeout: int = 900, *, base_url: str | None = None,
                 api_key: str | None = None):
        super().__init__(config, timeout)
        self.base_url = base_url or os.environ.get("KG_LLM_BASE_URL") or os.environ.get("GROQ_BASE_URL")
        if config.provider == "groq" and not self.base_url:
            self.base_url = "https://api.groq.com/openai/v1"
        self.api_key = api_key or (os.environ.get("GROQ_API_KEY") if config.provider == "groq" else None) or os.environ.get("KG_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
        if not self.api_key:
            raise ProviderUnavailable("API key is not configured for the selected provider")
        try:
            from openai import OpenAI
            client_kwargs: dict[str, Any] = {"api_key": self.api_key, "timeout": timeout, "max_retries": 0}
            if self.base_url:
                client_kwargs["base_url"] = self.base_url
            self.client = OpenAI(**client_kwargs)
        except Exception as exc:
            raise ProviderUnavailable(f"OpenAI-compatible SDK unavailable: {type(exc).__name__}") from exc

    def health_check(self) -> dict[str, Any]:
        if not self.api_key:
            raise ProviderUnavailable("API key is not configured for the selected provider")
        return {"provider": self.provider_id, "base_url": self.base_url or "sdk-default",
                "model": self.config.model, "credentials_configured": True}

    def infer(self, payload: Mapping[str, Any], *, corrective_error: str | None = None) -> dict[str, Any]:
        prompt = build_prompt(payload, corrective_error)
        messages = [{"role": "system", "content": "Return only valid JSON."}, {"role": "user", "content": prompt}]
        kwargs: dict[str, Any] = {"model": self.config.model, "messages": messages,
                                  "temperature": 0, "max_tokens": self.config.max_output_tokens,
                                  "response_format": {"type": "json_object"}}
        if os.environ.get("KG_LLM_STRUCTURED_OUTPUT", "").lower() in {"json_schema", "strict"}:
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "vedabase_semantic_extraction", "strict": True,
                                 "schema": extraction_response_schema(len(payload.get("targets") or []))},
            }
        if self.config.reasoning_effort and (self.config.provider == "groq" or os.environ.get("KG_LLM_SUPPORTS_REASONING") == "true"):
            kwargs["reasoning_effort"] = self.config.reasoning_effort
        try:
            response = self.client.chat.completions.create(**kwargs)
        except Exception as exc:
            message = str(exc).lower()
            if any(token in message for token in ("429", "timeout", "temporarily", "rate limit", "503")):
                raise ProviderTransientError(type(exc).__name__) from exc
            raise ProviderUnavailable(type(exc).__name__) from exc
        content = getattr(response.choices[0].message, "content", None) if getattr(response, "choices", None) else None
        if not isinstance(content, str):
            raise ProviderResponseError("empty_chat_completion")
        value = _parse_json_response(content, target_count=len(payload.get("targets") or []))
        usage = getattr(response, "usage", None)
        return {**value, "provider_usage": {
            "usage_available": usage is not None,
            "prompt_tokens": int(getattr(usage, "prompt_tokens", 0) or 0) if usage is not None else None,
            "completion_tokens": int(getattr(usage, "completion_tokens", 0) or 0) if usage is not None else None,
            "total_tokens": int(getattr(usage, "total_tokens", 0) or 0) if usage is not None else None,
        }}


class LocalProvider(Provider):
    """Ollama or llama.cpp server adapter; weights never enter this repository."""

    provider_id = "local"

    def __init__(self, config: ExtractionConfig, timeout: int = 900):
        super().__init__(config, timeout)
        base_url = os.environ.get("LOCAL_LLM_BASE_URL") or os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
        if "://" not in base_url:
            base_url = "http://" + base_url
        self.base_url = base_url.rstrip("/")
        self.ollama = ":11434" in self.base_url and not self.base_url.endswith("/v1")

    def health_check(self) -> dict[str, Any]:
        if self.ollama:
            url = self.base_url + "/api/tags"
            try:
                with urllib.request.urlopen(url, timeout=min(self.timeout, 10)) as response:
                    raw = json.loads(response.read().decode("utf-8"))
            except Exception as exc:
                raise ProviderUnavailable("Ollama endpoint is unavailable at " + self.base_url) from exc
            models = [str(item.get("name") or item.get("model")) for item in (raw.get("models") or [])
                      if isinstance(item, dict)]
            requested = self.config.model
            if requested not in models and not any(name.split(":", 1)[0] == requested.split(":", 1)[0] for name in models):
                raise ProviderUnavailable("Ollama model is not installed: " + requested)
            return {"provider": self.provider_id, "endpoint": self.base_url,
                    "protocol": "ollama", "model": requested, "available_models": models}
        url = self.base_url + "/models"
        try:
            with urllib.request.urlopen(url, timeout=min(self.timeout, 10)) as response:
                raw = json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            raise ProviderUnavailable("local OpenAI-compatible endpoint is unavailable at " + self.base_url) from exc
        return {"provider": self.provider_id, "endpoint": self.base_url,
                "protocol": "openai_compatible", "model": self.config.model,
                "models_response_keys": sorted(raw.keys()) if isinstance(raw, dict) else []}

    def infer(self, payload: Mapping[str, Any], *, corrective_error: str | None = None) -> dict[str, Any]:
        prompt = build_prompt(payload, corrective_error)
        if self.ollama:
            url = self.base_url + "/api/chat"
            body = {"model": self.config.model, "stream": False,
                    "messages": [{"role": "user", "content": prompt}],
                    "format": "json", "options": {"temperature": 0, "num_predict": self.config.max_output_tokens}}
        else:
            url = self.base_url + "/chat/completions"
            body = {"model": self.config.model, "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0, "max_tokens": self.config.max_output_tokens,
                    "response_format": {"type": "json_object"}}
        request = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                         headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError) as exc:
            raise ProviderTransientError("local_endpoint_unavailable") from exc
        if self.ollama:
            content = ((raw.get("message") or {}).get("content"))
        else:
            content = (((raw.get("choices") or [{}])[0].get("message") or {}).get("content"))
        if not isinstance(content, str):
            raise ProviderResponseError("local_empty_content")
        value = _parse_json_response(content, target_count=len(payload.get("targets") or []))
        value["provider_usage"] = {
            "usage_available": False,
            "prompt_tokens": None,
            "completion_tokens": None,
            "total_tokens": None,
            "completion_tokens_estimate": max(1, math.ceil(len(content.encode("utf-8")) / 4)),
        }
        return value


def make_provider(config: ExtractionConfig, *, timeout: int = 900, executable: str = "codex") -> Provider:
    if config.provider == "codex":
        return CodexProvider(config, timeout, executable)
    if config.provider in {"groq", "openai", "openai_compatible"}:
        return OpenAICompatibleProvider(config, timeout)
    if config.provider == "local":
        return LocalProvider(config, timeout)
    raise ProviderUnavailable(f"unsupported provider: {config.provider}")


def classify_failure(error: BaseException) -> str:
    category = getattr(error, "category", None)
    if category:
        return str(category)
    message = str(error).lower()
    if any(token in message for token in ("candidate-only", "candidate only", "missing extraction",
                                          "missing array", "unexpected extraction", "non-object result",
                                          "results array", "json", "schema")):
        return "invalid_schema"
    if "missing task result" in message or "missing result" in message:
        return "missing_result"
    if "evidence" in message or "span" in message:
        return "evidence_validation"
    if "ontology" in message or "predicate" in message or "entity_type" in message:
        return "ontology_validation"
    if "identity" in message or "passage_id" in message or "source_hash" in message:
        return "identity_validation"
    return "validation_error"


def backoff_seconds(attempt: int, base: float = 1.0, cap: float = 30.0,
                    retry_after: float | None = None, *, jitter: bool = True) -> float:
    exponential = base * (2 ** max(0, attempt - 1))
    floor = max(0.0, float(retry_after)) if retry_after is not None else 0.0
    value = min(cap, max(exponential, floor))
    if jitter and value > 0:
        value = min(cap, random.SystemRandom().uniform(value * 0.5, value * 1.5))
    return round(value, 3)

