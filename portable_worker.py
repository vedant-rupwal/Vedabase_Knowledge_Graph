"""Fail-closed Kaggle/Colab batch worker for candidate-only extraction.

The local repository remains authoritative.  This module contains no server or
remote API: a cloud notebook supplies an inference callback and receives
isolated JSONL task results.  Canonical tasks require explicit authorization,
source hashes are checked before transmission, and only schema-valid complete
results advance the checkpoint.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Iterable


TASK_SCHEMA_VERSION = "portable-semantic-extraction-v1"
PROMPT_VERSION = "groq-oss-semantic-v2"
WORKER_VERSION = "portable-worker-v2"
RETRYABLE_STATUSES = {"failed", "incomplete", "blocked"}
COMPLETED_STATUSES = {"completed"}


class ManifestError(ValueError):
    """The task manifest is missing required provenance or has bad hashes."""


class RemoteAuthorizationError(ManifestError):
    """A canonical task was supplied without explicit remote authorization."""


class CheckpointMismatch(ValueError):
    """A checkpoint was created for different inputs or generation settings."""


class SchemaUnavailable(RuntimeError):
    """The strict JSON Schema validator could not be loaded."""


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_text(value: str) -> str:
    return sha256_bytes(str(value).encode("utf-8"))


def read_jsonl(path: Path | str) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    rows: list[dict] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ManifestError(f"JSONL row {line_number} is not an object")
        rows.append(value)
    return rows


def _synthetic_specs() -> list[tuple[str, str, list[list[str]]]]:
    return [
        ("synthetic-1", "Brahma is the father of Narada.", [["PARENT_OF", "Brahma", "Narada"]]),
        ("synthetic-2", "Narada spoke to Vyasa, the son of Parashara.", [["PARENT_OF", "Parashara", "Vyasa"]]),
        ("synthetic-3", "Ravana was a devotee of Lord Siva.", [["DEVOTEE_OF", "Ravana", "Lord Siva"]]),
        ("synthetic-4", "X was not a devotee of Y.", []),
        ("synthetic-5", "If Arjuna were the teacher of Karna, this would be hypothetical.", []),
        ("synthetic-6", "Brahma instructed Narada in transcendental knowledge.", [["INSTRUCTS", "Brahma", "Narada"]]),
        ("synthetic-7", "A speaker reported that Garga taught Nanda, but did not assert it.", []),
    ]


def make_synthetic_tasks(*, schema_version: str = TASK_SCHEMA_VERSION,
                         prompt_version: str = PROMPT_VERSION) -> list[dict]:
    """Create benchmark tasks before any external task file is opened."""
    tasks = []
    for passage_id, content, expected in _synthetic_specs():
        tasks.append({
            "task_id": f"task:synthetic:{passage_id}", "passage_id": passage_id,
            "source_hash": sha256_text(content), "section_type": "synthetic",
            "content": content, "source_text_included": True, "expected": expected,
            "schema_version": schema_version, "prompt_version": prompt_version,
            "remote_processing_authorized": True,
        })
    return tasks


def _is_synthetic(task: dict) -> bool:
    return (str(task.get("section_type", "")).casefold() == "synthetic" or
            str(task.get("passage_id", "")).startswith("synthetic-") or
            str(task.get("task_id", "")).startswith("task:synthetic:"))


def _require_schema(schema: dict | None) -> dict:
    if not isinstance(schema, dict) or not schema.get("required"):
        raise SchemaUnavailable("a strict extraction JSON Schema is required")
    try:
        import jsonschema  # type: ignore
        validator = jsonschema.Draft202012Validator(schema)
        validator.check_schema(schema)
    except Exception as exc:  # pragma: no cover - dependency varies in cloud images
        raise SchemaUnavailable(f"strict JSON Schema validator unavailable: {type(exc).__name__}") from exc
    return schema


def _validate_schema(value: Any, schema: dict) -> list[str]:
    _require_schema(schema)
    import jsonschema  # type: ignore
    return [error.message for error in jsonschema.Draft202012Validator(schema).iter_errors(value)]


def validate_task_manifest(tasks: Iterable[dict], *, allow_remote_corpus: bool,
                           schema_version: str = TASK_SCHEMA_VERSION,
                           prompt_version: str = PROMPT_VERSION) -> list[dict]:
    """Validate task identity, content hashes and per-task authorization."""
    validated: list[dict] = []
    seen: set[str] = set()
    for index, original in enumerate(tasks):
        if not isinstance(original, dict):
            raise ManifestError(f"task {index} is not an object")
        task = dict(original)
        required = ("task_id", "passage_id", "source_hash", "schema_version", "prompt_version")
        missing = [key for key in required if not task.get(key)]
        if missing:
            raise ManifestError(f"task {index} missing {','.join(missing)}")
        task_id = str(task["task_id"])
        if task_id in seen:
            raise ManifestError(f"duplicate task_id: {task_id}")
        seen.add(task_id)
        if str(task["schema_version"]) != schema_version:
            raise ManifestError(f"task {task_id} has incompatible schema_version")
        if str(task["prompt_version"]) != prompt_version:
            raise ManifestError(f"task {task_id} has incompatible prompt_version")
        content = task.get("content")
        if content is not None and not isinstance(content, str):
            raise ManifestError(f"task {task_id} content is not text")
        if content is not None and sha256_text(content) != str(task["source_hash"]):
            raise ManifestError(f"source hash mismatch for task {task_id}")
        task["source_text_included"] = bool(content is not None)
        canonical = not _is_synthetic(task)
        explicit = bool(task.get("remote_processing_authorized"))
        if canonical and (not allow_remote_corpus or not explicit):
            raise RemoteAuthorizationError(
                f"canonical task {task_id} requires allow_remote_corpus and per-task remote_processing_authorized=true")
        if not content and canonical and allow_remote_corpus:
            raise ManifestError(f"authorized canonical task {task_id} has no content to process")
        validated.append(task)
    if not validated:
        raise ManifestError("task manifest is empty")
    return validated


def build_task_manifest(task_file: Path | str | None, *, allow_remote_corpus: bool,
                        synthetic_only: bool = False,
                        schema_version: str = TASK_SCHEMA_VERSION,
                        prompt_version: str = PROMPT_VERSION) -> list[dict]:
    """Generate synthetic tasks first, then optionally load canonical tasks."""
    synthetic = make_synthetic_tasks(schema_version=schema_version, prompt_version=prompt_version)
    if synthetic_only:
        return validate_task_manifest(synthetic, allow_remote_corpus=allow_remote_corpus,
                                      schema_version=schema_version, prompt_version=prompt_version)
    if task_file is None:
        raise ManifestError("no task manifest supplied (use synthetic_only for the benchmark)")
    loaded = read_jsonl(task_file)
    return validate_task_manifest(loaded, allow_remote_corpus=allow_remote_corpus,
                                  schema_version=schema_version, prompt_version=prompt_version)


def schema_fingerprint(schema: dict) -> str:
    _require_schema(schema)
    return sha256_text(json.dumps(schema, ensure_ascii=False, sort_keys=True))


def manifest_fingerprint(tasks: Iterable[dict]) -> str:
    stable = []
    for task in tasks:
        stable.append({key: task.get(key) for key in (
            "task_id", "passage_id", "source_hash", "schema_version", "prompt_version",
            "section_type", "source_text_included", "remote_processing_authorized")})
    return sha256_text(json.dumps(sorted(stable, key=lambda row: str(row["task_id"])),
                                ensure_ascii=False, sort_keys=True))


def task_identity(task: dict, *, model_id: str, batch_size: int,
                  generation_config: dict, prompt_version: str,
                  schema_fp: str, ontology_fp: str | None) -> str:
    """Include batch/config in task identity; configurations never reuse tasks."""
    payload = {
        "task_id": task.get("task_id"), "passage_id": task.get("passage_id"),
        "source_hash": task.get("source_hash"), "model_id": model_id,
        "batch_size": int(batch_size), "generation_config": generation_config,
        "prompt_version": prompt_version, "schema_fp": schema_fp, "ontology_fp": ontology_fp,
    }
    return sha256_text(json.dumps(payload, ensure_ascii=False, sort_keys=True))


def checkpoint_config(*, tasks: list[dict], model_id: str, batch_size: int,
                      generation_config: dict, prompt_version: str,
                      schema_fp: str, ontology_fp: str | None) -> dict:
    return {
        "worker_version": WORKER_VERSION, "manifest_sha256": manifest_fingerprint(tasks),
        "model_id": model_id, "batch_size": int(batch_size),
        "generation_config": generation_config, "prompt_version": prompt_version,
        "schema_sha256": schema_fp, "ontology_sha256": ontology_fp,
    }


def load_or_create_checkpoint(path: Path | str, config: dict) -> dict:
    path = Path(path)
    if path.exists():
        state = json.loads(path.read_text(encoding="utf-8"))
        prior = {key: state.get(key) for key in config}
        if prior != config:
            raise CheckpointMismatch("checkpoint input/model/prompt/schema/config does not match this run")
        state.setdefault("statuses", {})
        return state
    state = {**config, "created_at": time.time(), "updated_at": time.time(), "statuses": {},
             "attempts": {}, "rows_written": 0}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, sort_keys=True, indent=2), encoding="utf-8")
    return state


def _write_jsonl_atomic(path: Path, rows: Iterable[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    os.close(fd)
    staged = Path(temporary)
    try:
        with staged.open("w", encoding="utf-8", newline="\n") as handle:
            for row in rows:
                handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(staged, path)
    finally:
        if staged.exists():
            staged.unlink()


def _parse_response(response: Any) -> tuple[Any, dict]:
    metadata: dict = {}
    if isinstance(response, tuple) and len(response) == 2:
        response, metadata = response
        if not isinstance(metadata, dict):
            metadata = {}
    if isinstance(response, str):
        return json.loads(response), metadata
    if isinstance(response, dict):
        return response, metadata
    raise ValueError("inference callback returned neither JSON object nor string")


def _result_rows(parsed: Any) -> list[dict]:
    if not isinstance(parsed, dict) or not isinstance(parsed.get("results"), list):
        return []
    return [row for row in parsed["results"] if isinstance(row, dict)]


def _evidence_validation(task: dict, candidates: dict) -> dict:
    content = task.get("content")
    source_hash = str(task.get("source_hash"))
    if content is None:
        return {"checked": False, "valid": None, "reason": "content_not_present_locally"}
    if sha256_text(content) != source_hash:
        return {"checked": True, "valid": False, "reason": "source_hash_mismatch"}
    invalid = 0
    checked = 0
    for key in ("relationships", "entities", "events"):
        for item in (candidates.get(key) or []):
            if not isinstance(item, dict):
                invalid += 1
                continue
            quote = item.get("evidence_quote") or item.get("quote")
            if quote:
                checked += 1
                if str(quote) not in content:
                    invalid += 1
    return {"checked": True, "valid": invalid == 0, "checked_quotes": checked,
            "invalid_quotes": invalid}


def validate_batch_response(parsed: Any, batch: list[dict], *, schema: dict) -> dict[str, dict]:
    """Return one isolated result per task; missing/duplicate rows are incomplete."""
    errors = _validate_schema(parsed, schema)
    expected = {str(task["passage_id"]): task for task in batch}
    rows = _result_rows(parsed)
    grouped: dict[str, list[dict]] = {}
    for row in rows:
        grouped.setdefault(str(row.get("passage_id")), []).append(row)
    output: dict[str, dict] = {}
    for task in batch:
        passage_id = str(task["passage_id"])
        matches = grouped.get(passage_id, [])
        if errors:
            status, error = "incomplete", "schema_validation_failed"
        elif set(grouped) - set(expected):
            status, error = "incomplete", "unexpected_passage_result"
        elif len(matches) != 1:
            status = "incomplete"
            error = "missing_result" if not matches else "duplicate_passage_result"
        else:
            status, error = "completed", None
        candidates = matches[0] if len(matches) == 1 else {
            "passage_id": task["passage_id"], "entities": [], "relationships": [], "events": []}
        output[task["task_id"]] = {
            "execution_status": status, "error": error, "candidates": candidates,
            "schema_errors": errors, "unexpected_passage_ids": sorted(set(grouped) - set(expected)),
        }
    return output


def prompt_token_overhead(system_prompt: str, schema: dict, passages: list[dict], hints: str = "") -> dict:
    """Measure model-facing prompt components separately (rough 4-char estimate)."""
    components = {
        "system": system_prompt,
        "schema": json.dumps(schema, ensure_ascii=False, sort_keys=True),
        "content": json.dumps(passages, ensure_ascii=False),
        "hints": hints,
    }
    counts = {key: max(0, (len(value.encode("utf-8")) + 3) // 4) for key, value in components.items()}
    counts["total_estimated_tokens"] = sum(counts.values())
    return counts


def compact_schema(schema: dict) -> dict:
    """Remove presentation-only JSON Schema metadata while preserving constraints."""
    _require_schema(schema)
    removable = {"title", "description", "$comment", "examples", "default"}
    def strip(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: strip(child) for key, child in value.items() if key not in removable}
        if isinstance(value, list):
            return [strip(child) for child in value]
        return value
    return strip(schema)


def compare_schema_prompt_overhead(system_prompt: str, full_schema: dict,
                                   passages: list[dict], hints: str = "") -> dict:
    """Return independently measurable full/compact model-facing overhead."""
    compact = compact_schema(full_schema)
    return {"full": prompt_token_overhead(system_prompt, full_schema, passages, hints),
            "compact": prompt_token_overhead(system_prompt, compact, passages, hints),
            "full_schema_sha256": schema_fingerprint(full_schema),
            "compact_schema_sha256": schema_fingerprint(compact)}


def hardware_snapshot() -> dict:
    result = {"platform": platform.platform(), "cpu_count": os.cpu_count(),
              "cuda_available": False, "gpu_name": None, "gpu_memory_mb": None,
              "ram_mb": None}
    try:
        import psutil  # type: ignore
        result["ram_mb"] = round(psutil.virtual_memory().total / 2**20, 2)
    except Exception:
        pass
    try:
        import torch  # type: ignore
        result["cuda_available"] = bool(torch.cuda.is_available())
        if result["cuda_available"]:
            result["gpu_name"] = torch.cuda.get_device_name(0)
            result["gpu_memory_mb"] = round(torch.cuda.get_device_properties(0).total_memory / 2**20, 2)
    except Exception:
        pass
    return result


def verify_llama_gpu(llm: Any, *, requested_gpu_layers: int, cuda_available: bool) -> dict:
    """Fail closed when CUDA is visible but llama.cpp did not expose offload."""
    support = False
    try:
        import llama_cpp  # type: ignore
        support_fn = getattr(llama_cpp, "llama_supports_gpu_offload", None)
        support = bool(support_fn()) if callable(support_fn) else False
    except Exception:
        support = False
    offloaded = getattr(llm, "n_gpu_layers", None)
    if cuda_available and requested_gpu_layers != 0 and not support:
        raise RuntimeError("CUDA is visible but llama.cpp GPU offload support was not verified")
    return {"cuda_available": cuda_available, "llama_gpu_offload_supported": support,
            "requested_gpu_layers": requested_gpu_layers, "reported_gpu_layers": offloaded}


def run_portable_batches(tasks: list[dict], *, infer: Callable[[list[dict], dict], Any],
                         result_file: Path | str, checkpoint_file: Path | str,
                         model_id: str, batch_size: int, schema: dict,
                         prompt_version: str = PROMPT_VERSION,
                         ontology_fp: str | None = None,
                         generation_config: dict | None = None,
                         system_prompt: str = "",
                         allow_remote_corpus: bool = False,
                         max_retries: int = 1) -> dict:
    """Execute bounded batches and checkpoint only valid completed tasks."""
    schema = _require_schema(schema)
    generation_config = dict(generation_config or {})
    tasks = validate_task_manifest(tasks, allow_remote_corpus=allow_remote_corpus,
                                   schema_version=TASK_SCHEMA_VERSION,
                                   prompt_version=prompt_version)
    schema_fp = schema_fingerprint(schema)
    config = checkpoint_config(tasks=tasks, model_id=model_id, batch_size=batch_size,
                               generation_config=generation_config, prompt_version=prompt_version,
                               schema_fp=schema_fp, ontology_fp=ontology_fp)
    checkpoint_path = Path(checkpoint_file)
    state = load_or_create_checkpoint(checkpoint_path, config)
    result_path = Path(result_file)
    existing = {row.get("task_id"): row for row in read_jsonl(result_path) if row.get("task_id")}
    statuses = state.setdefault("statuses", {})
    for task in tasks:
        identity = task_identity(task, model_id=model_id, batch_size=batch_size,
                                 generation_config=generation_config, prompt_version=prompt_version,
                                 schema_fp=schema_fp, ontology_fp=ontology_fp)
        task["task_identity"] = identity
        prior = existing.get(task["task_id"])
        if prior and prior.get("task_identity") != identity:
            # A different model/configuration must not reuse a prior result.
            existing.pop(task["task_id"], None)
            statuses.pop(task["task_id"], None)
    attempts = state.setdefault("attempts", {})
    pending = [task for task in tasks
               if statuses.get(task["task_id"]) not in COMPLETED_STATUSES and
               int(attempts.get(task["task_id"], 0)) <= max(0, int(max_retries))]
    for offset in range(0, len(pending), max(1, int(batch_size))):
        batch = pending[offset:offset + max(1, int(batch_size))]
        batch_started = time.perf_counter()
        batch_execution_id = sha256_text(json.dumps(
            [task["task_identity"] for task in batch], ensure_ascii=False, sort_keys=True))[:24]
        try:
            parsed, inference_metadata = _parse_response(infer(batch, {
                "model_id": model_id, "schema": schema, "generation_config": generation_config,
                "system_prompt": system_prompt,
            }))
            validated = validate_batch_response(parsed, batch, schema=schema)
            for task in batch:
                task_id = task["task_id"]
                result = validated[task_id]
                status = result["execution_status"]
                evidence = _evidence_validation(task, result["candidates"])
                row = {
                    "task_id": task_id, "task_identity": task["task_identity"],
                    "passage_id": task["passage_id"], "source_hash": task["source_hash"],
                    "model_id": model_id, "schema_version": task["schema_version"],
                    "prompt_version": prompt_version, "ontology_sha256": ontology_fp,
                    "batch_size": batch_size, "generation_config": generation_config,
                    "execution_status": status, "candidates": result["candidates"],
                    "schema_errors": result["schema_errors"], "error": result["error"],
                    "evidence_validation": evidence,
                    "batch_execution_id": batch_execution_id,
                    "usage": inference_metadata.get("usage") or {},
                    "inference_metadata": {key: value for key, value in inference_metadata.items()
                                           if key != "usage"},
                    "latency_seconds": round(time.perf_counter() - batch_started, 4),
                }
                existing[task_id] = row
                statuses[task_id] = status if status in COMPLETED_STATUSES else "retryable_" + status
                attempts[task_id] = int(attempts.get(task_id, 0)) + 1
        except Exception as exc:
            for task in batch:
                task_id = task["task_id"]
                existing[task_id] = {
                    "task_id": task_id, "task_identity": task["task_identity"],
                    "passage_id": task["passage_id"], "source_hash": task["source_hash"],
                    "model_id": model_id, "schema_version": task["schema_version"],
                    "prompt_version": prompt_version, "execution_status": "failed",
                    "error_type": type(exc).__name__, "error": str(exc)[:500],
                }
                statuses[task_id] = "retryable_failed"
                attempts[task_id] = int(attempts.get(task_id, 0)) + 1
        state["updated_at"] = time.time()
        state["rows_written"] = len(existing)
        _write_jsonl_atomic(result_path, existing.values())
        checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        checkpoint_path.write_text(json.dumps(state, ensure_ascii=False, sort_keys=True, indent=2), encoding="utf-8")
    counts = Counter(row.get("execution_status", "unknown") for row in existing.values())
    return {
        "worker_version": WORKER_VERSION, "status_counts": dict(counts),
        "completed": counts.get("completed", 0), "retryable": sum(counts.get(key, 0) for key in RETRYABLE_STATUSES),
        "tasks": len(tasks), "result_file": str(result_path), "checkpoint_file": str(checkpoint_path),
        "manifest_sha256": config["manifest_sha256"], "model_id": model_id,
        "schema_sha256": schema_fp, "promotion_authorized": False,
    }


def summarize_results(rows: Iterable[dict], tasks: Iterable[dict]) -> dict:
    rows = list(rows)
    tasks = list(tasks)
    expected = {(task.get("task_id"), str(triple[0]).upper(), str(triple[1]).casefold(), str(triple[2]).casefold())
               for task in tasks for triple in (task.get("expected") or []) if len(triple) == 3}
    actual = set()
    for row in rows:
        for relation in ((row.get("candidates") or {}).get("relationships") or []):
            actual.add((row.get("task_id"), str(relation.get("predicate", "")).upper(),
                        str(relation.get("subject_surface", "")).casefold(),
                        str(relation.get("object_surface", "")).casefold()))
    tp, fp, fn = len(actual & expected), len(actual - expected), len(expected - actual)
    completed = sum(row.get("execution_status") == "completed" for row in rows)
    tokens = sum(int((row.get("usage") or {}).get("total_tokens", 0) or 0) for row in rows)
    batches = {}
    for row in rows:
        batch_id = row.get("batch_execution_id") or row.get("task_id")
        batches.setdefault(batch_id, row)
    elapsed = sum(float((row.get("inference_metadata") or {}).get("elapsed_seconds", 0) or 0)
                  for row in batches.values())
    rss_values = [float((row.get("inference_metadata") or {}).get("rss_mb"))
                  for row in rows if (row.get("inference_metadata") or {}).get("rss_mb") is not None]
    gpu_values = [float((row.get("inference_metadata") or {}).get("gpu_allocated_mb"))
                  for row in rows if (row.get("inference_metadata") or {}).get("gpu_allocated_mb") is not None]
    return {
        "worker_version": WORKER_VERSION, "tasks": len(tasks), "results": len(rows),
        "structured_output_success_rate": completed / len(rows) if rows else None,
        "true_positive_relationships": tp, "false_positive_relationships": fp,
        "missed_relationships": fn, "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "tokens": tokens,
        "elapsed_seconds": elapsed,
        "tokens_per_second": tokens / elapsed if elapsed else None,
        "passages_per_minute": len(rows) / elapsed * 60 if elapsed else None,
        "peak_rss_mb": max(rss_values, default=None),
        "peak_gpu_allocated_mb": max(gpu_values, default=None),
        "evidence_valid_rows": sum((row.get("evidence_validation") or {}).get("valid") is True for row in rows),
        "evidence_invalid_rows": sum((row.get("evidence_validation") or {}).get("valid") is False for row in rows),
        "promotion_authorized": False,
    }

