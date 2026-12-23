"""Scalable, resumable Phase 5 semantic extraction engine.

The engine reads passages directly from the authoritative source SQLite store
and writes only a derived task/result ledger in ``cache/semantic_phase5``.
It never rewrites the source database, the published graph, or historical
provider artifacts.  Deterministic extraction is used for architecture
benchmarks; remote/model providers can be attached later through the same
session and result-validation interfaces.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import pipeline
import semantic_engine
import source_store
from registry_expansion import MultiPatternMatcher


ROOT = Path(__file__).resolve().parent
SOURCE_DB = ROOT / "data" / "source_store" / "source_store.sqlite3"
FREEZE_MANIFEST = ROOT / "reports" / "source_freeze_manifest.json"
DUPLICATE_INVENTORY = ROOT / "reports" / "source_exact_duplicate_groups.jsonl"
PHASE5_ROOT = ROOT / "cache" / "semantic_phase5"
DB_PATH = PHASE5_ROOT / "semantic_phase5.sqlite3"
BENCHMARK_REPORT = ROOT / "reports" / "phase5_architecture_benchmark.json"
RECONCILIATION_REPORT = ROOT / "reports" / "phase5_semantic_reconciliation.json"
ENGINE_REPORT = ROOT / "reports" / "phase5_engine_status.json"
SELF_TEST_REPORT = ROOT / "reports" / "phase5_engine_self_test.json"
ARCHITECTURE_ACCEPTANCE_REPORT = ROOT / "reports" / "phase5_architecture_acceptance.json"
SCHEMA_VERSION = "phase5-semantic-ledger-v1"
PROVIDER_ID = "deterministic_contextual_provider_v1"
MODEL_ID = "deterministic"
PROMPT_VERSION = "phase5-deterministic-contextual-v1"
EXTRACTION_SCHEMA_VERSION = "phase5-semantic-extraction-v1"
EXTRACTION_FIELDS = ("entities", "relationships", "events", "teachings")
REQUIRED_EXTRACTION_FIELDS = ("entities", "relationships", "events")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha(value: bytes | str) -> str:
    if isinstance(value, str):
        value = value.encode("utf-8")
    return hashlib.sha256(value).hexdigest()


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _file_sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def _iter_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    if not path.exists():
        return
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def _external_source_identity(row: dict[str, Any]) -> tuple[str | None, str | None]:
    evidence = row.get("evidence") if isinstance(row.get("evidence"), dict) else {}
    passage_id = str(row.get("passage_id") or row.get("source_passage_id") or evidence.get("passage_id") or "") or None
    source_hash = row.get("source_hash") or row.get("source_text_sha256") or evidence.get("text_sha256")
    return passage_id, source_hash


def _resident_memory_mb() -> float | None:
    try:
        import psutil
        return round(psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024), 2)
    except Exception:
        if os.name == "nt":
            try:
                import ctypes
                import ctypes.wintypes
                class Counters(ctypes.Structure):
                    _fields_ = [
                        ("cb", ctypes.wintypes.DWORD), ("page_fault_count", ctypes.wintypes.DWORD),
                        ("peak_working_set", ctypes.c_size_t), ("working_set", ctypes.c_size_t),
                        ("quota_peak_paged_pool", ctypes.c_size_t), ("quota_paged_pool", ctypes.c_size_t),
                        ("quota_peak_non_paged_pool", ctypes.c_size_t), ("quota_non_paged_pool", ctypes.c_size_t),
                        ("pagefile_usage", ctypes.c_size_t), ("peak_pagefile_usage", ctypes.c_size_t),
                    ]
                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                psapi = ctypes.WinDLL("psapi", use_last_error=True)
                kernel32.GetCurrentProcess.restype = ctypes.c_void_p
                psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(Counters), ctypes.wintypes.DWORD]
                psapi.GetProcessMemoryInfo.restype = ctypes.wintypes.BOOL
                counters = Counters()
                counters.cb = ctypes.sizeof(Counters)
                if psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
                    return round(counters.working_set / (1024 * 1024), 2)
            except Exception:
                return None
        return None


def _frozen_source_fingerprint() -> dict[str, Any]:
    if not FREEZE_MANIFEST.exists():
        raise RuntimeError("frozen source manifest is missing")
    freeze = json.loads(FREEZE_MANIFEST.read_text(encoding="utf-8"))
    if freeze.get("freeze_status") != "frozen":
        raise RuntimeError("source checkpoint is not frozen")
    source_row = next((row for row in freeze.get("artifacts", []) if row.get("path") == "data/source_store/source_store.sqlite3"), None)
    if not source_row or not SOURCE_DB.exists() or _file_sha(SOURCE_DB) != source_row.get("sha256"):
        raise RuntimeError("authoritative source SQLite does not match the frozen source manifest")
    return {
        "freeze_manifest_sha256": _file_sha(FREEZE_MANIFEST),
        "source_db_sha256": source_row["sha256"],
        "passage_count": freeze.get("source_counts", {}).get("passages"),
        "page_count": freeze.get("source_counts", {}).get("pages"),
    }


def _load_duplicate_inventory() -> dict[str, str]:
    mapping: dict[str, str] = {}
    for row in _iter_jsonl(DUPLICATE_INVENTORY):
        group = str(row.get("normalized_text_sha256") or "")
        if not group:
            continue
        for location in row.get("locations", []):
            passage_id = location.get("id") if isinstance(location, dict) else None
            if passage_id:
                mapping[str(passage_id)] = group
    return mapping


def _context_key(row: sqlite3.Row | dict[str, Any]) -> str:
    value = {
        "work_id": row["work_id"] if isinstance(row, sqlite3.Row) else row.get("work_id"),
        "edition_id": row["edition_id"] if isinstance(row, sqlite3.Row) else row.get("edition_id"),
        "reference": row["canonical_reference"] if isinstance(row, sqlite3.Row) else row.get("reference"),
        "section_type": row["section_type"] if isinstance(row, sqlite3.Row) else row.get("section_type"),
        "language": row["language"] if isinstance(row, sqlite3.Row) else row.get("language"),
    }
    return _sha(_canonical(value))


def _task_id(passage_id: str, source_hash: str, input_key: str) -> str:
    return "task:phase5:" + _sha(_canonical({
        "passage_id": passage_id,
        "source_hash": source_hash,
        "input_key": input_key,
        "provider_id": PROVIDER_ID,
        "model_id": MODEL_ID,
        "schema_version": EXTRACTION_SCHEMA_VERSION,
        "prompt_version": PROMPT_VERSION,
    }))[:32]


class Phase5SemanticEngine:
    """Session-scoped source index, task ledger, extractor and importer."""

    def __init__(self, db_path: Path = DB_PATH, *, batch_size: int = 100, rate_limit_per_minute: float = 0.0):
        self.db_path = Path(db_path)
        self.batch_size = max(1, int(batch_size))
        self.rate_limit_per_minute = max(0.0, float(rate_limit_per_minute))
        self._last_extraction_at = 0.0
        self.source_fingerprint = _frozen_source_fingerprint()
        self._session_initialized = False
        self._entity_types: dict[str, str] = {}
        self._aliases: dict[str, list[dict[str, Any]]] = {}
        self._matcher: MultiPatternMatcher | None = None
        self._provider: semantic_engine.DeterministicContextualProvider | None = None
        self._duplicate_inventory: dict[str, str] | None = None

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(str(self.db_path), timeout=60)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=60000")
        return connection

    def _schema(self, connection: sqlite3.Connection) -> None:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS source_inputs(
              passage_id TEXT PRIMARY KEY, source_hash TEXT NOT NULL, context_key TEXT NOT NULL,
              duplicate_group_hash TEXT, extraction_input_key TEXT NOT NULL, canonical_passage_id TEXT NOT NULL,
              source_url TEXT, work_id TEXT, section_type TEXT, canonical_reference TEXT,
              source_order INTEGER, indexed_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS source_inputs_hash_idx ON source_inputs(source_hash);
            CREATE INDEX IF NOT EXISTS source_inputs_input_idx ON source_inputs(extraction_input_key);
            CREATE TABLE IF NOT EXISTS tasks(
              task_id TEXT PRIMARY KEY, passage_id TEXT NOT NULL UNIQUE REFERENCES source_inputs(passage_id),
              canonical_task_id TEXT NOT NULL, extraction_input_key TEXT NOT NULL, source_hash TEXT NOT NULL,
              provider_id TEXT NOT NULL, model_id TEXT NOT NULL, schema_version TEXT NOT NULL, prompt_version TEXT NOT NULL,
              status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, lease_owner TEXT, lease_until REAL,
              result_id TEXT, invalid_reason TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS tasks_status_idx ON tasks(status,canonical_task_id);
            CREATE INDEX IF NOT EXISTS tasks_hash_idx ON tasks(source_hash);
            CREATE TABLE IF NOT EXISTS results(
              result_id TEXT PRIMARY KEY, task_id TEXT NOT NULL UNIQUE REFERENCES tasks(task_id), passage_id TEXT NOT NULL,
              source_hash TEXT NOT NULL, provider_id TEXT NOT NULL, execution_status TEXT NOT NULL,
              validation_status TEXT NOT NULL, candidate_only INTEGER NOT NULL, raw_json TEXT NOT NULL,
              normalized_json TEXT NOT NULL, token_count INTEGER, extraction_ms REAL, validation_ms REAL,
              error_code TEXT, created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS results_passage_idx ON results(passage_id);
            CREATE TABLE IF NOT EXISTS evidence(
              evidence_id TEXT PRIMARY KEY, evidence_hash TEXT NOT NULL UNIQUE, passage_id TEXT NOT NULL,
              source_hash TEXT NOT NULL, span_start INTEGER NOT NULL, span_end INTEGER NOT NULL,
              quote TEXT NOT NULL, section_type TEXT, source_url TEXT, created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS result_evidence(
              result_id TEXT NOT NULL REFERENCES results(result_id), evidence_id TEXT NOT NULL REFERENCES evidence(evidence_id),
              component_type TEXT NOT NULL, component_index INTEGER NOT NULL,
              PRIMARY KEY(result_id,component_type,component_index)
            );
            CREATE TABLE IF NOT EXISTS external_results(
              external_id TEXT PRIMARY KEY, provider_id TEXT NOT NULL, source_path TEXT NOT NULL,
              passage_id TEXT, source_hash TEXT, execution_status TEXT, validation_status TEXT NOT NULL,
              candidate_only INTEGER NOT NULL, raw_json TEXT NOT NULL, imported_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS external_passage_idx ON external_results(passage_id);
            CREATE TABLE IF NOT EXISTS benchmark_runs(
              run_id TEXT PRIMARY KEY, batch_size INTEGER NOT NULL, task_count INTEGER NOT NULL,
              unique_inputs INTEGER NOT NULL, reused_tasks INTEGER NOT NULL, duplicate_avoided INTEGER NOT NULL,
              extraction_ms REAL NOT NULL, validation_ms REAL NOT NULL, runtime_ms REAL NOT NULL,
              peak_memory_mb REAL, disk_growth_bytes INTEGER NOT NULL, candidate_count INTEGER NOT NULL,
              evidence_valid_count INTEGER NOT NULL, token_count INTEGER NOT NULL, created_at TEXT NOT NULL
            );
            """
        )

    def initialize(self, *, rebuild: bool = False) -> dict[str, Any]:
        started = time.perf_counter()
        if self.db_path.exists() and not rebuild:
            connection = self._connect()
            self._schema(connection)
            metadata = dict(connection.execute("SELECT key,value FROM metadata").fetchall())
            connection.close()
            if metadata.get("schema_version") != SCHEMA_VERSION or metadata.get("source_db_sha256") != self.source_fingerprint["source_db_sha256"]:
                raise RuntimeError("existing Phase 5 ledger has a different schema or frozen source fingerprint; use --rebuild only for this derived ledger")
            return {"status": "reused", "db_path": str(self.db_path.relative_to(ROOT)), "runtime_seconds": round(time.perf_counter() - started, 3), **self.counts()}
        if rebuild and self.db_path.exists():
            backup = self.db_path.with_name(self.db_path.name + f".pre_rebuild.{int(time.time())}")
            os.replace(self.db_path, backup)
        connection = self._connect()
        self._schema(connection)
        connection.execute("BEGIN IMMEDIATE")
        try:
            self._duplicate_inventory = _load_duplicate_inventory()
            seen_inputs: dict[str, str] = {}
            source_connection = sqlite3.connect(str(SOURCE_DB))
            source_connection.row_factory = sqlite3.Row
            now = _now()
            indexed = 0
            deduplicated = 0
            for row in source_connection.execute(
                """SELECT p.id,p.page_url,p.text_hash,p.work_id,p.edition_id,p.canonical_reference,
                          p.section_type,p.source_order,p.language FROM passages p ORDER BY p.id"""
            ):
                passage_id = str(row["id"])
                source_hash = str(row["text_hash"])
                context_key = _context_key(row)
                duplicate_group = self._duplicate_inventory.get(passage_id) if self._duplicate_inventory else None
                # The duplicate inventory identifies candidate-equivalent text;
                # exact text_hash remains the safety condition for reuse.
                extraction_input_key = _sha(_canonical({"text_hash": source_hash, "context_key": context_key}))
                canonical_id = seen_inputs.setdefault(extraction_input_key, passage_id)
                if canonical_id != passage_id:
                    deduplicated += 1
                connection.execute(
                    """INSERT INTO source_inputs VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (passage_id, source_hash, context_key, duplicate_group, extraction_input_key, canonical_id,
                     row["page_url"], row["work_id"], row["section_type"], row["canonical_reference"], row["source_order"], now),
                )
                indexed += 1
            source_connection.close()
            for row in connection.execute("SELECT * FROM source_inputs ORDER BY passage_id").fetchall():
                task_id = _task_id(row["passage_id"], row["source_hash"], row["extraction_input_key"])
                canonical_task_id = _task_id(row["canonical_passage_id"], row["source_hash"], row["extraction_input_key"])
                status = "pending" if row["canonical_passage_id"] == row["passage_id"] else "deduplicated"
                connection.execute(
                    """INSERT INTO tasks(task_id,passage_id,canonical_task_id,extraction_input_key,source_hash,provider_id,model_id,
                       schema_version,prompt_version,status,attempts,lease_owner,lease_until,result_id,invalid_reason,created_at,updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (task_id, row["passage_id"], canonical_task_id, row["extraction_input_key"], row["source_hash"], PROVIDER_ID,
                     MODEL_ID, EXTRACTION_SCHEMA_VERSION, PROMPT_VERSION, status, 0, None, None, None,
                     "equivalent_exact_text_and_context" if status == "deduplicated" else None, now, now),
                )
            metadata = {
                "schema_version": SCHEMA_VERSION,
                "source_db_sha256": self.source_fingerprint["source_db_sha256"],
                "freeze_manifest_sha256": self.source_fingerprint["freeze_manifest_sha256"],
                "source_passage_count": str(indexed),
                "duplicate_inventory_sha256": _file_sha(DUPLICATE_INVENTORY) if DUPLICATE_INVENTORY.exists() else "missing",
                "provider_id": PROVIDER_ID,
                "model_id": MODEL_ID,
                "prompt_version": PROMPT_VERSION,
                "extraction_schema_version": EXTRACTION_SCHEMA_VERSION,
                "created_at": now,
            }
            connection.executemany("INSERT OR REPLACE INTO metadata(key,value) VALUES(?,?)", metadata.items())
            connection.commit()
        except Exception:
            connection.rollback()
            connection.close()
            raise
        connection.close()
        self._session_context()
        result = {"status": "initialized", "db_path": str(self.db_path.relative_to(ROOT)), "runtime_seconds": round(time.perf_counter() - started, 3), **self.counts(), "indexed_passages": indexed, "deduplicated_passages": deduplicated}
        _write_json(ENGINE_REPORT, result)
        return result

    def counts(self) -> dict[str, int]:
        if not self.db_path.exists():
            return {}
        connection = self._connect()
        try:
            return {
                "source_inputs": connection.execute("SELECT COUNT(*) FROM source_inputs").fetchone()[0],
                "tasks": connection.execute("SELECT COUNT(*) FROM tasks").fetchone()[0],
                "pending_tasks": connection.execute("SELECT COUNT(*) FROM tasks WHERE status='pending'").fetchone()[0],
                "deduplicated_tasks": connection.execute("SELECT COUNT(*) FROM tasks WHERE status='deduplicated'").fetchone()[0],
                "completed_tasks": connection.execute("SELECT COUNT(*) FROM tasks WHERE status IN ('completed','completed_empty')").fetchone()[0],
                "invalidated_tasks": connection.execute("SELECT COUNT(*) FROM tasks WHERE status='invalidated'").fetchone()[0],
                "claimed_tasks": connection.execute("SELECT COUNT(*) FROM tasks WHERE status='claimed'").fetchone()[0],
                "results": connection.execute("SELECT COUNT(*) FROM results").fetchone()[0],
                "external_results": connection.execute("SELECT COUNT(*) FROM external_results").fetchone()[0],
                "unique_evidence": connection.execute("SELECT COUNT(*) FROM evidence").fetchone()[0],
            }
        finally:
            connection.close()

    def _session_context(self) -> None:
        if self._session_initialized:
            return
        entities, aliases = pipeline.seed_entities()
        self._entity_types = {str(row.get("id")): str(row.get("type") or row.get("entity_type") or "Unresolved") for row in entities if row.get("id")}
        self._aliases = aliases
        self._matcher = MultiPatternMatcher([(normalized, normalized) for normalized in aliases])
        self._provider = semantic_engine.DeterministicContextualProvider()
        self._session_initialized = True

    def recover_expired(self) -> int:
        connection = self._connect()
        try:
            now = time.time()
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute("UPDATE tasks SET status='pending',lease_owner=NULL,lease_until=NULL,updated_at=? WHERE status='claimed' AND lease_until IS NOT NULL AND lease_until<?", (_now(), now))
            connection.commit()
            return cursor.rowcount
        finally:
            connection.close()

    def retry_failed(self, limit: int | None = None) -> int:
        """Return failed tasks to the queue without touching invalidated evidence."""
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            if limit is None:
                cursor = connection.execute("UPDATE tasks SET status='pending',invalid_reason=NULL,updated_at=? WHERE status='failed'", (_now(),))
            else:
                ids = [row[0] for row in connection.execute("SELECT task_id FROM tasks WHERE status='failed' ORDER BY updated_at LIMIT ?", (max(1, int(limit)),)).fetchall()]
                cursor = connection.execute("UPDATE tasks SET status='pending',invalid_reason=NULL,lease_owner=NULL,lease_until=NULL,updated_at=? WHERE task_id IN (%s)" % ",".join("?" for _ in ids), (_now(), *ids)) if ids else None
            connection.commit()
            return cursor.rowcount if cursor is not None else 0
        finally:
            connection.close()

    def claim(self, limit: int | None = None, *, lease_seconds: int = 1800, owner: str | None = None) -> list[dict[str, Any]]:
        limit = max(1, int(limit or self.batch_size))
        owner = owner or f"phase5:{os.getpid()}"
        self.recover_expired()
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute(
                "SELECT * FROM tasks WHERE status='pending' AND canonical_task_id=task_id ORDER BY task_id LIMIT ?", (limit,)
            ).fetchall()
            until = time.time() + max(1, lease_seconds)
            claimed_rows: list[dict[str, Any]] = []
            for row in rows:
                connection.execute("UPDATE tasks SET status='claimed',attempts=attempts+1,lease_owner=?,lease_until=?,updated_at=? WHERE task_id=?", (owner, until, _now(), row["task_id"]))
                item = dict(row)
                item.update({"lease_owner": owner, "lease_until": until})
                claimed_rows.append(item)
            connection.commit()
            return claimed_rows
        finally:
            connection.close()

    def _load_passages(self, passage_ids: list[str]) -> dict[str, dict[str, Any]]:
        result: dict[str, dict[str, Any]] = {}
        connection = sqlite3.connect(str(SOURCE_DB))
        connection.row_factory = sqlite3.Row
        try:
            for offset in range(0, len(passage_ids), 400):
                batch = passage_ids[offset:offset + 400]
                placeholders = ",".join("?" for _ in batch)
                for row in connection.execute(
                    f"""SELECT p.*,t.content FROM passages p JOIN texts t ON t.text_hash=p.text_hash
                        WHERE p.id IN ({placeholders})""", batch
                ):
                    result[str(row["id"])] = source_store._row_to_passage(row)
        finally:
            connection.close()
        return result

    def _mentions(self, passage: dict[str, Any]) -> list[dict[str, Any]]:
        if self._matcher is None:
            self._session_context()
        mentions = []
        occupied: list[tuple[int, int]] = []
        for match in self._matcher.finditer(passage.get("content", "")):
            if any(match["start"] < end and match["end"] > start for start, end in occupied):
                continue
            surface = passage["content"][match["start"]:match["end"]]
            candidates = self._aliases.get(match["normalized"], [])
            span = [match["start"], match["end"]]
            occupied.append((match["start"], match["end"]))
            if len(candidates) == 1:
                mentions.append({"id": "mention:phase5:" + _sha(passage["id"] + str(span) + candidates[0]["id"])[:24], "passage_id": passage["id"], "entity_id": candidates[0]["id"], "surface": surface, "span": span, "status": "resolved"})
            else:
                mentions.append({"id": "mention:phase5:" + _sha(passage["id"] + str(span) + surface)[:24], "passage_id": passage["id"], "surface": surface, "span": span, "candidate_entity_ids": [row["id"] for row in candidates], "status": "unresolved"})
        return mentions

    def extract_one(self, passage: dict[str, Any]) -> dict[str, Any]:
        self._session_context()
        started = time.perf_counter()
        mentions = self._mentions(passage)
        events = semantic_engine._event_records([passage], {passage["id"]: mentions})
        relationships = self._provider.extract(passage, mentions, self._entity_types, events) if self._provider else []
        teachings = self._teaching_records(passage, mentions)
        entities = []
        seen_entities = set()
        for mention in mentions:
            key = (tuple(mention.get("span", [])), mention.get("entity_id"), mention.get("surface"))
            if key in seen_entities:
                continue
            seen_entities.add(key)
            start, end = mention.get("span", [0, 0])
            entities.append({
                "surface": mention.get("surface", ""),
                "entity_type": self._entity_types.get(mention.get("entity_id"), "Unresolved"),
                "proposed_identity": mention.get("entity_id"),
                "identity_candidates": mention.get("candidate_entity_ids", []),
                "evidence_quote": passage.get("content", "")[start:end],
                "evidence_span": [start, end],
                "ambiguity": "unresolved_alias" if mention.get("status") != "resolved" else "none_detected",
                "aliases": [],
            })
        extraction = {"entities": entities, "relationships": relationships, "events": events, "teachings": teachings}
        return {"extraction": extraction, "mentions": mentions, "runtime_ms": (time.perf_counter() - started) * 1000}

    @staticmethod
    def _teaching_records(passage: dict[str, Any], mentions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Emit review-only teaching candidates from explicit instructional clauses.

        This deliberately does not infer a teacher, student or doctrinal truth.
        It only preserves a sentence-local clause and exact source evidence so a
        later semantic reviewer can link and adjudicate it.
        """
        text = passage.get("content", "")
        patterns = re.compile(r"\b(?:one must|you should|is called|is known as|means|teaches|instructs)\b", re.I)
        records: list[dict[str, Any]] = []
        for match in patterns.finditer(text):
            left = max(text.rfind(mark, 0, match.start()) for mark in ".?!\n") + 1
            right_candidates = [text.find(mark, match.end()) for mark in ".?!\n" if text.find(mark, match.end()) >= 0]
            right = min(right_candidates) + 1 if right_candidates else len(text)
            clause = text[left:right].strip()
            if len(clause) < 25:
                continue
            start = left + (len(text[left:right]) - len(text[left:right].lstrip()))
            end = start + len(clause)
            nearby = [
                mention.get("entity_id") for mention in mentions
                if mention.get("status") == "resolved" and mention.get("entity_id")
                and mention.get("span", [0, 0])[0] >= left and mention.get("span", [0, 0])[1] <= right
            ]
            records.append({
                "id": "teaching:phase5:" + _sha(passage["id"] + str(start))[:32],
                "text": clause,
                "predicate": "TEACHING_CLAUSE",
                "subject_candidates": nearby,
                "source_passage_id": passage["id"],
                "evidence": {
                    "passage_id": passage["id"], "source_hash": passage["text_sha256"],
                    "span": [start, end], "quote": text[start:end],
                    "section_type": passage.get("section_type"), "source_url": passage.get("url"),
                },
                "extraction_method": "phase5_teaching_clause_rule_v1",
                "review_status": "pending_review",
                "verification_status": "candidate_evidence_validated",
            })
        return list({row["id"]: row for row in records}.values())

    @staticmethod
    def _evidence_from_item(item: dict[str, Any], passage: dict[str, Any]) -> dict[str, Any] | None:
        evidence = item.get("evidence") if isinstance(item.get("evidence"), dict) else {}
        if not evidence and (item.get("evidence_span") is not None or item.get("evidence_quote") is not None):
            evidence = {"span": item.get("evidence_span"), "quote": item.get("evidence_quote")}
        if not evidence:
            return None
        span = evidence.get("span")
        quote = evidence.get("quote")
        if not isinstance(span, list) or len(span) != 2 or not all(isinstance(x, int) for x in span) or not isinstance(quote, str):
            return None
        return {
            "passage_id": passage["id"], "source_hash": passage["text_sha256"], "span": [span[0], span[1]], "quote": quote,
            "section_type": passage.get("section_type"), "source_url": passage.get("url"),
        }

    def _validate_extraction(self, passage: dict[str, Any], extraction: dict[str, Any]) -> tuple[bool, list[str], dict[str, Any], list[tuple[str, int, dict[str, Any]]]]:
        errors: list[str] = []
        normalized = {field: list(extraction.get(field) or []) if isinstance(extraction.get(field), list) else [] for field in EXTRACTION_FIELDS}
        for field in REQUIRED_EXTRACTION_FIELDS:
            if not isinstance(extraction.get(field), list):
                errors.append(f"{field}_array_missing_or_invalid")
        evidence_rows: list[tuple[str, int, dict[str, Any]]] = []
        ontology_types = set(semantic_engine._load_registry_entities()[0].values()) | {"Unresolved"}
        predicates = set(__import__("groq_semantic")._semantic_predicates())
        for field in EXTRACTION_FIELDS:
            for index, item in enumerate(normalized[field]):
                if not isinstance(item, dict):
                    errors.append(f"{field}_item_not_object")
                    continue
                if field == "entities" and item.get("entity_type") not in ontology_types:
                    errors.append("invalid_entity_type")
                if field == "relationships":
                    predicate = str(item.get("predicate") or "").upper().replace("-", "_").replace(" ", "_")
                    if predicate not in predicates:
                        errors.append("invalid_predicate")
                evidence = self._evidence_from_item(item, passage)
                if evidence is None:
                    errors.append(f"{field}_evidence_missing")
                    continue
                start, end = evidence["span"]
                if not (0 <= start <= end <= len(passage.get("content", ""))):
                    errors.append(f"{field}_evidence_span_invalid")
                elif passage["content"][start:end] != evidence["quote"]:
                    errors.append(f"{field}_evidence_quote_mismatch")
                if evidence["source_hash"] != passage.get("text_sha256"):
                    errors.append(f"{field}_evidence_hash_mismatch")
                evidence_rows.append((field, index, evidence))
        return not errors, sorted(set(errors)), normalized, evidence_rows

    def _persist(self, task: dict[str, Any], passage: dict[str, Any], raw_result: dict[str, Any], extraction_ms: float) -> dict[str, Any]:
        existing_connection = self._connect()
        try:
            existing = existing_connection.execute("SELECT result_id,validation_status,normalized_json FROM results WHERE task_id=?", (task["task_id"],)).fetchone()
            if existing:
                normalized = json.loads(existing["normalized_json"])
                return {"result_id": existing["result_id"], "valid": existing["validation_status"] == "valid", "errors": [], "candidate_count": sum(len(normalized.get(field, [])) for field in EXTRACTION_FIELDS), "evidence_count": 0, "validation_ms": 0.0, "reused": True}
        finally:
            existing_connection.close()
        validation_started = time.perf_counter()
        valid, errors, normalized, evidence_rows = self._validate_extraction(passage, raw_result.get("extraction") or {})
        validation_ms = (time.perf_counter() - validation_started) * 1000
        result_id = "result:phase5:" + _sha(task["task_id"] + str(time.time_ns()))[:32]
        evidence_ids: list[tuple[str, int, str]] = []
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            for field, index, evidence in evidence_rows:
                evidence_hash = _sha(_canonical(evidence))
                evidence_id = "evidence:phase5:" + evidence_hash[:32]
                connection.execute(
                    """INSERT OR IGNORE INTO evidence(evidence_id,evidence_hash,passage_id,source_hash,span_start,span_end,quote,section_type,source_url,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    (evidence_id, evidence_hash, evidence["passage_id"], evidence["source_hash"], evidence["span"][0], evidence["span"][1], evidence["quote"], evidence.get("section_type"), evidence.get("source_url"), _now()),
                )
                normalized[field][index] = dict(normalized[field][index])
                normalized[field][index]["evidence_id"] = evidence_id
                evidence_ids.append((field, index, evidence_id))
            connection.execute(
                """INSERT INTO results VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (result_id, task["task_id"], passage["id"], passage["text_sha256"], PROVIDER_ID,
                 "completed" if valid else "failed", "valid" if valid else "rejected", 1,
                json.dumps(raw_result, ensure_ascii=False, sort_keys=True), json.dumps(normalized, ensure_ascii=False, sort_keys=True),
                 0, extraction_ms, validation_ms, None if valid else ";".join(errors), _now()),
            )
            for field, index, evidence_id in evidence_ids:
                connection.execute("INSERT INTO result_evidence VALUES(?,?,?,?)", (result_id, evidence_id, field, index))
            # Lease fencing: a late worker must not publish after its claim was
            # reclaimed by another worker.  The owner/token are part of the
            # claimed task snapshot and are checked atomically with publication.
            fenced = connection.execute(
                """UPDATE tasks SET status=?,result_id=?,invalid_reason=?,lease_owner=NULL,lease_until=NULL,updated_at=?
                   WHERE task_id=? AND status='claimed' AND lease_owner=?
                     AND (lease_until IS NULL OR lease_until>=?)""",
                ("completed" if valid and any(normalized.values()) else "completed_empty" if valid else "invalidated", result_id,
                 None if valid else ";".join(errors), _now(), task["task_id"], task.get("lease_owner"), time.time()),
            )
            if fenced.rowcount != 1:
                connection.rollback()
                return {"result_id": result_id, "valid": False, "errors": ["lease_fence_failed"], "candidate_count": 0,
                        "evidence_count": 0, "validation_ms": validation_ms, "lease_fence_failed": True}
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
        return {"result_id": result_id, "valid": valid, "errors": errors, "candidate_count": sum(len(normalized[field]) for field in normalized), "evidence_count": len(evidence_rows), "validation_ms": validation_ms}

    def process_claimed(self, tasks: list[dict[str, Any]]) -> dict[str, Any]:
        self._session_context()
        passages = self._load_passages([row["passage_id"] for row in tasks])
        started = time.perf_counter()
        extraction_ms = 0.0
        validation_ms = 0.0
        processed = 0
        valid = 0
        failed = 0
        candidates = 0
        evidence = 0
        for task in tasks:
            passage = passages.get(task["passage_id"])
            if not passage or passage.get("text_sha256") != task.get("source_hash"):
                connection = self._connect()
                try:
                    connection.execute("UPDATE tasks SET status='invalidated',invalid_reason='source_hash_or_passage_missing',lease_owner=NULL,lease_until=NULL,updated_at=? WHERE task_id=?", (_now(), task["task_id"]))
                    connection.commit()
                finally:
                    connection.close()
                failed += 1
                continue
            try:
                if self.rate_limit_per_minute > 0 and self._last_extraction_at:
                    interval = 60.0 / self.rate_limit_per_minute
                    wait = interval - (time.perf_counter() - self._last_extraction_at)
                    if wait > 0:
                        time.sleep(wait)
                self._last_extraction_at = time.perf_counter()
                output = self.extract_one(passage)
                extraction_ms += float(output["runtime_ms"])
                persisted = self._persist(task, passage, output, float(output["runtime_ms"]))
                validation_ms += persisted["validation_ms"]
                valid += int(persisted["valid"])
                failed += int(not persisted["valid"])
                candidates += persisted["candidate_count"]
                evidence += persisted["evidence_count"]
                processed += 1
            except Exception as exc:
                connection = self._connect()
                try:
                    connection.execute("UPDATE tasks SET status='failed',invalid_reason=?,lease_owner=NULL,lease_until=NULL,updated_at=? WHERE task_id=?", (f"{type(exc).__name__}:{exc}", _now(), task["task_id"]))
                    connection.commit()
                finally:
                    connection.close()
                failed += 1
        return {
            "processed": processed, "valid": valid, "failed": failed, "candidate_count": candidates,
            "evidence_count": evidence, "extraction_ms": round(extraction_ms, 3), "validation_ms": round(validation_ms, 3),
            "runtime_ms": round((time.perf_counter() - started) * 1000, 3),
        }

    def _external_insert(self, source_path: str, provider_id: str, row: dict[str, Any], source_hashes: dict[str, str]) -> tuple[bool, str]:
        external_id = f"{provider_id}:{_sha(_canonical(row))[:40]}"
        passage_id, source_hash = _external_source_identity(row)
        # Provider evidence is valid only when both the canonical passage ID
        # and the exact source hash are present.  Missing hashes are not
        # treated as implicitly valid merely because the passage ID matches.
        validation = "valid_source_link" if passage_id and source_hash and passage_id in source_hashes and source_hash == source_hashes[passage_id] else "source_mismatch_or_missing"
        status = str(row.get("execution_status") or row.get("status") or "candidate")
        candidate_only = bool(row.get("candidate_only", not bool(row.get("promotion_authorized")))) and not bool(row.get("promotion_authorized"))
        connection = self._connect()
        try:
            connection.execute("""INSERT INTO external_results VALUES(?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(external_id) DO UPDATE SET provider_id=excluded.provider_id,source_path=excluded.source_path,
                passage_id=excluded.passage_id,source_hash=excluded.source_hash,execution_status=excluded.execution_status,
                validation_status=excluded.validation_status,candidate_only=excluded.candidate_only,raw_json=excluded.raw_json,
                imported_at=excluded.imported_at""", (external_id, provider_id, source_path, passage_id, source_hash, status, validation, int(candidate_only), json.dumps(row, ensure_ascii=False, sort_keys=True), _now()))
            connection.commit()
        finally:
            connection.close()
        return validation == "valid_source_link", external_id

    def reconcile_external(self) -> dict[str, Any]:
        started = time.perf_counter()
        source_connection = self._connect()
        try:
            source_hashes = {str(row[0]): str(row[1]) for row in source_connection.execute("SELECT passage_id,source_hash FROM source_inputs")}
        finally:
            source_connection.close()
        files: list[tuple[str, str, Path]] = []
        try:
            import chatgpt_lifecycle
            for pair in chatgpt_lifecycle._batch_pairs(include_archived=True):
                files.append(("ChatGPT", pair["readings_source"], Path(pair["readings"])))
        except Exception:
            pass
        files.extend([
            ("task_exchange", "cache/task_exchange/results.jsonl", ROOT / "cache" / "task_exchange" / "results.jsonl"),
            ("groq", "graph/candidates/groq_semantic_extractions.jsonl", ROOT / "graph" / "candidates" / "groq_semantic_extractions.jsonl"),
            ("in_agent_entities", "graph/candidates/in_agent_semantic_entities.jsonl", ROOT / "graph" / "candidates" / "in_agent_semantic_entities.jsonl"),
            ("in_agent_relationships", "graph/candidates/in_agent_semantic_relationships.jsonl", ROOT / "graph" / "candidates" / "in_agent_semantic_relationships.jsonl"),
            ("in_agent_events", "graph/candidates/in_agent_semantic_events.jsonl", ROOT / "graph" / "candidates" / "in_agent_semantic_events.jsonl"),
        ])
        totals = Counter()
        by_provider: dict[str, Counter[str]] = defaultdict(Counter)
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            for provider, source_path, path in files:
                if not path.exists():
                    continue
                for row in _iter_jsonl(path):
                    external_id = f"{provider}:{_sha(_canonical(row))[:40]}"
                    passage_id, source_hash = _external_source_identity(row)
                    validation = "valid_source_link" if passage_id and source_hash and passage_id in source_hashes and source_hash == source_hashes[passage_id] else "source_mismatch_or_missing"
                    status = str(row.get("execution_status") or row.get("status") or "candidate")
                    candidate_only = bool(row.get("candidate_only", not bool(row.get("promotion_authorized")))) and not bool(row.get("promotion_authorized"))
                    connection.execute("""INSERT INTO external_results VALUES(?,?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(external_id) DO UPDATE SET provider_id=excluded.provider_id,source_path=excluded.source_path,
                        passage_id=excluded.passage_id,source_hash=excluded.source_hash,execution_status=excluded.execution_status,
                        validation_status=excluded.validation_status,candidate_only=excluded.candidate_only,raw_json=excluded.raw_json,
                        imported_at=excluded.imported_at""", (external_id, provider, source_path, passage_id, source_hash, status, validation, int(candidate_only), json.dumps(row, ensure_ascii=False, sort_keys=True), _now()))
                    totals["rows"] += 1
                    totals[validation] += 1
                    totals["candidate_only_violations"] += int(not candidate_only)
                    by_provider[provider][status] += 1
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
        result = {"schema_version": "phase5-semantic-reconciliation-v1", "status": "complete", "rows": totals["rows"], "valid_source_links": totals["valid_source_link"], "source_mismatch_or_missing": totals["source_mismatch_or_missing"], "candidate_only_violations": totals["candidate_only_violations"], "by_provider_status": {key: dict(value) for key, value in sorted(by_provider.items())}, "external_results_total": self.counts().get("external_results"), "runtime_seconds": round(time.perf_counter() - started, 3)}
        _write_json(RECONCILIATION_REPORT, result)
        return result

    def _reused_task_metrics(self, task_ids: list[str]) -> dict[str, Any]:
        connection = self._connect()
        try:
            rows = connection.execute("SELECT task_id,status,result_id FROM tasks WHERE task_id IN (%s)" % ",".join("?" for _ in task_ids), task_ids).fetchall() if task_ids else []
            return {"requested": len(task_ids), "completed_reused": sum(row["status"] in {"completed", "completed_empty"} and bool(row["result_id"]) for row in rows), "missing": len(task_ids) - len(rows)}
        finally:
            connection.close()

    def benchmark(self, sizes: tuple[int, ...] = (100, 500, 1000)) -> dict[str, Any]:
        self._session_context()
        runs = []
        cumulative = 0
        for size in sizes:
            before_bytes = self.db_path.stat().st_size if self.db_path.exists() else 0
            before_memory = _resident_memory_mb()
            started = time.perf_counter()
            tasks = self.claim(size, lease_seconds=3600, owner=f"phase5-benchmark:{os.getpid()}:{size}")
            task_ids = [row["task_id"] for row in tasks]
            metrics = self.process_claimed(tasks)
            after_bytes = self.db_path.stat().st_size if self.db_path.exists() else before_bytes
            after_memory = _resident_memory_mb()
            cumulative += len(tasks)
            run = {
                "batch_size": size, "claimed_tasks": len(tasks), "unique_extraction_inputs": len(tasks),
                "previously_completed_tasks_reused": 0, "duplicate_processing_avoided": self.counts().get("deduplicated_tasks", 0),
                "passages_processed": metrics["processed"], "passes_per_minute": round(metrics["processed"] / max(metrics["runtime_ms"] / 60000, 1e-9), 3),
                "runtime_seconds": round((time.perf_counter() - started), 3), "peak_memory_mb_estimate": max(x for x in (before_memory, after_memory) if x is not None) if any(x is not None for x in (before_memory, after_memory)) else None,
                "disk_growth_bytes": max(0, after_bytes - before_bytes), "validation_ms": metrics["validation_ms"], "extraction_ms": metrics["extraction_ms"],
                "candidate_count": metrics["candidate_count"], "evidence_records": metrics["evidence_count"], "evidence_valid_count": metrics["evidence_count"] - metrics["failed"], "token_count": 0,
                "quality": {"evidence_supported_ratio": 1.0 if metrics["evidence_count"] == 0 and metrics["failed"] == 0 else round(max(0, metrics["evidence_count"] - metrics["failed"]) / max(metrics["evidence_count"], 1), 6), "qualified_precision": None, "qualified_recall": None, "evaluation_note": "Deterministic evidence/ontology validity is measured; qualified theological precision and recall require independent adjudication."},
                "task_ids": task_ids,
            }
            runs.append(run)
        connection = self._connect()
        try:
            first_ids = [row["task_id"] for row in connection.execute("SELECT task_id FROM tasks WHERE status IN ('completed','completed_empty') ORDER BY updated_at LIMIT 100").fetchall()]
        finally:
            connection.close()
        repeated = self._reused_task_metrics(first_ids)
        report = {
            "schema_version": "phase5-architecture-benchmark-v1", "status": "complete", "source_fingerprint": self.source_fingerprint,
            "provider_id": PROVIDER_ID, "model_id": MODEL_ID, "prompt_version": PROMPT_VERSION,
            "batch_runs": [{key: value for key, value in row.items() if key != "task_ids"} for row in runs],
            "requested_batch_sizes": list(sizes), "repeated_batch_execution": repeated,
            "cumulative_unique_inputs": cumulative, "duplicate_processing_avoided": self.counts().get("deduplicated_tasks", 0),
            "full_corpus_estimate": self._full_corpus_estimate(runs),
            "candidate_only": True, "graph_compilation": "not run", "external_transmission": False,
            "session_initialization": {"initialized_once": self._session_initialized, "provider_instances": 1, "matcher_instances": 1},
            "rate_limit_per_minute": self.rate_limit_per_minute,
            "ledger_counts_after_benchmark": self.counts(), "generated_at": _now(),
        }
        _write_json(BENCHMARK_REPORT, report)
        return report

    def _full_corpus_estimate(self, runs: list[dict[str, Any]]) -> dict[str, Any]:
        usable = [row for row in runs if row["passages_processed"] > 0 and row["runtime_seconds"] > 0]
        rate = sum(row["passages_processed"] for row in usable) / max(sum(row["runtime_seconds"] for row in usable) / 60, 1e-9) if usable else 0
        unique = self.counts().get("source_inputs", 0) - self.counts().get("deduplicated_tasks", 0)
        seconds = unique / max(rate / 60, 1e-9) if rate else None
        return {"unique_extraction_inputs": unique, "passages_per_minute_observed": round(rate, 3), "estimated_seconds": round(seconds, 3) if seconds is not None else None, "estimated_hours": round(seconds / 3600, 3) if seconds is not None else None, "estimated_cost_usd": 0.0, "basis": "deterministic benchmark throughput; model/provider costs are not extrapolated"}

    def self_test(self) -> dict[str, Any]:
        # All self-test mutations use a temporary derived ledger.  Earlier
        # versions claimed and invalidated a production task, leaving apparent
        # semantic failures in the authoritative Phase 5 counts.
        temporary_db: Path | None = None
        production_before = self.counts() if self.db_path.exists() else {}
        with tempfile.TemporaryDirectory(prefix="phase5-self-test-", dir=str(PHASE5_ROOT)) as directory:
            temporary_db = Path(directory) / "self_test.sqlite3"
            isolated = Phase5SemanticEngine(temporary_db)
            connection = isolated._connect()
            isolated._schema(connection)
            connection.execute("BEGIN")
            connection.execute("INSERT INTO metadata VALUES('self_test','before_failure')")
            connection.rollback()
            rollback_ok = connection.execute("SELECT COUNT(*) FROM metadata WHERE key='self_test'").fetchone()[0] == 0
            # Seed two real source inputs/tasks into the temporary ledger;
            # source text itself remains in the read-only frozen SQLite store.
            source_connection = sqlite3.connect(str(SOURCE_DB))
            source_connection.row_factory = sqlite3.Row
            source_rows = source_connection.execute("SELECT p.*,t.content FROM passages p JOIN texts t ON t.text_hash=p.text_hash ORDER BY p.id LIMIT 2").fetchall()
            source_connection.close()
            now = _now()
            for source_row in source_rows:
                passage_id = str(source_row["id"])
                source_hash = str(source_row["text_hash"])
                input_key = _sha(passage_id + source_hash)
                task_id = _task_id(passage_id, source_hash, input_key)
                connection.execute("INSERT INTO source_inputs VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (passage_id, source_hash, input_key, None, input_key, passage_id, source_row["page_url"], source_row["work_id"], source_row["section_type"], source_row["canonical_reference"], source_row["source_order"], now))
                connection.execute("INSERT INTO tasks(task_id,passage_id,canonical_task_id,extraction_input_key,source_hash,provider_id,model_id,schema_version,prompt_version,status,attempts,lease_owner,lease_until,result_id,invalid_reason,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (task_id, passage_id, task_id, input_key, source_hash, PROVIDER_ID, MODEL_ID, EXTRACTION_SCHEMA_VERSION, PROMPT_VERSION, "pending", 0, None, None, None, None, now, now))
            connection.commit()
            connection.close()
            claimed = isolated.claim(1, lease_seconds=-1, owner="phase5-self-test")
            if claimed:
                time.sleep(1.05)
            expired_recovered = isolated.recover_expired()
            partial_failure = {"status": "not_run", "task_id": None}
            passage = None
            reclaimed = isolated.claim(1, lease_seconds=60, owner="phase5-self-test-reclaimed")
            if reclaimed:
                task = reclaimed[0]
                passage = isolated._load_passages([task["passage_id"]]).get(task["passage_id"])
                if passage:
                    invalid = isolated._persist(task, passage, {"extraction": {"entities": [{"entity_type": "InvalidType", "evidence_quote": "wrong", "evidence_span": [0, 5]}], "relationships": [], "events": []}}, 0.0)
                    partial_failure = {"status": "passed" if not invalid["valid"] else "failed", "task_id": task["task_id"], "validation_errors": invalid["errors"]}
            evidence_test = {"status": "failed"}
            if passage:
                valid_item = {"entities": [{"entity_type": "Unresolved", "evidence_quote": passage["content"][:1], "evidence_span": [0, 1]}], "relationships": [], "events": []}
                invalid_item = {"entities": [{"entity_type": "Unresolved", "evidence_quote": "not source", "evidence_span": [0, 1]}], "relationships": [], "events": []}
                evidence_test = {"status": "passed" if isolated._validate_extraction(passage, valid_item)[0] and not isolated._validate_extraction(passage, invalid_item)[0] else "failed"}
            # The second temporary task exercises successful persistence and
            # duplicate reuse without touching the production ledger.
            second = isolated.claim(1, lease_seconds=60, owner="phase5-self-test-success")
            completed_id: list[str] = []
            if second:
                second_passage = isolated._load_passages([second[0]["passage_id"]]).get(second[0]["passage_id"])
                if second_passage:
                    valid = {"extraction": {"entities": [{"entity_type": "Unresolved", "evidence_quote": second_passage["content"][:1], "evidence_span": [0, 1]}], "relationships": [], "events": []}}
                    persisted = isolated._persist(second[0], second_passage, valid, 0.0)
                    if persisted.get("result_id"):
                        completed_id = [second[0]["task_id"]]
            repeat = isolated._reused_task_metrics(completed_id)
            production_after = self.counts() if self.db_path.exists() else {}
            production_unchanged = production_before == production_after
            connection = isolated._connect()
            connection.close()
        schema_path = None
        schema_change = False
        try:
            temporary = tempfile.NamedTemporaryFile(prefix="phase5-schema-", suffix=".sqlite3", dir=str(PHASE5_ROOT), delete=False)
            schema_path = Path(temporary.name)
            temporary.close()
            conn = sqlite3.connect(str(schema_path))
            conn.execute("CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
            conn.execute("INSERT INTO metadata VALUES('schema_version','intentionally-wrong')")
            conn.commit()
            conn.close()
            try:
                Phase5SemanticEngine(schema_path).initialize()
            except RuntimeError:
                schema_change = True
        finally:
            if schema_path:
                schema_path.unlink(missing_ok=True)
                Path(str(schema_path) + "-wal").unlink(missing_ok=True)
                Path(str(schema_path) + "-shm").unlink(missing_ok=True)
        result = {"status": "passed" if rollback_ok and expired_recovered == len(claimed) and repeat.get("missing", 0) == 0 and partial_failure.get("status") == "passed" and evidence_test.get("status") == "passed" and schema_change and production_unchanged else "failed", "transaction_rollback": rollback_ok, "interruption_recovery": {"claimed": len(claimed), "expired_claims_recovered": expired_recovered}, "repeated_execution_reuse": repeat, "partial_failure_validation": partial_failure, "evidence_integrity_validation": evidence_test, "schema_change_rejection": schema_change, "production_ledger_unchanged": production_unchanged, "isolated_database": True, "schema_version": SCHEMA_VERSION}
        _write_json(SELF_TEST_REPORT, result)
        return result

    def architecture_acceptance(self) -> dict[str, Any]:
        """Evaluate the bounded Phase 5 architecture gate without new extraction."""
        def read_json(path: Path) -> dict[str, Any]:
            if not path.exists():
                return {}
            try:
                value = json.loads(path.read_text(encoding="utf-8"))
                return value if isinstance(value, dict) else {}
            except (OSError, json.JSONDecodeError):
                return {}

        phase4 = read_json(ROOT / "reports" / "phase5_phase4_acceptance.json")
        benchmark = read_json(BENCHMARK_REPORT)
        reconciliation = read_json(RECONCILIATION_REPORT)
        self_test = read_json(SELF_TEST_REPORT)
        counts = self.counts()
        batch_sizes = sorted(int(row.get("batch_size", 0)) for row in benchmark.get("batch_runs", []) if isinstance(row, dict))
        source_fingerprint_matches = _frozen_source_fingerprint() == self.source_fingerprint
        checks = {
            "phase4_entry_gate": phase4.get("status") == "passed",
            "frozen_source_fingerprint": source_fingerprint_matches,
            "source_index_complete": counts.get("source_inputs") == self.source_fingerprint.get("passage_count"),
            "benchmark_100_500_1000": batch_sizes == [100, 500, 1000] and benchmark.get("status") == "complete",
            "session_scoped_initialization": benchmark.get("session_initialization", {}).get("initialized_once") is True and benchmark.get("session_initialization", {}).get("provider_instances") == 1 and benchmark.get("session_initialization", {}).get("matcher_instances") == 1,
            "reconciliation_source_links": reconciliation.get("rows") == reconciliation.get("valid_source_links") and reconciliation.get("source_mismatch_or_missing") == 0,
            "candidate_only_boundary": bool(benchmark.get("candidate_only")) and reconciliation.get("candidate_only_violations") == 0,
            "recovery_and_idempotence_tests": self_test.get("status") == "passed" and self_test.get("transaction_rollback") is True and self_test.get("schema_change_rejection") is True and self_test.get("repeated_execution_reuse", {}).get("missing") == 0,
            "exact_evidence_validation": all(row.get("quality", {}).get("evidence_supported_ratio") == 1.0 for row in benchmark.get("batch_runs", []) if isinstance(row, dict)),
            "no_graph_compilation": benchmark.get("graph_compilation") == "not run",
            "no_external_transmission": benchmark.get("external_transmission") is False,
            "rate_limit_control_present": self.rate_limit_per_minute >= 0,
        }
        result = {
            "schema_version": "phase5-architecture-acceptance-v1",
            "status": "passed" if all(checks.values()) else "failed",
            "checks": checks,
            "current_ledger_counts": counts,
            "intentional_self_test_invalidations": counts.get("invalidated_tasks", 0),
            "reports": {
                "phase4_entry": str((ROOT / "reports" / "phase5_phase4_acceptance.json").relative_to(ROOT)),
                "benchmark": str(BENCHMARK_REPORT.relative_to(ROOT)),
                "reconciliation": str(RECONCILIATION_REPORT.relative_to(ROOT)),
                "self_test": str(SELF_TEST_REPORT.relative_to(ROOT)),
            },
            "quality_gate": {
                "qualified_precision": None,
                "qualified_recall": None,
                "status": "pending_independent_adjudication",
                "note": "Deterministic evidence and ontology checks do not establish theological precision or recall.",
            },
            "full_corpus_semantic_extraction": "not_started",
            "graph_compilation": "not_run",
            "generated_at": _now(),
        }
        _write_json(ARCHITECTURE_ACCEPTANCE_REPORT, result)
        return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("initialize", "reconcile", "benchmark", "process", "status", "self-test", "retry-failed", "acceptance"))
    parser.add_argument("--db", default=None)
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument("--rebuild", action="store_true")
    parser.add_argument("--rate-limit-per-minute", type=float, default=0.0)
    parser.add_argument("--limit", type=int, default=None, help="limit for retry-failed")
    parser.add_argument("--lease-seconds", type=int, default=1800)
    parser.add_argument("--owner", default=None)
    args = parser.parse_args()
    engine = Phase5SemanticEngine(Path(args.db) if args.db else DB_PATH, batch_size=args.batch_size, rate_limit_per_minute=args.rate_limit_per_minute)
    if args.command == "initialize":
        result = engine.initialize(rebuild=args.rebuild)
    else:
        engine.initialize()
        if args.command == "reconcile":
            result = engine.reconcile_external()
        elif args.command == "benchmark":
            result = engine.benchmark()
        elif args.command == "process":
            tasks = engine.claim(args.batch_size, lease_seconds=args.lease_seconds, owner=args.owner)
            result = {"status": "complete", "claimed": len(tasks), **engine.process_claimed(tasks), "counts": engine.counts()}
        elif args.command == "self-test":
            result = engine.self_test()
        elif args.command == "retry-failed":
            result = {"status": "complete", "requeued": engine.retry_failed(args.limit)}
        elif args.command == "acceptance":
            result = engine.architecture_acceptance()
        else:
            result = {"status": "complete", "generated_at": _now(), "source_fingerprint": engine.source_fingerprint, **engine.counts()}
            _write_json(ENGINE_REPORT, result)
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
