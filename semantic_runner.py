"""Standalone, resumable semantic extraction runner.

The runner is intentionally the only production controller for Phase 5B task
claims and candidate persistence.  Source SQLite is opened read-only by the
existing adapter.  Model calls operate on immutable request packages, while
validation and ``Phase5BEngine.complete`` remain the authoritative write gate.

Safe examples (PowerShell)::

    python semantic_runner.py status
    python semantic_runner.py verify
    python semantic_runner.py benchmark --provider codex --limit 10 --allow-remote
    python semantic_runner.py run --provider codex --workers 4 --batch-size 10 \
        --limit 100 --allow-remote --confirm-exclusive --confirm-compatible
    python semantic_runner.py resume --allow-remote --confirm-exclusive --confirm-compatible

``run --until-complete`` is deliberately gated and never performs graph
compilation or semantic promotion.  Remote providers require an explicit
``--allow-remote`` gate on every invocation.
"""

from __future__ import annotations

import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import contextmanager, closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import time
import uuid
from typing import Any, Iterable, Mapping

from semantic_runtime import (
    AdaptiveMicrobatchScheduler,
    BatchPlan,
    CircuitBreaker,
    CircuitOpenError,
    ContractValidationError,
    ExtractionConfig,
    EXTRACTION_INSTRUCTIONS,
    FIELDS,
    Provider,
    ProviderResponseError,
    ProviderTransientError,
    ProviderUnavailable,
    SharedContextSerializer,
    backoff_seconds,
    classify_failure,
    make_provider,
    provider_failure_info,
    response_diagnostics,
    sha256,
)


BATCH = "batch:phase6:production"
CHECKPOINT_PATH = Path(__file__).resolve().parent / "cache" / "semantic_phase5" / "semantic_runner_checkpoint.json"
CONFIG_REPORT_PATH = Path(__file__).resolve().parent / "reports" / "semantic_runner_config.json"
BENCHMARK_REPORT_PATH = Path(__file__).resolve().parent / "reports" / "semantic_runner_benchmark.json"
PROMPT = "semantic-runner-p0p1-v1"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def emit(**data: Any) -> None:
    print(json.dumps(data, ensure_ascii=True), flush=True)


def fetch(engine: Any, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
    """Read-only ledger query used by status and selection."""
    uri = engine.db_path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=60)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only=ON")
        return [dict(row) for row in connection.execute(sql, tuple(params))]


def state(engine: Any) -> tuple[dict[str, int], int]:
    rows = fetch(engine, """SELECT status,count(*) AS n FROM phase5b_tasks
              WHERE config_id=? AND batch_id=? GROUP BY status""",
                 (engine.config_id, BATCH))
    counts = {str(row["status"]): int(row["n"]) for row in rows}
    if not counts:
        raise RuntimeError("Existing Phase 6 production queue not found; refusing to initialize blindly.")
    live = fetch(engine, """SELECT count(*) AS n FROM phase5b_tasks
                 WHERE status='claimed' AND (lease_until IS NULL OR lease_until>=?)""",
                 (time.time(),))[0]["n"]
    return counts, int(live)


def pending(engine: Any, count: int, all_sections: bool = False) -> list[dict[str, Any]]:
    sql = """SELECT t.task_id,t.passage_id,t.source_hash
             FROM phase5b_tasks t JOIN source_inputs s ON s.passage_id=t.passage_id
             WHERE t.config_id=? AND t.batch_id=? AND t.status='pending'"""
    params: list[Any] = [engine.config_id, BATCH]
    if not all_sections:
        sql += " AND s.section_type IN ('purport','prose','translation')"
    sql += " ORDER BY s.work_id,s.source_order,t.task_id LIMIT ?"
    params.append(max(1, int(count)))
    return fetch(engine, sql, params)


@contextmanager
def exclusive(db: Path):
    """Process-level lock for this runner's claim/persistence transactions."""
    path = Path(db).with_name("semantic_runner.lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as file:
        file.seek(0, 2)
        if file.tell() == 0:
            file.write(b"0")
            file.flush()
        file.seek(0)
        try:
            import msvcrt
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            try:
                yield
            finally:
                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
        except ImportError:
            import fcntl
            fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                yield
            finally:
                fcntl.flock(file.fileno(), fcntl.LOCK_UN)


def release(engine: Any, task: Mapping[str, Any]) -> None:
    """Return only our own lease; never touch a different worker's claim."""
    with closing(engine._connect()) as connection, connection:
        connection.execute("""UPDATE phase5b_tasks SET status='pending',claim_owner=NULL,
                       claim_token=NULL,lease_until=NULL,updated_at=datetime('now')
                       WHERE task_id=? AND status='claimed' AND claim_owner=?
                       AND claim_token=?""",
                           (task["task_id"], task.get("claim_owner"), task.get("claim_token")))


def make_input(engine: Any, task: Mapping[str, Any]) -> dict[str, Any]:
    """Build one complete source window and attach ontology vocabulary."""
    window = engine.adapter.build_window(str(task["passage_id"]), config=engine.config)
    if not window or window.get("source_hash") != task["source_hash"]:
        raise ValueError("frozen window hash mismatch")
    window["task_id"] = task["task_id"]
    node_types, predicates = engine._ontology()
    window["allowed_entity_types"] = sorted(node_types)
    window["allowed_predicates"] = sorted(predicates)
    return window


def _validate_item_evidence(item: Mapping[str, Any], text: str, source_hash: str) -> None:
    evidence = item.get("evidence")
    if not isinstance(evidence, dict):
        raise ValueError("missing evidence")
    quote = evidence.get("quote")
    span = evidence.get("span")
    if not isinstance(quote, str) or not quote:
        raise ValueError("empty evidence quote")
    if not (isinstance(span, list) and len(span) == 2 and all(type(value) is int for value in span)):
        raise ValueError("invalid evidence span")
    if not (0 <= span[0] < span[1] <= len(text) and text[span[0]:span[1]] == quote):
        start = text.find(quote)
        if start < 0 or text.find(quote, start + 1) >= 0:
            raise ValueError("evidence quote does not map uniquely to target")
        evidence["span"] = [start, start + len(quote)]
    if evidence.get("source_hash", source_hash) != source_hash:
        raise ValueError("evidence source hash mismatch")
    evidence["source_hash"] = source_hash


def validate_response(task: Mapping[str, Any], window: Mapping[str, Any], result: Any) -> dict[str, Any]:
    """Strict per-passage contract; never lets a malformed row poison siblings."""
    if not isinstance(result, dict) or result.get("candidate_only") is not True:
        raise ContractValidationError("missing candidate-only object")
    for key in ("task_id", "passage_id", "source_hash"):
        if result.get(key) != task[key]:
            raise ValueError("response identity mismatch: " + key)
    extraction = result.get("extraction")
    if not isinstance(extraction, dict):
        raise ContractValidationError("missing extraction")
    unexpected = set(extraction) - set(FIELDS)
    if unexpected:
        raise ContractValidationError("unexpected extraction fields: " + ",".join(sorted(unexpected)))
    text = str((window.get("target") or {}).get("text") or "")
    for field in FIELDS:
        if not isinstance(extraction.get(field), list):
            raise ContractValidationError("missing array: " + field)
        for item in extraction[field]:
            if not isinstance(item, dict):
                raise ContractValidationError("invalid item in " + field)
            _validate_item_evidence(item, text, str(task["source_hash"]))
    return result


def _index_response(response: Mapping[str, Any], expected: set[str]) -> dict[str, dict[str, Any]]:
    if not isinstance(response, dict) or not isinstance(response.get("results"), list):
        raise ProviderResponseError("missing results array", diagnostics=response_diagnostics(response))
    mapped: dict[str, dict[str, Any]] = {}
    for row in response["results"]:
        if not isinstance(row, dict):
            raise ProviderResponseError("non-object result", diagnostics=response_diagnostics(response))
        task_id = row.get("task_id")
        if not isinstance(task_id, str) or task_id not in expected:
            raise ProviderResponseError("unexpected task identity", diagnostics=response_diagnostics(response))
        if task_id in mapped:
            raise ProviderResponseError("duplicate task identity", diagnostics=response_diagnostics(response))
        mapped[task_id] = row
    return mapped


class CheckpointStore:
    """Atomic, compact checkpoint; source text and credentials are never stored."""

    def __init__(self, path: Path = CHECKPOINT_PATH):
        self.path = Path(path)
        self.value: dict[str, Any] = {}
        if self.path.exists():
            try:
                self.value = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                self.value = {}

    def save(self, value: Mapping[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(json.dumps(dict(value), ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        temporary.replace(self.path)
        self.value = dict(value)

    def begin(self, config: ExtractionConfig, provider: str, selected: Iterable[str]) -> dict[str, Any]:
        value = {
            "schema_version": "semantic-runner-checkpoint-v1",
            "run_id": "run:semantic-runner:" + uuid.uuid4().hex,
            "status": "running",
            "started_at": _now(),
            "updated_at": _now(),
            "provider": provider,
            "config": config.as_dict(),
            "config_fingerprint": config.fingerprint,
            "selected_task_ids": list(selected),
            "inflight_task_ids": list(selected),
            "completed_task_ids": [],
            "failed_task_ids": [],
            "failure_classifications": {},
            "metrics": {"requests": 0, "validated": 0, "persisted": 0, "retries": 0,
                        "fallback_requests": 0, "input_bytes": 0, "input_tokens": 0,
                        "output_tokens": None, "output_tokens_estimate": 0,
                        "output_tokens_unknown_requests": 0,
                        "request_elapsed_ms": [], "request_elapsed_total_ms": 0,
                        "request_elapsed_max_ms": 0,
                        "provider_failures": 0, "missing_results": 0,
                        "invalid_schema": 0, "evidence_failures": 0,
                        "ontology_failures": 0, "identity_failures": 0,
                        "provider_failure_reasons": {}, "throttling_events": 0,
                        "deferred": 0, "circuit_breaker": {}, "concurrency_changes": [],
                        "response_diagnostics": [], "wall_seconds": 0.0, "compression": []},
        }
        self.save(value)
        return value

    def update(self, **changes: Any) -> None:
        value = dict(self.value)
        value.update(changes)
        value["updated_at"] = _now()
        self.save(value)


class SourceSession:
    """Session-scoped window cache; retries never reload the same passage."""

    def __init__(self, engine: Any):
        self.engine = engine
        self.windows: dict[str, dict[str, Any]] = {}

    def window(self, task: Mapping[str, Any]) -> dict[str, Any]:
        task_id = str(task["task_id"])
        if task_id not in self.windows:
            self.windows[task_id] = make_input(self.engine, task)
        return self.windows[task_id]


class ExtractionController:
    def __init__(self, engine: Any, config: ExtractionConfig, provider: Provider, args: argparse.Namespace,
                 *, write: bool, checkpoint: CheckpointStore | None = None):
        self.engine = engine
        self.config = config
        self.provider = provider
        self.args = args
        self.write = write
        self.checkpoint = checkpoint or CheckpointStore()
        self.serializer = SharedContextSerializer()
        self.scheduler = AdaptiveMicrobatchScheduler(config, self.serializer)
        self.ontology = engine._ontology()
        self.source = SourceSession(engine)
        self.started = time.monotonic()
        self.breaker = CircuitBreaker(getattr(args, "circuit_failure_threshold", 5),
                                      getattr(args, "circuit_cooldown", 30.0))
        self.min_workers = max(1, int(getattr(args, "min_workers", 1)))
        self.max_workers = max(self.min_workers, int(getattr(args, "max_workers", args.workers)))
        self.current_workers = min(self.max_workers, max(self.min_workers, int(args.workers)))
        self.success_streak = 0
        self.metrics: dict[str, Any] = {"requests": 0, "validated": 0, "persisted": 0, "retries": 0,
                                       "fallback_requests": 0, "input_bytes": 0, "input_tokens": 0,
                                       "output_tokens": None, "output_tokens_estimate": 0,
                                       "output_tokens_unknown_requests": 0,
                                       "request_elapsed_ms": [], "request_elapsed_total_ms": 0,
                                       "request_elapsed_max_ms": 0,
                                       "provider_failures": 0, "missing_results": 0,
                                       "invalid_schema": 0, "evidence_failures": 0,
                                       "ontology_failures": 0, "identity_failures": 0,
                                       "provider_failure_reasons": {}, "throttling_events": 0,
                                       "deferred": 0, "circuit_breaker": {}, "concurrency_changes": [],
                                       "response_diagnostics": [], "compression": [], "failures": []}
        self.instructions = EXTRACTION_INSTRUCTIONS

    def _record_request_elapsed(self, started: float) -> None:
        elapsed = max(0, int((time.monotonic() - started) * 1000))
        self.metrics["request_elapsed_total_ms"] += elapsed
        self.metrics["request_elapsed_max_ms"] = max(self.metrics["request_elapsed_max_ms"], elapsed)
        if len(self.metrics["request_elapsed_ms"]) < 100:
            self.metrics["request_elapsed_ms"].append(elapsed)

    def _record_response(self, response: Any) -> None:
        diagnostic = response.get("provider_diagnostics") if isinstance(response, dict) else None
        if not isinstance(diagnostic, dict):
            diagnostic = response_diagnostics(response)
        # Diagnostics are shape-only and bounded; never retain source text.
        if len(self.metrics["response_diagnostics"]) < 50:
            self.metrics["response_diagnostics"].append(dict(diagnostic))

    def _record_failure(self, task_id: str | None, error: BaseException | str,
                        *, stage: str, fallback: bool = False) -> str:
        category = classify_failure(error) if isinstance(error, BaseException) else classify_failure(ValueError(str(error)))
        diagnostics = getattr(error, "diagnostics", None) if isinstance(error, BaseException) else None
        if isinstance(diagnostics, dict) and len(self.metrics["response_diagnostics"]) < 50:
            self.metrics["response_diagnostics"].append(dict(diagnostics))
        counter = {
            "provider_unavailable": "provider_failures",
            "transient_provider_error": "provider_failures",
            "circuit_open": "provider_failures",
            "missing_result": "missing_results",
            "invalid_schema": "invalid_schema",
            "evidence_validation": "evidence_failures",
            "ontology_validation": "ontology_failures",
            "identity_validation": "identity_failures",
        }.get(category)
        if counter:
            self.metrics[counter] += 1
        if category in {"provider_unavailable", "transient_provider_error", "circuit_open"}:
            reason, _, _ = provider_failure_info(error if isinstance(error, BaseException) else ValueError(str(error)))
            reasons = self.metrics["provider_failure_reasons"]
            reasons[reason] = int(reasons.get(reason, 0)) + 1
            if reason in {"rate_limit", "network", "usage_limit"}:
                self.metrics["throttling_events"] += 1
        self.metrics["circuit_breaker"] = self.breaker.snapshot()
        entry = {"task_id": task_id, "category": category, "stage": stage,
                 "fallback": bool(fallback), "error": str(error)[:300]}
        self.metrics["failures"].append(entry)
        return category

    def _validate(self, task: Mapping[str, Any], window: Mapping[str, Any], row: Any) -> dict[str, Any]:
        result = validate_response(task, window, row)
        passage = self.engine.adapter.get_passages([task["passage_id"]])[task["passage_id"]]
        valid, errors, _, _ = self.engine._validate_extraction(passage, result["extraction"], task["source_hash"])
        if not valid:
            raise ValueError("engine validation: " + ",".join(errors))
        return result

    def _call(self, payload: Mapping[str, Any], corrective: str | None = None) -> dict[str, Any]:
        last: BaseException | None = None
        for attempt in range(self.args.max_retries + 1):
            try:
                self.breaker.before_call()
                self.metrics["requests"] += 1
                request_started = time.monotonic()
                try:
                    result = self.provider.infer(payload, corrective_error=corrective)
                finally:
                    self._record_request_elapsed(request_started)
                self.breaker.record_success()
                self._record_response(result)
                usage = result.get("provider_usage") if isinstance(result, dict) else None
                if isinstance(usage, dict):
                    prompt_tokens = usage.get("prompt_tokens")
                    completion_tokens = usage.get("completion_tokens")
                    if isinstance(prompt_tokens, int):
                        self.metrics["input_tokens"] += prompt_tokens
                    if isinstance(completion_tokens, int):
                        self.metrics["output_tokens"] = int(self.metrics.get("output_tokens") or 0) + completion_tokens
                    else:
                        self.metrics["output_tokens_unknown_requests"] += 1
                    estimate = usage.get("completion_tokens_estimate")
                    if isinstance(estimate, int):
                        self.metrics["output_tokens_estimate"] += estimate
                return result
            except ProviderResponseError as exc:
                last = exc
                diagnostic = getattr(exc, "diagnostics", None)
                if isinstance(diagnostic, dict) and len(self.metrics["response_diagnostics"]) < 50:
                    self.metrics["response_diagnostics"].append(dict(diagnostic))
                if attempt >= self.args.max_retries:
                    break
                self.metrics["retries"] += 1
                time.sleep(backoff_seconds(attempt + 1))
            except (ProviderTransientError, ProviderUnavailable) as exc:
                last = exc
                reason, recoverable, retry_after = provider_failure_info(exc)
                self.breaker.record_failure(reason, recoverable)
                diagnostic = getattr(exc, "diagnostics", None)
                if isinstance(diagnostic, dict) and len(self.metrics["response_diagnostics"]) < 50:
                    self.metrics["response_diagnostics"].append(dict(diagnostic))
                if not recoverable or attempt >= self.args.max_retries:
                    break
                self.metrics["retries"] += 1
                time.sleep(backoff_seconds(attempt + 1, retry_after=retry_after))
        assert last is not None
        raise last

    def _single(self, task: Mapping[str, Any], window: Mapping[str, Any], reason: str | None = None) -> tuple[dict[str, Any] | None, str | None, bool]:
        payload = self.serializer.compress([window], self.ontology, instructions=self.instructions,
                                           config_fingerprint=self.config.fingerprint)
        try:
            self.metrics["fallback_requests"] += 1
            response = self._call(payload, reason)
            mapped = _index_response(response, {str(task["task_id"])})
            row = mapped.get(str(task["task_id"]))
            if row is None:
                raise ValueError("missing task result")
            return self._validate(task, window, row), None, False
        except Exception as exc:
            self._record_failure(str(task["task_id"]), exc, stage="fallback", fallback=True)
            deferred = isinstance(exc, (ProviderUnavailable, ProviderTransientError, CircuitOpenError))
            return None, f"{classify_failure(exc)}:{exc}", deferred

    def process_plan(self, plan: BatchPlan, tasks_by_id: Mapping[str, Mapping[str, Any]]) -> tuple[dict[str, dict[str, Any]], dict[str, str], dict[str, str]]:
        windows = list(plan.windows)
        payload = plan.payload
        self.metrics["input_bytes"] += int((plan.metrics or {}).get("compressed_bytes", 0) or 0)
        self.metrics["input_tokens"] += int((plan.metrics or {}).get("compressed_tokens_estimate", 0) or 0)
        self.metrics["compression"].append(plan.metrics)
        expected = {str(window["task_id"]) for window in windows}
        valid: dict[str, dict[str, Any]] = {}
        failed: dict[str, str] = {}
        deferred: dict[str, str] = {}
        try:
            response = self._call(payload)
            mapped = _index_response(response, expected)
        except Exception as exc:
            if isinstance(exc, (ProviderUnavailable, ProviderTransientError, CircuitOpenError)):
                message = f"{classify_failure(exc)}:{exc}"
                self._record_failure(None, exc, stage="batch_provider")
                return {}, {}, {task_id: "deferred:" + message for task_id in expected}
            mapped = {}
            failed = {task_id: f"{classify_failure(exc)}:{exc}" for task_id in expected}
            self._record_failure(None, exc, stage="batch_contract")

        retry_windows: list[tuple[dict[str, Any], str]] = []
        for window in windows:
            task_id = str(window["task_id"])
            task = tasks_by_id[task_id]
            row = mapped.get(task_id)
            if row is None:
                retry_windows.append((window, failed.get(task_id, "missing_result")))
                self._record_failure(task_id, failed.get(task_id, "missing_result"), stage="batch_result")
                continue
            try:
                valid[task_id] = self._validate(task, window, row)
            except Exception as exc:
                retry_windows.append((window, f"{classify_failure(exc)}:{exc}"))
                self._record_failure(task_id, exc, stage="batch_validation")

        # A bad row is retried independently; successful siblings are retained.
        for window, reason in retry_windows:
            task_id = str(window["task_id"])
            row, error, is_deferred = self._single(tasks_by_id[task_id], window, reason)
            if row is not None:
                valid[task_id] = row
                failed.pop(task_id, None)
            else:
                if is_deferred:
                    deferred[task_id] = "deferred:" + (error or "provider_unavailable")
                else:
                    failed[task_id] = error or "retry_exhausted"
        self.metrics["validated"] += len(valid)
        return valid, failed, deferred

    def persist(self, tasks_by_id: Mapping[str, Mapping[str, Any]], rows: Mapping[str, dict[str, Any]],
                failures: Mapping[str, str], deferred: Mapping[str, str] | None = None) -> None:
        for task_id, result in rows.items():
            task = tasks_by_id[task_id]
            result = dict(result)
            result["provider_metadata"] = {
                "runner": "semantic_runner_p0p1_v1",
                "provider": self.config.provider,
                "model": self.config.model,
                "config_fingerprint": self.config.fingerprint,
                "candidate_only": True,
            }
            outcome = self.engine.complete(task, result, owner=task.get("claim_owner"), claim_token=task.get("claim_token"))
            if outcome.get("status") in {"accepted", "already_completed"}:
                self.metrics["persisted"] += 1
            else:
                failures = dict(failures)
                failures[task_id] = "persistence:" + str(outcome.get("reason") or outcome.get("status"))
        for task_id, error in {**dict(failures), **dict(deferred or {})}.items():
            # Failed model work remains pending and can be retried later; no
            # failed response is promoted or marked completed.
            release(self.engine, tasks_by_id[task_id])

    def execute(self, tasks: list[dict[str, Any]]) -> dict[str, Any]:
        tasks_by_id = {str(task["task_id"]): task for task in tasks}
        windows = [self.source.window(task) for task in tasks]
        plans = self.scheduler.plan(windows, self.ontology, batch_size=self.args.batch_size,
                                    instructions=self.instructions)
        all_rows: dict[str, dict[str, Any]] = {}
        all_failures: dict[str, str] = {}
        all_deferred: dict[str, str] = {}
        attempted_plan_count = 0
        attempted_passages = 0
        plan_iterator = iter(plans)
        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            futures: dict[Any, BatchPlan] = {}

            def fill_slots() -> None:
                nonlocal attempted_plan_count, attempted_passages
                while len(futures) < self.current_workers and not self.breaker.is_open:
                    try:
                        plan = next(plan_iterator)
                    except StopIteration:
                        return
                    futures[pool.submit(self.process_plan, plan, tasks_by_id)] = plan
                    attempted_plan_count += 1
                    attempted_passages += plan.actual_passages

            fill_slots()
            stop_scheduling = False
            while futures:
                done, _ = wait(tuple(futures), return_when=FIRST_COMPLETED)
                for future in done:
                    plan = futures.pop(future)
                    try:
                        rows, failures, deferred = future.result()
                    except Exception as exc:
                        self._record_failure(None, exc, stage="worker")
                        deferred = {str(window["task_id"]): "deferred:worker_exception" for window in plan.windows}
                        rows, failures = {}, {}
                    all_rows.update(rows)
                    all_failures.update(failures)
                    all_deferred.update(deferred)
                    provider_issue = any(
                        any(token in str(value) for token in ("provider_unavailable", "transient_provider_error", "circuit_open"))
                        for value in [*failures.values(), *deferred.values()]
                    )
                    if provider_issue:
                        self.success_streak = 0
                        new_workers = max(self.min_workers, self.current_workers // 2)
                        if new_workers != self.current_workers:
                            self.metrics["concurrency_changes"].append({"from": self.current_workers, "to": new_workers,
                                                                         "reason": "provider_failure"})
                            self.current_workers = new_workers
                    elif rows:
                        self.success_streak += 1
                        if self.success_streak >= 3 and self.current_workers < self.max_workers:
                            new_workers = self.current_workers + 1
                            self.metrics["concurrency_changes"].append({"from": self.current_workers, "to": new_workers,
                                                                         "reason": "sustained_success"})
                            self.current_workers = new_workers
                            self.success_streak = 0
                if self.breaker.is_open and not stop_scheduling:
                    for remaining in plan_iterator:
                        for window in remaining.windows:
                            all_deferred[str(window["task_id"])] = "deferred:circuit_open"
                    stop_scheduling = True
                if not stop_scheduling:
                    fill_slots()
        self.metrics["deferred"] = len(all_deferred)
        self.metrics["circuit_breaker"] = self.breaker.snapshot()
        if self.write:
            self.persist(tasks_by_id, all_rows, all_failures, all_deferred)
        else:
            for task in tasks:
                if str(task["task_id"]) not in all_rows:
                    release(self.engine, task)
        return {"plans": len(plans), "attempted_plans": attempted_plan_count,
                "validated": len(all_rows), "failed": len(all_failures), "deferred": len(all_deferred),
                "rows": all_rows, "failures": all_failures, "deferred_tasks": all_deferred,
                "actual_passages": sum(plan.actual_passages for plan in plans),
                "attempted_passages": attempted_passages,
                "unattempted_passages": sum(plan.actual_passages for plan in plans) - attempted_passages,
                "configured_batch_size": self.args.batch_size,
                "active_concurrency": self.current_workers}


def _load_engine():
    from phase5b_visvarupa import Phase5BEngine, PHASE6_CONTEXT_CONFIG, _frozen_source_fingerprint
    return Phase5BEngine(config=PHASE6_CONTEXT_CONFIG), _frozen_source_fingerprint


def _make_config(args: argparse.Namespace) -> ExtractionConfig:
    return ExtractionConfig.from_environment(
        args.provider, args.model,
        max_batch_size=args.batch_size,
        max_input_tokens=args.max_input_tokens,
        max_output_tokens=args.max_output_tokens,
        context_window=args.context_window,
    )


def _write_config_report(config: ExtractionConfig, args: argparse.Namespace) -> None:
    CONFIG_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    value = {"schema_version": "semantic-runner-config-v1", "generated_at": _now(),
             "config": config.as_dict(), "config_fingerprint": config.fingerprint,
             "cli": {key: value for key, value in vars(args).items() if key not in {"api_key"}},
             "external_transmission": args.provider not in {"local"},
             "candidate_only": True}
    temporary = CONFIG_REPORT_PATH.with_name(CONFIG_REPORT_PATH.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(CONFIG_REPORT_PATH)


def _status(engine: Any, config: ExtractionConfig | None = None) -> None:
    counts, live = state(engine)
    checkpoint = CheckpointStore().value
    emit(status="ready", config_id=engine.config_id, counts=counts, live_claims=live,
         runner_config=config.as_dict() if config else None,
         config_fingerprint=config.fingerprint if config else None,
         checkpoint={key: checkpoint.get(key) for key in ("run_id", "status", "updated_at", "metrics")},
         candidate_only=True, graph_publication=False)


def _verify(engine: Any, frozen_fingerprint: Any, config: ExtractionConfig) -> dict[str, Any]:
    before = frozen_fingerprint()
    adapter_connection = engine.adapter._connect()
    try:
        adapter_ok = bool(adapter_connection.execute("PRAGMA query_only").fetchone()[0])
    finally:
        adapter_connection.close()
    connection = engine._connect()
    try:
        duplicate_tasks = connection.execute("""SELECT COUNT(*) FROM (SELECT passage_id,source_hash,COUNT(*) n
                   FROM phase5b_tasks WHERE config_id=? GROUP BY passage_id,source_hash HAVING n>1)""", (engine.config_id,)).fetchone()[0]
        invalid_valid = connection.execute("""SELECT COUNT(*) FROM phase5b_tasks t JOIN phase5b_results r ON r.result_id=t.result_id
                   WHERE t.config_id=? AND t.status='completed' AND r.validation_status!='valid'""", (engine.config_id,)).fetchone()[0]
    finally:
        connection.close()
    after = frozen_fingerprint()
    result = {"status": "pass" if before == after and adapter_ok and duplicate_tasks == 0 and invalid_valid == 0 else "fail",
              "source_freeze_matches": before == after, "source_query_only": adapter_ok,
              "duplicate_task_groups": int(duplicate_tasks), "completed_with_invalid_result": int(invalid_valid),
              "config_fingerprint": config.fingerprint, "graph_publication": False, "generated_at": _now()}
    emit(**result)
    return result


def _benchmark(engine: Any, frozen_fingerprint: Any, args: argparse.Namespace, config: ExtractionConfig) -> int:
    if args.provider != "local" and not args.allow_remote:
        raise RuntimeError("benchmarking this provider transmits source text; supply --allow-remote")
    provider = make_provider(config, timeout=args.timeout, executable=args.codex)
    health = provider.health_check()
    emit(provider_health=health)
    initial, live = state(engine)
    tasks = pending(engine, args.limit, args.all_sections)
    if not tasks:
        raise RuntimeError("No eligible pending passages")
    controller = ExtractionController(engine, config, provider, args, write=False)
    before = frozen_fingerprint()
    result = controller.execute(tasks)
    unchanged = before == frozen_fingerprint()
    report = {"schema_version": "semantic-runner-benchmark-v1", "generated_at": _now(),
              "provider": config.provider, "model": config.model, "config_fingerprint": config.fingerprint,
              "requested": len(tasks), "actual_passages": result["actual_passages"],
              "attempted_passages": result["attempted_passages"],
              "unattempted_passages": result["unattempted_passages"],
              "validated": result["validated"], "failed": result["failed"], "deferred": result["deferred"],
              "configured_batch_size": args.batch_size, "workers": args.workers,
              "wall_seconds": round(time.monotonic() - controller.started, 3),
              "validated_passages_per_minute": round(result["validated"] * 60 / max(0.001, time.monotonic() - controller.started), 3),
              "initial_queue": initial, "initial_live_claims": live,
              "metrics": controller.metrics, "source_freeze_matches": unchanged,
              "production_writes": 0, "graph_publication": False,
              "quality_note": "Candidate-only; semantic precision/recall require an independently reviewed reference set.",
              "dry_schedule_sweep": {str(size): len(controller.scheduler.plan([controller.source.window(task) for task in tasks], controller.ontology, batch_size=size)) for size in (1, 5, 10, 20, 40)}}
    BENCHMARK_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    BENCHMARK_REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    emit(**report)
    if not unchanged:
        raise RuntimeError("Frozen source integrity changed during benchmark")
    if result["deferred"] or result["unattempted_passages"]:
        return 2
    return 0 if not result["failed"] else 1


def _run(engine: Any, frozen_fingerprint: Any, args: argparse.Namespace, config: ExtractionConfig,
         *, resume: bool = False) -> int:
    if args.provider != "local" and not args.allow_remote:
        raise RuntimeError("remote source transmission requires --allow-remote")
    if not args.confirm_exclusive:
        raise RuntimeError("stop other extraction writers and supply --confirm-exclusive")
    if not args.confirm_compatible:
        raise RuntimeError("compare model/prompt quality first and supply --confirm-compatible")
    provider = make_provider(config, timeout=args.timeout, executable=args.codex)
    health = provider.health_check()
    emit(provider_health=health)
    counts, live = state(engine)
    if counts.get("claimed", 0):
        if not args.recover_expired:
            raise RuntimeError("claimed tasks remain; reconcile the historical 480 before --recover-expired")
        with exclusive(engine.db_path):
            recovered = engine.recover_expired()
        emit(recovered_expired=recovered)
    target = args.limit if args.limit is not None else None
    completed_this_run = 0
    checkpoint = CheckpointStore()
    selected_for_checkpoint: list[str] = []
    owner = "semantic-runner:" + uuid.uuid4().hex
    before = frozen_fingerprint()
    started = time.monotonic()
    run_status = "complete"
    try:
        while target is None or completed_this_run < target:
            need = min(args.prefetch, target - completed_this_run) if target is not None else args.prefetch
            selected = pending(engine, max(1, need), args.all_sections)
            if not selected:
                break
            with exclusive(engine.db_path):
                claimed = engine.claim(batch_id=BATCH, passage_ids=[row["passage_id"] for row in selected],
                                       limit=len(selected), owner=owner, lease_seconds=max(1800, args.timeout + 600))
            if not claimed:
                raise RuntimeError("No requested tasks claimed; check competing writers")
            selected_for_checkpoint.extend(str(row["task_id"]) for row in claimed)
            checkpoint.begin(config, args.provider, selected_for_checkpoint)
            controller = ExtractionController(engine, config, provider, args, write=True, checkpoint=checkpoint)
            try:
                outcome = controller.execute(claimed)
                completed_this_run += int(outcome["validated"])
                metrics = dict(controller.metrics)
                metrics["wall_seconds"] = round(time.monotonic() - started, 3)
                checkpoint.update(status="running", inflight_task_ids=[],
                                  completed_task_ids=list(outcome["rows"]), failed_task_ids=list(outcome["failures"]),
                                  deferred_task_ids=list(outcome.get("deferred_tasks") or {}),
                                  metrics=metrics)
                emit(completed_this_run=completed_this_run, actual_passages=outcome["actual_passages"],
                     attempted_passages=outcome["attempted_passages"],
                     unattempted_passages=outcome["unattempted_passages"],
                     validated=outcome["validated"], failed=outcome["failed"], deferred=outcome["deferred"],
                     validated_per_minute=round(completed_this_run * 60 / max(0.001, time.monotonic() - started), 3),
                     configured_batch_size=args.batch_size)
                if outcome["validated"] == 0:
                    emit(note="no passages validated; stopping to preserve pending tasks",
                         failure_count=outcome["failed"], deferred_count=outcome["deferred"], graph_publication=False)
                    if outcome["deferred"]:
                        run_status = "paused_provider"
                    break
                if outcome["deferred"]:
                    run_status = "paused_provider"
                    break
            except BaseException:
                for task in claimed:
                    release(engine, task)
                raise
            if args.limit is None and not args.until_complete:
                break
    except KeyboardInterrupt:
        run_status = "interrupted"
        checkpoint.update(status=run_status, inflight_task_ids=[])
        raise
    except BaseException as exc:
        run_status = "failed"
        checkpoint.update(status=run_status, inflight_task_ids=[], error=f"{type(exc).__name__}: {exc}")
        raise
    finally:
        after = frozen_fingerprint()
        if before != after:
            checkpoint.update(status="failed", inflight_task_ids=[], error="frozen_source_changed")
            raise RuntimeError("Frozen source changed during run")
        final, final_live = state(engine)
        checkpoint.update(status=run_status, inflight_task_ids=[], completed_this_run=completed_this_run,
                          final_queue=final, final_live_claims=final_live)
        emit(finished_this_invocation=completed_this_run, queue=final, live_claims=final_live,
             source_freeze_matches=True, graph_publication=False, candidate_only=True)
    return 2 if run_status == "paused_provider" else 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("status", "benchmark", "run", "resume", "verify", "pilot"))
    parser.add_argument("--provider", default="codex", choices=("codex", "groq", "openai", "openai-compatible", "local"))
    parser.add_argument("--model")
    parser.add_argument("--codex", default="codex")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--min-workers", type=int, default=1)
    parser.add_argument("--max-workers", type=int, default=8)
    parser.add_argument("--batch-size", type=int, default=10)
    parser.add_argument("--prefetch", type=int, default=40)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--until-complete", action="store_true")
    parser.add_argument("--all-sections", action="store_true")
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--max-retries", type=int, default=2)
    parser.add_argument("--circuit-failure-threshold", type=int, default=5)
    parser.add_argument("--circuit-cooldown", type=float, default=30.0)
    parser.add_argument("--max-input-tokens", type=int, default=24000)
    parser.add_argument("--max-output-tokens", type=int, default=1800)
    parser.add_argument("--context-window", type=int, default=32768)
    parser.add_argument("--allow-remote", action="store_true")
    parser.add_argument("--confirm-exclusive", action="store_true")
    parser.add_argument("--confirm-compatible", action="store_true")
    parser.add_argument("--recover-expired", action="store_true")
    parser.add_argument("--pilot-output", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    provider = "openai_compatible" if args.provider == "openai-compatible" else args.provider
    args.provider = provider
    if not 1 <= args.workers <= 8:
        parser.error("workers must be 1..8")
    if not 1 <= args.min_workers <= args.max_workers <= 8:
        parser.error("min-workers and max-workers must satisfy 1 <= min <= max <= 8")
    if not args.min_workers <= args.workers <= args.max_workers:
        parser.error("workers must be within min-workers..max-workers")
    if not 1 <= args.batch_size <= 40:
        parser.error("batch-size must be 1..40")
    if not 1 <= args.prefetch <= 500:
        parser.error("prefetch must be 1..500")
    if args.limit is not None and args.limit < 1:
        parser.error("limit must be positive")
    if args.timeout < 30 or args.max_retries < 0:
        parser.error("timeout must be >=30 and max-retries nonnegative")
    if args.circuit_failure_threshold < 1 or args.circuit_cooldown < 0:
        parser.error("circuit-failure-threshold must be positive and circuit-cooldown nonnegative")
    if args.until_complete and (args.command != "run" or args.limit is not None):
        parser.error("--until-complete is run-only and cannot be combined with --limit")
    if args.command == "pilot":
        parser.error("pilot is retained only for compatibility; use benchmark for a non-writing run")
    from phase5b_visvarupa import PHASE6_CONTEXT_CONFIG
    engine, frozen_fingerprint = _load_engine()
    config = _make_config(args)
    _write_config_report(config, args)
    if args.command == "status":
        _status(engine, config)
        return 0
    if args.command == "verify":
        return 0 if _verify(engine, frozen_fingerprint, config)["status"] == "pass" else 1
    if args.command == "benchmark":
        return _benchmark(engine, frozen_fingerprint, args, config)
    if args.command == "resume":
        checkpoint = CheckpointStore().value
        if not checkpoint:
            raise RuntimeError("No semantic runner checkpoint exists to resume")
        saved = checkpoint.get("config") or {}
        args.provider = str(saved.get("provider") or args.provider)
        if not args.model and saved.get("model"):
            args.model = saved["model"]
        config = _make_config(args)
    return _run(engine, frozen_fingerprint, args, config, resume=args.command == "resume")


if __name__ == "__main__":
    raise SystemExit(main())
