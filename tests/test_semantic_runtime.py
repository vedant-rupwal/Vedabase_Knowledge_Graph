import json

import pytest

from semantic_runtime import (
    AdaptiveMicrobatchScheduler,
    CircuitBreaker,
    CircuitOpenError,
    CodexProvider,
    ContractValidationError,
    ExtractionConfig,
    EXTRACTION_INSTRUCTIONS,
    ProviderUnavailable,
    ProviderTransientError,
    SharedContextSerializer,
    TokenEstimator,
    classify_failure,
    extraction_response_schema,
    provider_error_diagnostics,
    provider_failure_info,
    response_diagnostics,
)
from semantic_runner import _index_response, validate_response


def window(index: int, *, text: str = "Kṛṣṇa teaches Arjuna."):
    context = {
        "passage_id": "ctx:shared",
        "source_hash": "c" * 64,
        "reference": "Chapter 2",
        "section_type": "prose",
        "source_order": 1,
        "role": "context",
        "side": "before",
        "token_count": 3,
        "text": "Arjuna asked a question.",
        "hints": [{"surface": "Arjuna", "span": [0, 6], "candidate_ids": ["e:arjuna"], "candidate_types": ["Personality"], "resolution": "resolved"}],
    }
    return {
        "task_id": f"task:{index}",
        "passage_id": f"p:{index}",
        "source_hash": f"{index:064x}",
        "chapter_key": "work|chapter",
        "work_id": "work",
        "edition_id": "edition",
        "reference": "BG 2.1",
        "section_type": "prose",
        "target": {"passage_id": f"p:{index}", "source_hash": f"{index:064x}", "role": "target", "token_count": 3, "text": text,
                    "hints": [{"surface": "Kṛṣṇa", "span": [0, 6], "candidate_ids": ["e:krishna"], "candidate_types": ["Personality"], "resolution": "resolved"}]},
        "context": [context],
        "context_token_count": 3,
        "window_token_count": 6,
        "allowed_entity_types": ["Personality", "Unresolved"],
        "allowed_predicates": ["TEACHER_OF"],
    }


def test_shared_context_round_trip_and_deduplication():
    serializer = SharedContextSerializer()
    windows = [window(index) for index in range(1, 6)]
    payload = serializer.compress(windows, (["Personality", "Unresolved"], ["TEACHER_OF"]), instructions="extract")
    serializer.verify_reconstruction(windows, payload)
    assert len(payload["shared_context"]) == 1
    assert payload["metrics"]["context_duplication_ratio"] == 0.8
    assert payload["metrics"]["compressed_bytes"] < payload["metrics"]["original_bytes"]
    assert len(payload["shared_hints"]) == 2
    assert payload["metrics"]["component_bytes"]["instructions_once"] == len(b"extract")


def test_scheduler_splits_by_token_budget_and_preserves_targets():
    config = ExtractionConfig(context_window=2048, max_input_tokens=1000, max_output_tokens=10, max_batch_size=40)
    scheduler = AdaptiveMicrobatchScheduler(config, estimator=TokenEstimator(tokenizer=lambda text: len(text.split())))
    plans = scheduler.plan([window(1, text="one two three"), window(2, text="four five six")],
                           (["Personality"], ["TEACHER_OF"]), batch_size=40)
    assert sum(plan.actual_passages for plan in plans) == 2
    assert all(plan.actual_passages >= 1 for plan in plans)
    assert all(plan.payload["metrics"]["compressed_tokens_estimate"] > 0 for plan in plans)


def test_validate_response_repairs_unique_evidence_offset():
    task = {"task_id": "task:1", "passage_id": "p:1", "source_hash": "1" * 64}
    source = window(1)
    row = {"candidate_only": True, **task, "extraction": {field: [] for field in (
        "entities", "relationships", "events", "teachings", "references", "causal_claims", "cross_text_links", "unresolved_relationships")}}
    row["extraction"]["entities"] = [{"surface": "Kṛṣṇa", "entity_type": "Personality",
                                      "evidence": {"quote": "Kṛṣṇa", "span": [1, 7], "source_hash": task["source_hash"]}}]
    checked = validate_response(task, source, row)
    assert checked["extraction"]["entities"][0]["evidence"]["span"] == [0, 5]


def test_failure_classification_is_explicit():
    assert classify_failure(ValueError("evidence span mismatch")) == "evidence_validation"
    assert classify_failure(ValueError("invalid predicate")) == "ontology_validation"
    assert classify_failure(ValueError("missing task result")) == "missing_result"
    assert classify_failure(ContractValidationError("missing extraction")) == "invalid_schema"


def test_response_schema_requires_envelope_and_all_arrays():
    schema = extraction_response_schema(3)
    assert schema["required"] == ["results"]
    results = schema["properties"]["results"]
    assert results["minItems"] == 3 and results["maxItems"] == 3
    result = results["items"]
    assert result["required"] == ["task_id", "passage_id", "source_hash", "candidate_only", "extraction"]
    assert result["properties"]["extraction"]["required"] == [
        "entities", "relationships", "events", "teachings", "references",
        "causal_claims", "cross_text_links", "unresolved_relationships",
    ]


def test_flat_or_partial_rows_are_rejected_without_fabrication():
    task = {"task_id": "task:1", "passage_id": "p:1", "source_hash": "1" * 64}
    source = window(1)
    with pytest.raises(ContractValidationError):
        validate_response(task, source, {"task_id": "task:1", "passage_id": "p:1", "source_hash": "1" * 64,
                                         "entities": []})
    with pytest.raises(ContractValidationError):
        validate_response(task, source, {"candidate_only": True, **task, "extraction": {"entities": []}})


def test_provider_response_shape_diagnostics_are_bounded_and_text_free():
    response = {"results": [{"task_id": "task:1", "passage_id": "p:1"}], "secret": "not retained"}
    diagnostic = response_diagnostics(response, raw='{"results": []}')
    assert diagnostic["top_level_keys"] == ["results", "secret"]
    assert diagnostic["result_shapes"][0]["keys"] == ["passage_id", "task_id"]
    assert "not retained" not in json.dumps(diagnostic)


def test_provider_error_diagnostics_keep_only_safe_metadata():
    diagnostic = provider_error_diagnostics('ERROR: code="invalid_json_schema" secret-token-value', 1)
    assert diagnostic["returncode"] == 1
    assert "secret-token-value" not in json.dumps(diagnostic)
    assert "invalid_json_schema" in diagnostic["diagnostic_codes"]


def test_provider_error_classification_ignores_echoed_prompt():
    diagnostic = provider_error_diagnostics(
        'user {"section_type":"purport","source_hash":"abc"}\nERROR: 429 rate limit; retry-after: 4', 1)
    assert diagnostic["failure_class"] == "rate_limit"
    assert diagnostic["retry_after_seconds"] == 4.0
    assert "purport" not in json.dumps(diagnostic)


def test_provider_error_diagnostics_preserve_elapsed_and_timeout_class():
    diagnostic = provider_error_diagnostics("ERROR: deadline exceeded", 1, elapsed_ms=1234)
    assert diagnostic["failure_class"] == "timeout"
    assert diagnostic["elapsed_ms"] == 1234
    assert provider_failure_info(ProviderTransientError("codex_timeout", diagnostics=diagnostic))[1] is True


@pytest.mark.parametrize(("stderr", "expected", "recoverable"), [
    ('ERROR: 401 unauthorized', "authentication", False),
    ('ERROR: usage limit exceeded; allowance exhausted', "usage_limit", False),
    ('ERROR: 429 too many requests; retry-after: 7', "rate_limit", True),
    ('ERROR: connection refused', "network", True),
    ('ERROR: deadline exceeded', "timeout", True),
    ('unexpected subprocess termination', "subprocess_failure", True),
])
def test_provider_failure_classes_are_distinct(stderr, expected, recoverable):
    diagnostic = provider_error_diagnostics(stderr, 1)
    assert diagnostic["failure_class"] == expected
    error = ProviderUnavailable("provider", diagnostics=diagnostic)
    assert provider_failure_info(error)[1] is recoverable


def test_circuit_breaker_opens_and_recovers():
    breaker = CircuitBreaker(failure_threshold=2, cooldown_seconds=0)
    breaker.record_failure("network", True)
    breaker.record_failure("network", True)
    assert breaker.snapshot()["trip_count"] == 1
    breaker.before_call()  # cooldown is zero, so this is the half-open probe
    breaker.record_success()
    assert breaker.snapshot()["open"] is False


def test_provider_failure_info_distinguishes_usage_limit():
    from semantic_runtime import ProviderUnavailable
    error = ProviderUnavailable("provider unavailable", diagnostics={"failure_class": "usage_limit"})
    reason, recoverable, retry_after = provider_failure_info(error)
    assert reason == "usage_limit" and recoverable is False and retry_after is None


def test_codex_resolution_prefers_cmd_when_available():
    executable = CodexProvider._resolve_executable("codex")
    assert executable.lower().endswith(("codex.cmd", "codex.exe"))

