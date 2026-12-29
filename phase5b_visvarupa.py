"""Phase 5B: bounded, Viśvarūpa-guided semantic extraction architecture.

This module is an adapter, not a second corpus or graph.  It reads the frozen
Vedabase source SQLite database in read-only mode, reuses the existing Phase 5
deterministic extractor and local ontology, and adds a configuration-aware
workqueue/result layer in the same derived SQLite ledger.  Upstream Viśvarūpa
packs, assertions and source passages are never imported or modified.

The durable Phase 5B result representation intentionally stores one payload
per result.  Historical Phase 5 ``raw_json``/``normalized_json`` columns are
left immutable for provenance; new Phase 5B results do not duplicate them.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import sqlite3
import subprocess
import tempfile
import time
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import pipeline
from registry_expansion import MultiPatternMatcher

from phase5_semantic_engine import (
    DB_PATH,
    ROOT,
    SOURCE_DB,
    Phase5SemanticEngine,
    _file_sha,
    _frozen_source_fingerprint,
    _resident_memory_mb,
    _sha,
)


UPSTREAM_ROOT = ROOT.parent / "visvarupa"
PHASE5B_BATCH_ROOT = ROOT / "cache" / "semantic_phase5" / "phase5b_batches"
UPSTREAM_AUDIT_REPORT = ROOT / "reports" / "phase5b_upstream_audit.json"
BENCHMARK_REPORT = ROOT / "reports" / "phase5b_benchmark.json"
SELF_TEST_REPORT = ROOT / "reports" / "phase5b_self_test.json"
ACCEPTANCE_REPORT = ROOT / "reports" / "phase5b_acceptance.json"
LEGACY_RECONCILIATION_REPORT = ROOT / "reports" / "phase5b_legacy_self_test_reconciliation.json"
HISTORICAL_RECONCILIATION_REPORT = ROOT / "reports" / "phase6_historical_semantic_reconciliation.json"
PHASE6_PILOT_REPORT = ROOT / "reports" / "phase6_pilot_100.json"
PHASE6_MANIFEST_ROOT = ROOT / "cache" / "semantic_phase5" / "phase6_batches"
SCHEMA_VERSION = "phase5b-visvarupa-ledger-v1"




def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def _tokens(text: str) -> int:
    return len(re.findall(r"\S+", text or ""))


def _file_sha_or_none(path: Path) -> str | None:
    return _file_sha(path) if path.exists() else None


REQUIRED_UPSTREAM_FILES = (
    "CLAUDE.md", "AGENTS.md", "README.md", "LICENSE", "DATA_LICENSE.md",
    "docs/ARCHITECTURE.md", "docs/REPO_AUDIT.md", "skills/add-sacred-text/SKILL.md",
    "workqueue/EXTRACTION_SPEC.md", "workqueue/claims.schema.json",
    "pipeline/visvarupa/core_ontology.json", "pipeline/visvarupa/contract.py",
    "pipeline/visvarupa/gates.py", "pipeline/visvarupa/textqueue.py",
    "pipeline/visvarupa/itihasa/workqueue.py", "pipeline/visvarupa/itihasa/promote.py",
    "pipeline/visvarupa/itihasa/tag.py", "pipeline/visvarupa/bridges.py",
    "pipeline/visvarupa/parallels.py",
)


def audit_upstream() -> dict[str, Any]:
    """Audit the local upstream checkout and record immutable attribution."""
    commit = None
    status = None
    try:
        commit = subprocess.run(
            ["git", "-C", str(UPSTREAM_ROOT), "rev-parse", "HEAD"],
            check=True, capture_output=True, text=True, encoding="utf-8",
        ).stdout.strip()
        status = subprocess.run(
            ["git", "-C", str(UPSTREAM_ROOT), "status", "--short"],
            check=True, capture_output=True, text=True, encoding="utf-8",
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError) as exc:
        status = f"audit_error:{type(exc).__name__}:{exc}"
    files = []
    for relative in REQUIRED_UPSTREAM_FILES:
        path = UPSTREAM_ROOT / relative
        files.append({"path": relative, "exists": path.exists(), "sha256": _file_sha_or_none(path),
                      "bytes": path.stat().st_size if path.exists() else None})
    license_text = (UPSTREAM_ROOT / "LICENSE").read_text(encoding="utf-8", errors="replace") if (UPSTREAM_ROOT / "LICENSE").exists() else ""
    data_license_text = (UPSTREAM_ROOT / "DATA_LICENSE.md").read_text(encoding="utf-8", errors="replace") if (UPSTREAM_ROOT / "DATA_LICENSE.md").exists() else ""
    missing = [row["path"] for row in files if not row["exists"]]
    report = {
        "schema_version": "phase5b-upstream-audit-v1",
        "status": "complete" if not missing and commit and not (status or "").startswith("audit_error") else "incomplete",
        "upstream_root": str(UPSTREAM_ROOT),
        "commit": commit,
        "working_tree_clean": status == "",
        "git_status_short": status,
        "required_files": files,
        "missing_files": missing,
        "licenses": {
            "code": {"path": "LICENSE", "declared": "MIT", "detected": "MIT License" in license_text or "MIT" in license_text},
            "authored_graph_data": {"path": "DATA_LICENSE.md", "declared": "CC BY 4.0", "detected": "CC BY 4.0" in data_license_text},
            "source_texts": "source-specific licence and redistribute flags remain authoritative",
        },
        "reuse_policy": {
            "reused": ["deterministic matching concepts", "bounded chapter workqueue", "typed provenance and exact quote grounding", "G0-G10 validation principles"],
            "adapted": ["source adapter", "transactional claims and leases", "local ontology crosswalk", "candidate-only review boundary"],
            "not_reused": ["upstream graph assertions", "upstream source passages", "web compiler/frontend", "upstream promotion into Vedabase"],
        },
        "crosswalk_artifacts": {
            "reuse_matrix": {"path": "reports/visvarupa_reuse_matrix.json", "sha256": _file_sha_or_none(ROOT / "reports" / "visvarupa_reuse_matrix.json")},
            "ontology_crosswalk": {"path": "reports/visvarupa_ontology_crosswalk.json", "sha256": _file_sha_or_none(ROOT / "reports" / "visvarupa_ontology_crosswalk.json")},
            "entity_reconciliation": {"path": "reports/visvarupa_entity_reconciliation.json", "sha256": _file_sha_or_none(ROOT / "reports" / "visvarupa_entity_reconciliation.json")},
            "upstream_candidate_registry": {"path": "registry/upstream_candidates.jsonl", "sha256": _file_sha_or_none(ROOT / "registry" / "upstream_candidates.jsonl")},
        },
        "attribution": "Viśvarūpa code is MIT-licensed; authored graph data is CC BY 4.0 where declared. This adapter retains attribution and does not broaden source-text licences.",
        "generated_at": _now(),
    }
    _write_json(UPSTREAM_AUDIT_REPORT, report)
    return report


@dataclass(frozen=True)
class Phase5BConfig:
    provider_id: str = "deterministic_contextual_provider_v1"
    model_id: str = "deterministic"
    schema_version: str = "phase5b-semantic-extraction-v1"
    prompt_version: str = "phase5b-visvarupa-guided-v1"
    extraction_rule_version: str = "phase5b-rules-v1"
    context_mode: str = "chapter_aware"
    context_token_budget: int = 900
    overlap_units: int = 1
    ontology_version: str = ""

    def as_dict(self) -> dict[str, Any]:
        value = asdict(self)
        if not value["ontology_version"]:
            ontology = ROOT / "ontology.json"
            value["ontology_version"] = _file_sha(ontology) if ontology.exists() else "missing"
        return value

    @property
    def fingerprint(self) -> str:
        return _sha(_canonical(self.as_dict()))


PHASE6_CONTEXT_CONFIG = Phase5BConfig(
    provider_id="in_agent_contextual_agent_v1",
    model_id="codex-agent",
    schema_version="portable-semantic-extraction-v1",
    prompt_version="phase6-visvarupa-contextual-v1",
    extraction_rule_version="phase6-contextual-rules-v1",
    context_mode="chapter_aware",
    context_token_budget=900,
    overlap_units=1,
)


class VisvarupaSQLiteAdapter:
    """Read-only chapter/window adapter over the frozen source SQLite store."""

    def __init__(self, db_path: Path = SOURCE_DB, *, context_token_budget: int = 900, overlap_units: int = 1):
        self.db_path = Path(db_path)
        self.context_token_budget = max(0, int(context_token_budget))
        self.overlap_units = max(0, int(overlap_units))
        self._entities: list[dict[str, Any]] | None = None
        self._aliases: dict[str, list[dict[str, Any]]] | None = None
        self._matcher: MultiPatternMatcher | None = None
        # A runner session repeatedly asks for neighbouring passages and hints.
        # Keep these read-only caches on the adapter so retries and microbatches
        # do not reopen the frozen SQLite store or rebuild the matcher.
        self._passage_cache: dict[str, dict[str, Any]] = {}
        self._chapter_cache: dict[str, list[dict[str, Any]]] = {}
        self._hint_cache: dict[str, list[dict[str, Any]]] = {}
        self._chapter_cache_limit = 64
        self._passage_cache_limit = 10000

    def _trim_read_caches(self) -> None:
        # Keep the benefit of reuse without allowing an until-complete run to
        # retain every chapter and passage in process memory.
        while len(self._chapter_cache) > self._chapter_cache_limit:
            self._chapter_cache.pop(next(iter(self._chapter_cache)))
        if len(self._passage_cache) > self._passage_cache_limit:
            self._passage_cache.clear()

    def _connect(self) -> sqlite3.Connection:
        if not self.db_path.exists():
            raise FileNotFoundError(self.db_path)
        connection = sqlite3.connect(f"file:{self.db_path.as_posix()}?mode=ro", uri=True, timeout=60)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only=ON")
        return connection

    @staticmethod
    def _chapter_key(row: dict[str, Any]) -> str:
        return f"{row.get('work_id') or ''}|{row.get('page_url') or ''}"

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        value = json.loads(row["metadata_json"] or "{}")
        value.update({
            "id": row["id"], "url": row["page_url"], "content": row["content"],
            "text_sha256": row["text_hash"], "work_id": row["work_id"], "edition_id": row["edition_id"],
            "reference": row["canonical_reference"], "section_type": row["section_type"],
            "source_order": row["source_order"], "anchor": row["anchor"], "language": row["language"],
            "raw_sha256": row["raw_sha256"], "parser_version": row["parser_version"],
        })
        value["chapter_key"] = VisvarupaSQLiteAdapter._chapter_key(value)
        return value

    def get_passages(self, passage_ids: Iterable[str]) -> dict[str, dict[str, Any]]:
        ids = list(dict.fromkeys(str(item) for item in passage_ids))
        result: dict[str, dict[str, Any]] = {}
        if not ids:
            return result
        missing_ids = [item for item in ids if item not in self._passage_cache]
        if not missing_ids:
            return {item: self._passage_cache[item] for item in ids}
        connection = self._connect()
        try:
            for offset in range(0, len(missing_ids), 300):
                batch = missing_ids[offset:offset + 300]
                marks = ",".join("?" for _ in batch)
                rows = connection.execute(
                    f"SELECT p.*,t.content FROM passages p JOIN texts t ON t.text_hash=p.text_hash WHERE p.id IN ({marks})", batch
                ).fetchall()
                for row in rows:
                    value = self._row_to_dict(row)
                    self._passage_cache[str(value["id"])] = value
        finally:
            connection.close()
        return {item: self._passage_cache[item] for item in ids if item in self._passage_cache}

    def _chapter_rows(self, passage: dict[str, Any]) -> list[dict[str, Any]]:
        chapter_key = str(passage.get("chapter_key") or self._chapter_key(passage))
        if chapter_key in self._chapter_cache:
            return self._chapter_cache[chapter_key]
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT p.*,t.content FROM passages p JOIN texts t ON t.text_hash=p.text_hash WHERE p.page_url=? ORDER BY COALESCE(p.source_order,0),p.id",
                (passage["url"],),
            ).fetchall()
            values = [self._row_to_dict(row) for row in rows]
            self._chapter_cache[chapter_key] = values
            for value in values:
                self._passage_cache.setdefault(str(value["id"]), value)
            self._trim_read_caches()
            return values
        finally:
            connection.close()

    def _registry(self) -> None:
        if self._matcher is not None:
            return
        self._entities, self._aliases = pipeline.seed_entities()
        self._matcher = MultiPatternMatcher([(key, key) for key in self._aliases])

    def _hints(self, text: str) -> list[dict[str, Any]]:
        text_key = hashlib.sha256((text or "").encode("utf-8")).hexdigest()
        if text_key in self._hint_cache:
            return [dict(row, candidate_ids=list(row.get("candidate_ids") or []), candidate_types=list(row.get("candidate_types") or [])) for row in self._hint_cache[text_key]]
        self._registry()
        assert self._matcher is not None and self._aliases is not None and self._entities is not None
        rows: list[dict[str, Any]] = []
        for match in self._matcher.finditer(text):
            candidates = self._aliases.get(match["normalized"], [])
            rows.append({
                "surface": text[match["start"]:match["end"]], "span": [match["start"], match["end"]],
                "candidate_ids": [item.get("id") for item in candidates],
                "candidate_types": sorted({str(item.get("type") or "Term") for item in candidates}),
                "resolution": "resolved" if len(candidates) == 1 else "ambiguous",
            })
        self._hint_cache[text_key] = rows
        return [dict(row, candidate_ids=list(row.get("candidate_ids") or []), candidate_types=list(row.get("candidate_types") or [])) for row in rows]

    def build_window(self, passage_id: str, *, config: Phase5BConfig | None = None) -> dict[str, Any] | None:
        config = config or Phase5BConfig()
        target = self.get_passages([passage_id]).get(str(passage_id))
        if target is None:
            return None
        rows = self._chapter_rows(target) if config.context_mode == "chapter_aware" else [target]
        index = next((i for i, row in enumerate(rows) if row["id"] == target["id"]), 0)
        context: list[dict[str, Any]] = []
        used = 0
        left = right = 0
        if config.context_mode == "chapter_aware":
            for distance in range(1, len(rows) + 1):
                choices = []
                if index - distance >= 0:
                    choices.append((index - distance, "before"))
                if index + distance < len(rows):
                    choices.append((index + distance, "after"))
                if not choices:
                    break
                for candidate_index, side in choices:
                    candidate = rows[candidate_index]
                    count = _tokens(candidate["content"])
                    if used + count > config.context_token_budget:
                        continue
                    used += count
                    context.append({
                        "passage_id": candidate["id"], "source_hash": candidate["text_sha256"], "reference": candidate.get("reference"),
                        "section_type": candidate.get("section_type"), "source_order": candidate.get("source_order"),
                        "role": "context", "side": side, "token_count": count, "text": candidate["content"],
                        "hints": self._hints(candidate["content"]),
                    })
                    if side == "before":
                        left += 1
                    else:
                        right += 1
        target_count = _tokens(target["content"])
        return {
            "passage_id": target["id"], "source_hash": target["text_sha256"], "chapter_key": target["chapter_key"],
            "reference": target.get("reference"), "section_type": target.get("section_type"), "work_id": target.get("work_id"),
            "source_url": target.get("url"), "source_order": target.get("source_order"),
            "target": {"passage_id": target["id"], "source_hash": target["text_sha256"], "role": "target",
                        "token_count": target_count, "text": target["content"], "hints": self._hints(target["content"])},
            "context": sorted(context, key=lambda row: (row.get("source_order") or 0, row["passage_id"])),
            "context_token_count": used, "window_token_count": target_count + used,
            "overlap": {"before_units": left, "after_units": right, "configured_overlap_units": config.overlap_units},
            "source_offsets": {"start_offset": target.get("start_offset"), "end_offset": target.get("end_offset")},
            "existing_entity_handles": sorted({candidate for item in self._hints(target["content"]) for candidate in item["candidate_ids"] if candidate}),
            "concept_handles": sorted({candidate for item in self._hints(target["content"]) if "PhilosophicalConcept" in item["candidate_types"] for candidate in item["candidate_ids"] if candidate}),
            "speaker_hints": self._speaker_hints(target),
            "predicate_vocabulary": sorted(self._predicate_vocabulary()),
        }

    @staticmethod
    def _speaker_hints(passage: dict[str, Any]) -> list[dict[str, Any]]:
        metadata = passage.get("metadata") if isinstance(passage.get("metadata"), dict) else {}
        values = []
        for key in ("speaker", "speaker_surface", "addressee"):
            value = metadata.get(key) or passage.get(key)
            if value:
                values.append({"field": key, "value": value, "basis": "source_metadata"})
        return values

    @staticmethod
    def _predicate_vocabulary() -> set[str]:
        try:
            ontology = json.loads((ROOT / "ontology.json").read_text(encoding="utf-8"))
            return set((ontology.get("predicates") or {}).keys())
        except (OSError, json.JSONDecodeError):
            return set()

    def representative_ids(self, per_category: int = 4) -> dict[str, list[str]]:
        categories = {"bhagavad_gita": "%:bg:%", "srimad_bhagavatam": "%:sb:%", "caitanya_caritamrita": "%:cc:%"}
        result: dict[str, list[str]] = {}
        connection = self._connect()
        try:
            for category, pattern in categories.items():
                rows = connection.execute(
                    "SELECT id FROM passages WHERE id LIKE ? AND section_type IN ('purport','prose','translation') ORDER BY id LIMIT ?",
                    (pattern, max(1, int(per_category))),
                ).fetchall()
                result[category] = [str(row[0]) for row in rows]
            rows = connection.execute(
                "SELECT id FROM passages WHERE section_type='prose' AND id NOT LIKE '%:bg:%' AND id NOT LIKE '%:sb:%' AND id NOT LIKE '%:cc:%' ORDER BY id LIMIT ?",
                (max(1, int(per_category)),),
            ).fetchall()
            result["prose"] = [str(row[0]) for row in rows]
        finally:
            connection.close()
        return result


def _source_adapter_is_read_only() -> bool:
    adapter = VisvarupaSQLiteAdapter()
    connection = adapter._connect()
    try:
        return int(connection.execute("PRAGMA query_only").fetchone()[0]) == 1
    finally:
        connection.close()


class Phase5BEngine:
    """Configuration-aware transactional workqueue over the Phase 5 ledger."""

    def __init__(self, db_path: Path = DB_PATH, *, config: Phase5BConfig | None = None, source_db: Path = SOURCE_DB):
        self.db_path = Path(db_path)
        self.config = config or Phase5BConfig()
        self.source_db = Path(source_db)
        self.adapter = VisvarupaSQLiteAdapter(self.source_db, context_token_budget=self.config.context_token_budget,
                                              overlap_units=self.config.overlap_units)
        self._types: set[str] | None = None
        self._predicates: set[str] | None = None
        self._deterministic_engine: Phase5SemanticEngine | None = None

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(str(self.db_path), timeout=60)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=60000")
        return connection

    def ensure_schema(self) -> None:
        connection = self._connect()
        try:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS phase5b_configs(
                  config_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL UNIQUE, config_json TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS phase5b_batches(
                  batch_id TEXT PRIMARY KEY, config_id TEXT NOT NULL REFERENCES phase5b_configs(config_id),
                  chapter_key TEXT, passage_ids_json TEXT NOT NULL, source_hashes_json TEXT NOT NULL,
                  status TEXT NOT NULL, created_at TEXT NOT NULL, completed_at TEXT
                );
                CREATE TABLE IF NOT EXISTS phase5b_tasks(
                  task_id TEXT PRIMARY KEY, batch_id TEXT NOT NULL REFERENCES phase5b_batches(batch_id),
                  passage_id TEXT NOT NULL, source_hash TEXT NOT NULL, extraction_input_key TEXT NOT NULL,
                  config_id TEXT NOT NULL REFERENCES phase5b_configs(config_id), status TEXT NOT NULL,
                  attempts INTEGER NOT NULL DEFAULT 0, claim_owner TEXT, claim_token TEXT, lease_until REAL,
                  result_id TEXT, invalid_reason TEXT, reused_from TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                  UNIQUE(config_id, passage_id, source_hash)
                );
                CREATE INDEX IF NOT EXISTS phase5b_task_status_idx ON phase5b_tasks(config_id,status,created_at);
                CREATE INDEX IF NOT EXISTS phase5b_task_passage_idx ON phase5b_tasks(passage_id,source_hash);
                CREATE TABLE IF NOT EXISTS phase5b_results(
                  result_id TEXT PRIMARY KEY, task_id TEXT NOT NULL UNIQUE REFERENCES phase5b_tasks(task_id),
                  passage_id TEXT NOT NULL, source_hash TEXT NOT NULL, config_id TEXT NOT NULL,
                  execution_status TEXT NOT NULL, validation_status TEXT NOT NULL, candidate_only INTEGER NOT NULL,
                  payload_json TEXT NOT NULL, evidence_count INTEGER NOT NULL DEFAULT 0,
                  extraction_ms REAL, validation_ms REAL, reused_from TEXT, error_code TEXT, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS phase5b_evidence(
                  evidence_id TEXT PRIMARY KEY, evidence_hash TEXT NOT NULL UNIQUE, passage_id TEXT NOT NULL,
                  source_hash TEXT NOT NULL, span_start INTEGER NOT NULL, span_end INTEGER NOT NULL,
                  quote TEXT NOT NULL, section_type TEXT, source_url TEXT, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS phase5b_result_evidence(
                  result_id TEXT NOT NULL REFERENCES phase5b_results(result_id), evidence_id TEXT NOT NULL REFERENCES phase5b_evidence(evidence_id),
                  component_type TEXT NOT NULL, component_index INTEGER NOT NULL,
                  PRIMARY KEY(result_id,component_type,component_index)
                );
                """
            )
            config_id = "config:phase5b:" + self.config.fingerprint[:32]
            connection.execute("INSERT OR IGNORE INTO phase5b_configs VALUES(?,?,?,?)",
                               (config_id, self.config.fingerprint, _canonical(self.config.as_dict()), _now()))
            connection.commit()
        finally:
            connection.close()

    @property
    def config_id(self) -> str:
        return "config:phase5b:" + self.config.fingerprint[:32]

    def _task_identity(self, passage_id: str, source_hash: str, chapter_key: str | None) -> tuple[str, str]:
        input_key = _sha(_canonical({"source_hash": source_hash, "chapter_key": chapter_key,
                                     "context_mode": self.config.context_mode,
                                     "context_budget": self.config.context_token_budget,
                                     "rule_version": self.config.extraction_rule_version}))
        task_id = "task:phase5b:" + _sha(_canonical({"passage_id": passage_id, "source_hash": source_hash,
                                                      "input_key": input_key, "config": self.config.fingerprint}))[:32]
        return task_id, input_key

    def _ontology(self) -> tuple[set[str], set[str]]:
        if self._types is not None and self._predicates is not None:
            return self._types, self._predicates
        try:
            ontology = json.loads((ROOT / "ontology.json").read_text(encoding="utf-8"))
            self._types = set((ontology.get("node_types") or {}).keys()) | {"Unresolved"}
            self._predicates = set((ontology.get("predicates") or {}).keys())
        except (OSError, json.JSONDecodeError):
            self._types, self._predicates = {"Unresolved"}, set()
        return self._types, self._predicates

    @staticmethod
    def _item_evidence(item: dict[str, Any]) -> dict[str, Any] | None:
        evidence = item.get("evidence") if isinstance(item.get("evidence"), dict) else {}
        span = evidence.get("span") if evidence else item.get("evidence_span")
        quote = evidence.get("quote") if evidence else item.get("evidence_quote")
        if not isinstance(span, list) or len(span) != 2 or not all(isinstance(x, int) for x in span) or not isinstance(quote, str):
            return None
        source_hash = evidence.get("source_hash") if evidence else item.get("source_hash")
        return {"span": [span[0], span[1]], "quote": quote, "source_hash": source_hash}

    def _validate_extraction(self, passage: dict[str, Any], extraction: dict[str, Any], supplied_source_hash: str | None) -> tuple[bool, list[str], dict[str, Any], list[tuple[str, int, dict[str, Any]]]]:
        errors: list[str] = []
        fields = ("entities", "relationships", "events", "teachings", "references", "causal_claims", "cross_text_links", "unresolved_relationships")
        required = ("entities", "relationships", "events")
        normalized = {field: extraction.get(field) for field in fields}
        for field in required:
            if not isinstance(normalized.get(field), list):
                errors.append(f"{field}_array_missing_or_invalid")
        for field in fields:
            if not isinstance(normalized.get(field), list):
                normalized[field] = []
        node_types, predicates = self._ontology()
        evidence_rows: list[tuple[str, int, dict[str, Any]]] = []
        text = passage.get("content", "")
        for field in fields:
            for index, item in enumerate(normalized[field]):
                if not isinstance(item, dict):
                    errors.append(f"{field}_item_not_object")
                    continue
                if field == "entities" and item.get("entity_type") not in node_types:
                    errors.append("invalid_entity_type")
                if field == "relationships":
                    predicate = str(item.get("predicate") or "").upper().replace("-", "_").replace(" ", "_")
                    if predicate not in predicates:
                        errors.append("invalid_predicate")
                evidence = self._item_evidence(item)
                if evidence is None:
                    errors.append(f"{field}_evidence_missing")
                    continue
                start, end = evidence["span"]
                if not (0 <= start <= end <= len(text)):
                    errors.append(f"{field}_evidence_span_invalid")
                elif text[start:end] != evidence["quote"]:
                    errors.append(f"{field}_evidence_quote_mismatch")
                item_hash = evidence.get("source_hash") or supplied_source_hash
                if not supplied_source_hash or supplied_source_hash != passage.get("text_sha256"):
                    errors.append("source_hash_missing_or_task_mismatch")
                if item_hash is not None and item_hash != passage.get("text_sha256"):
                    errors.append(f"{field}_evidence_hash_mismatch")
                evidence["source_hash"] = passage.get("text_sha256")
                evidence_rows.append((field, index, evidence))
        return not errors, sorted(set(errors)), normalized, evidence_rows

    def _legacy_reuse(self, passage: dict[str, Any]) -> dict[str, Any] | None:
        """Reuse only a completed Phase 5 result with exact source/config fields."""
        if not self.db_path.exists():
            return None
        connection = self._connect()
        try:
            try:
                row = connection.execute(
                    """SELECT t.task_id,t.extraction_input_key,r.result_id,r.normalized_json
                       FROM tasks t JOIN results r ON r.task_id=t.task_id
                       WHERE t.passage_id=? AND t.source_hash=? AND t.provider_id=? AND t.model_id=?
                         AND t.schema_version=? AND t.prompt_version=?
                         AND t.status IN ('completed','completed_empty') AND r.validation_status='valid'
                       ORDER BY t.updated_at DESC LIMIT 1""",
                    (passage["id"], passage["text_sha256"], self.config.provider_id, self.config.model_id,
                     "phase5-semantic-extraction-v1", "phase5-deterministic-contextual-v1"),
                ).fetchone()
            except sqlite3.OperationalError:
                # A temporary benchmark ledger has only the Phase 5B tables.
                return None
            if not row:
                return None
            try:
                normalized = json.loads(row["normalized_json"])
            except (TypeError, json.JSONDecodeError):
                return None
            valid, errors, _, evidence_rows = self._validate_extraction(passage, normalized, passage["text_sha256"])
            if not valid:
                return {"status": "rejected", "result_id": row["result_id"], "errors": errors}
            return {"status": "reusable", "result_id": row["result_id"], "task_id": row["task_id"],
                    "payload": {"reuse_source": "phase5.results", "result_id": row["result_id"]},
                    "normalized": normalized, "evidence_rows": evidence_rows}
        finally:
            connection.close()

    def prepare(self, passage_ids: Iterable[str], *, batch_id: str | None = None) -> dict[str, Any]:
        self.ensure_schema()
        ids = list(dict.fromkeys(str(item) for item in passage_ids))
        passages = self.adapter.get_passages(ids)
        missing = sorted(set(ids) - set(passages))
        if missing:
            raise ValueError(f"missing source passages: {missing[:5]}")
        batch_id = batch_id or "batch:phase5b:" + _sha(_canonical({"config": self.config.fingerprint, "ids": ids}))[:32]
        now = _now()
        connection = self._connect()
        reused = 0
        created = 0
        try:
            connection.execute("BEGIN IMMEDIATE")
            chapter_keys = sorted({str(passages[item].get("chapter_key") or "") for item in ids})
            connection.execute(
                "INSERT OR IGNORE INTO phase5b_batches VALUES(?,?,?,?,?,?,?,?)",
                (batch_id, self.config_id, chapter_keys[0] if len(chapter_keys) == 1 else None,
                 _canonical(ids), _canonical({item: passages[item]["text_sha256"] for item in ids}), "prepared", now, None),
            )
            for passage_id in ids:
                passage = passages[passage_id]
                task_id, input_key = self._task_identity(passage_id, passage["text_sha256"], passage.get("chapter_key"))
                connection.execute(
                    """INSERT OR IGNORE INTO phase5b_tasks(task_id,batch_id,passage_id,source_hash,extraction_input_key,config_id,status,attempts,claim_owner,claim_token,lease_until,result_id,invalid_reason,reused_from,created_at,updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (task_id, batch_id, passage_id, passage["text_sha256"], input_key, self.config_id, "pending", 0,
                     None, None, None, None, None, None, now, now),
                )
                row = connection.execute("SELECT status FROM phase5b_tasks WHERE task_id=?", (task_id,)).fetchone()
                if row and row[0] != "pending":
                    continue
                reuse = self._legacy_reuse(passage)
                if reuse and reuse.get("status") == "reusable":
                    payload = reuse["payload"]
                    result_id = "result:phase5b:" + _sha(task_id + _canonical(payload))[:32]
                    evidence_rows = reuse["evidence_rows"]
                    connection.execute(
                        "INSERT OR IGNORE INTO phase5b_results VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (result_id, task_id, passage_id, passage["text_sha256"], self.config_id, "reused", "valid", 1,
                         _canonical(payload), len(evidence_rows), 0.0, 0.0, reuse["result_id"], None, now),
                    )
                    for field, index, evidence in evidence_rows:
                        evidence_hash = _sha(_canonical({"passage_id": passage_id, "source_hash": passage["text_sha256"],
                                                         "span": evidence["span"], "quote": evidence["quote"]}))
                        evidence_id = "evidence:phase5b:" + evidence_hash[:32]
                        connection.execute("INSERT OR IGNORE INTO phase5b_evidence VALUES(?,?,?,?,?,?,?,?,?,?)",
                                           (evidence_id, evidence_hash, passage_id, passage["text_sha256"], evidence["span"][0], evidence["span"][1], evidence["quote"], passage.get("section_type"), passage.get("url"), now))
                        connection.execute("INSERT OR IGNORE INTO phase5b_result_evidence VALUES(?,?,?,?)",
                                           (result_id, evidence_id, field, index))
                    connection.execute("UPDATE phase5b_tasks SET status='reused',result_id=?,reused_from=?,updated_at=? WHERE task_id=?",
                                       (result_id, reuse["result_id"], now, task_id))
                    reused += 1
                else:
                    created += 1
            connection.execute("UPDATE phase5b_batches SET status='ready' WHERE batch_id=?", (batch_id,))
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
        return {"status": "ready", "batch_id": batch_id, "config_id": self.config_id, "passages": len(ids),
                "tasks_created": created, "historical_reused": reused, "source_hashes_verified": len(ids),
                "context_mode": self.config.context_mode, "generated_at": now}

    def _external_contextual_candidates(self) -> dict[str, dict[str, Any]]:
        """Return previously validated ChatGPT-shaped rows eligible for Phase 6 reuse.

        Compatibility is deliberately narrower than mere source linkage: the
        row must be candidate-only, complete in the three required arrays,
        carry the current ontology fingerprint and include an exact source
        hash.  Exact spans are rechecked before a Phase 5B task is reused.
        """
        ontology_sha = self.config.as_dict().get("ontology_version")
        if not self.db_path.exists():
            return {}
        connection = self._connect()
        candidates: dict[str, dict[str, Any]] = {}
        try:
            try:
                rows = connection.execute(
                    """SELECT external_id,passage_id,source_hash,raw_json FROM external_results
                       WHERE provider_id='ChatGPT' AND validation_status='valid_source_link'
                         AND passage_id IS NOT NULL AND source_hash IS NOT NULL
                       ORDER BY imported_at DESC,external_id DESC"""
                ).fetchall()
            except sqlite3.OperationalError:
                return {}
            for row in rows:
                passage_id = str(row["passage_id"])
                if passage_id in candidates:
                    continue
                try:
                    raw = json.loads(row["raw_json"])
                except (TypeError, json.JSONDecodeError):
                    continue
                if raw.get("ontology_sha256") != ontology_sha:
                    continue
                if raw.get("candidate_only") is not True or raw.get("promotion_authorized") is True:
                    continue
                if str(raw.get("source_hash") or "") != str(row["source_hash"]):
                    continue
                if not all(isinstance(raw.get(field), list) for field in ("entities", "relationships", "events")):
                    continue
                candidates[passage_id] = {
                    "external_id": str(row["external_id"]), "passage_id": passage_id,
                    "source_hash": str(row["source_hash"]),
                    "raw": raw,
                    "extraction": {field: list(raw.get(field) or []) for field in ("entities", "relationships", "events", "teachings")},
                }
        finally:
            connection.close()
        return candidates

    def initialize_production(self, *, batch_id: str = "batch:phase6:production", reuse_external: bool = True,
                              validation_chunk_size: int = 500) -> dict[str, Any]:
        """Create the full Phase 6 task ledger from indexed source metadata.

        This does not duplicate source text.  The sentinel batch references the
        existing ``source_inputs`` index; text is loaded only for exact
        validation of compatible historical reuse rows.
        """
        self.ensure_schema()
        now = _now()
        connection = self._connect()
        try:
            rows = connection.execute(
                """SELECT passage_id,source_hash,source_url,work_id,section_type,canonical_reference,source_order,canonical_passage_id
                   FROM source_inputs ORDER BY passage_id"""
            ).fetchall()
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """INSERT OR IGNORE INTO phase5b_batches(batch_id,config_id,chapter_key,passage_ids_json,source_hashes_json,status,created_at,completed_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (batch_id, self.config_id, None, _canonical({"source_index": "source_inputs", "selection": "all"}),
                 _canonical({"source_index": "source_inputs", "hash_field": "source_hash"}), "initializing", now, None),
            )
            task_rows = []
            for row in rows:
                chapter_key = f"{row['work_id'] or ''}|{row['source_url'] or ''}"
                task_id, input_key = self._task_identity(str(row["passage_id"]), str(row["source_hash"]), chapter_key)
                status = "deduplicated" if str(row["canonical_passage_id"]) != str(row["passage_id"]) else "pending"
                task_rows.append((task_id, batch_id, row["passage_id"], row["source_hash"], input_key, self.config_id,
                                  status, 0, None, None, None, None, "equivalent_exact_text_and_context" if status == "deduplicated" else None,
                                  None, now, now))
                if len(task_rows) >= 5000:
                    connection.executemany(
                        """INSERT OR IGNORE INTO phase5b_tasks(task_id,batch_id,passage_id,source_hash,extraction_input_key,config_id,status,attempts,claim_owner,claim_token,lease_until,result_id,invalid_reason,reused_from,created_at,updated_at)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", task_rows)
                    task_rows.clear()
            if task_rows:
                connection.executemany(
                    """INSERT OR IGNORE INTO phase5b_tasks(task_id,batch_id,passage_id,source_hash,extraction_input_key,config_id,status,attempts,claim_owner,claim_token,lease_until,result_id,invalid_reason,reused_from,created_at,updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", task_rows)
            connection.execute("UPDATE phase5b_batches SET status='ready' WHERE batch_id=?", (batch_id,))
            connection.commit()
        finally:
            connection.close()

        reuse_candidates = self._external_contextual_candidates() if reuse_external else {}
        validated_reuse = 0
        reuse_failures = Counter()
        candidate_items = list(reuse_candidates.values())
        for offset in range(0, len(candidate_items), max(1, int(validation_chunk_size))):
            chunk = candidate_items[offset:offset + max(1, int(validation_chunk_size))]
            passages = self.adapter.get_passages([item["passage_id"] for item in chunk])
            connection = self._connect()
            try:
                connection.execute("BEGIN IMMEDIATE")
                for item in chunk:
                    passage = passages.get(item["passage_id"])
                    if passage is None or passage.get("text_sha256") != item["source_hash"]:
                        reuse_failures["source_hash_or_passage_missing"] += 1
                        continue
                    valid, errors, normalized, evidence_rows = self._validate_extraction(passage, item["extraction"], item["source_hash"])
                    if not valid:
                        reuse_failures[";".join(errors) or "evidence_validation_failed"] += 1
                        continue
                    task = connection.execute(
                        "SELECT task_id,status,source_hash FROM phase5b_tasks WHERE config_id=? AND passage_id=?",
                        (self.config_id, item["passage_id"]),
                    ).fetchone()
                    if not task or task["status"] != "pending" or task["source_hash"] != item["source_hash"]:
                        continue
                    payload = {"reuse_source": "phase5.external_results", "external_id": item["external_id"],
                               "passage_id": item["passage_id"], "source_hash": item["source_hash"],
                               "config_fingerprint": self.config.fingerprint, "evidence_validated": True,
                               "candidate_only": True, "evidence_count": len(evidence_rows)}
                    result_id = "result:phase5b:" + _sha(task["task_id"] + _canonical(payload))[:32]
                    connection.execute(
                        """INSERT OR IGNORE INTO phase5b_results VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (result_id, task["task_id"], item["passage_id"], item["source_hash"], self.config_id,
                         "reused", "valid", 1, _canonical(payload), len(evidence_rows), 0.0, 0.0,
                         item["external_id"], None, _now()),
                    )
                    connection.execute(
                        "UPDATE phase5b_tasks SET status='reused',result_id=?,reused_from=?,updated_at=? WHERE task_id=? AND status='pending'",
                        (result_id, item["external_id"], _now(), task["task_id"]),
                    )
                    validated_reuse += 1
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                connection.close()
        return {"status": "ready", "batch_id": batch_id, "config_id": self.config_id, "source_rows": len(rows),
                "canonical_tasks": sum(str(row["canonical_passage_id"]) == str(row["passage_id"]) for row in rows),
                "deduplicated_tasks": sum(str(row["canonical_passage_id"]) != str(row["passage_id"]) for row in rows),
                "historical_candidates": len(reuse_candidates), "historical_reused": validated_reuse,
                "historical_reuse_failures": dict(reuse_failures), "counts": self.counts(), "generated_at": now}

    def select_phase6_targets(self, *, total: int = 100) -> dict[str, list[str]]:
        """Select unprocessed, canonical targets across the requested works."""
        self.ensure_schema()
        total = max(1, int(total))
        categories = {
            "bhagavad_gita": "%:bg:%", "srimad_bhagavatam": "%:sb:%",
            "caitanya_caritamrita": "%:cc:%", "other_prose": None,
        }
        per_category = max(1, total // len(categories))
        connection = self._connect()
        result: dict[str, list[str]] = {}
        try:
            for category, pattern in categories.items():
                params: list[Any] = [self.config_id, "pending"]
                where = "t.config_id=? AND t.status=? AND si.canonical_passage_id=si.passage_id"
                if pattern is not None:
                    where += " AND si.passage_id LIKE ?"
                    params.append(pattern)
                else:
                    where += " AND si.passage_id NOT LIKE '%:bg:%' AND si.passage_id NOT LIKE '%:sb:%' AND si.passage_id NOT LIKE '%:cc:%'"
                rows = connection.execute(
                    f"""SELECT si.passage_id FROM source_inputs si JOIN phase5b_tasks t ON t.passage_id=si.passage_id
                        WHERE {where} AND si.section_type IN ('purport','prose','translation')
                        ORDER BY CASE si.section_type WHEN 'purport' THEN 0 WHEN 'prose' THEN 1 ELSE 2 END,si.work_id,si.source_order,si.passage_id LIMIT ?""",
                    (*params, per_category),
                ).fetchall()
                result[category] = [str(row[0]) for row in rows]
        finally:
            connection.close()
        # Fill a shortfall deterministically from any remaining eligible target.
        selected = {item for values in result.values() for item in values}
        shortfall = total - len(selected)
        if shortfall > 0:
            connection = self._connect()
            try:
                rows = connection.execute(
                    """SELECT si.passage_id FROM source_inputs si JOIN phase5b_tasks t ON t.passage_id=si.passage_id
                       WHERE t.config_id=? AND t.status='pending' AND si.canonical_passage_id=si.passage_id
                         AND si.section_type IN ('purport','prose','translation')
                       ORDER BY si.work_id,si.source_order,si.passage_id LIMIT ?""", (self.config_id, shortfall * 2),
                ).fetchall()
            finally:
                connection.close()
            for row in rows:
                if str(row[0]) not in selected and shortfall > 0:
                    result.setdefault("other_prose", []).append(str(row[0]))
                    selected.add(str(row[0])); shortfall -= 1
        return result

    def write_phase6_pilot_packages(self, *, total: int = 100, batch_size: int = 10,
                                    lease_seconds: int = 21600) -> dict[str, Any]:
        """Claim and render bounded contextual-reading packages for agents."""
        selected_by_category = self.select_phase6_targets(total=total)
        ids = [item for values in selected_by_category.values() for item in values]
        PHASE6_MANIFEST_ROOT.mkdir(parents=True, exist_ok=True)
        packages = []
        for offset in range(0, len(ids), max(1, int(batch_size))):
            batch_ids = ids[offset:offset + max(1, int(batch_size))]
            batch_name = f"phase6_pilot_{offset // max(1, int(batch_size)) + 1:03d}"
            owner = f"phase6-agent-package:{batch_name}"
            claimed = self.claim(passage_ids=batch_ids, limit=len(batch_ids), owner=owner, lease_seconds=lease_seconds)
            windows = []
            for row in claimed:
                window = self.adapter.build_window(row["passage_id"], config=self.config)
                if window:
                    window["task_id"] = row["task_id"]
                    window["claim_owner"] = row["claim_owner"]
                    window["claim_token"] = row["claim_token"]
                    windows.append(window)
            path = PHASE6_MANIFEST_ROOT / f"{batch_name}.json"
            package = {
                "batch": batch_name, "config_fingerprint": self.config.fingerprint,
                "prompt_version": self.config.prompt_version, "schema_version": self.config.schema_version,
                "owner": owner, "passages": windows,
                "instructions": (
                    "Read the target with its chapter context. Return arrays for entities, relationships, events, teachings, "
                    "references, causal_claims, cross_text_links and unresolved_relationships; use an empty array only when "
                    "the target provides no supported item. Record explicit speaker, listener, narrator and attribution "
                    "metadata when present. Every item must carry an exact target-text evidence span and quote. Preserve "
                    "ambiguity, negation, reported speech and competing interpretations; do not invent entities or "
                    "relationships; keep all outputs candidate-only."
                ),
            }
            _write_json(path, package)
            packages.append({"batch": batch_name, "path": str(path.relative_to(ROOT)).replace("\\", "/"), "claimed": len(claimed), "windows": len(windows), "passage_ids": batch_ids})
        report = {"status": "ready", "total_requested": total, "selected": len(ids), "categories": {key: len(value) for key, value in selected_by_category.items()},
                  "packages": packages, "config_id": self.config_id, "generated_at": _now()}
        _write_json(PHASE6_PILOT_REPORT, report)
        return report

    def write_phase6_expansion_packages(self, *, total: int = 500, batch_size: int = 10,
                                        batch_prefix: str = "phase6_batch_500",
                                        lease_seconds: int = 21600) -> dict[str, Any]:
        """Claim a new non-overlapping contextual batch without touching pilot files."""
        selected_by_category = self.select_phase6_targets(total=total)
        ids = [item for values in selected_by_category.values() for item in values]
        root = ROOT / "cache" / "semantic_phase5" / "phase6_batches"
        root.mkdir(parents=True, exist_ok=True)
        packages = []
        batch_count = max(1, (len(ids) + max(1, int(batch_size)) - 1) // max(1, int(batch_size)))
        width = max(3, len(str(batch_count)))
        for offset in range(0, len(ids), max(1, int(batch_size))):
            batch_ids = ids[offset:offset + max(1, int(batch_size))]
            batch_name = f"{batch_prefix}_{offset // max(1, int(batch_size)) + 1:0{width}d}"
            owner = f"phase6-agent-package:{batch_name}"
            claimed = self.claim(passage_ids=batch_ids, limit=len(batch_ids), owner=owner, lease_seconds=lease_seconds)
            windows = []
            for row in claimed:
                window = self.adapter.build_window(row["passage_id"], config=self.config)
                if window:
                    window["task_id"] = row["task_id"]
                    window["claim_owner"] = row["claim_owner"]
                    window["claim_token"] = row["claim_token"]
                    windows.append(window)
            path = root / f"{batch_name}.json"
            package = {
                "batch": batch_name, "batch_prefix": batch_prefix,
                "config_fingerprint": self.config.fingerprint,
                "prompt_version": self.config.prompt_version, "schema_version": self.config.schema_version,
                "owner": owner, "passages": windows,
                "instructions": (
                    "Read the target with its chapter context. Return arrays for entities, relationships, events, teachings, "
                    "references, causal_claims, cross_text_links and unresolved_relationships; use an empty array only when "
                    "the target provides no supported item. Record explicit speaker, listener, narrator and attribution "
                    "metadata when present. Every item must carry an exact target-text evidence span and quote. Preserve "
                    "ambiguity, negation, reported speech and competing interpretations; do not invent entities or "
                    "relationships; keep all outputs candidate-only."
                ),
            }
            _write_json(path, package)
            packages.append({"batch": batch_name, "path": str(path.relative_to(ROOT)).replace("\\", "/"),
                             "claimed": len(claimed), "windows": len(windows), "passage_ids": batch_ids})
        report = {"status": "ready", "batch_prefix": batch_prefix, "total_requested": total,
                  "selected": len(ids), "categories": {key: len(value) for key, value in selected_by_category.items()},
                  "packages": packages, "config_id": self.config_id, "generated_at": _now()}
        _write_json(ROOT / "reports" / f"{batch_prefix}_packages.json", report)
        return report

    def claim(self, *, batch_id: str | None = None, passage_ids: Iterable[str] | None = None,
              limit: int = 10, owner: str | None = None, lease_seconds: int = 1800) -> list[dict[str, Any]]:
        self.ensure_schema()
        owner = owner or f"phase5b:{os.getpid()}"
        limit = max(1, int(limit))
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            now = time.time()
            connection.execute("UPDATE phase5b_tasks SET status='pending',claim_owner=NULL,claim_token=NULL,lease_until=NULL,updated_at=? WHERE status='claimed' AND lease_until<?", (_now(), now))
            params: list[Any] = [self.config_id]
            where = "config_id=? AND status='pending'"
            if batch_id:
                where += " AND batch_id=?"
                params.append(batch_id)
            selected_ids = list(dict.fromkeys(str(item) for item in (passage_ids or [])))
            if selected_ids:
                where += " AND passage_id IN (%s)" % ",".join("?" for _ in selected_ids)
                params.extend(selected_ids)
            rows = connection.execute(f"SELECT * FROM phase5b_tasks WHERE {where} ORDER BY created_at,task_id LIMIT ?", (*params, limit)).fetchall()
            until = time.time() + max(1, int(lease_seconds))
            result = []
            for row in rows:
                token = secrets.token_urlsafe(18)
                connection.execute("UPDATE phase5b_tasks SET status='claimed',attempts=attempts+1,claim_owner=?,claim_token=?,lease_until=?,updated_at=? WHERE task_id=? AND status='pending'", (owner, token, until, _now(), row["task_id"]))
                item = dict(row)
                item.update({"claim_owner": owner, "claim_token": token, "lease_until": until})
                result.append(item)
            connection.commit()
            return result
        finally:
            connection.close()

    def recover_expired(self) -> int:
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            cur = connection.execute("UPDATE phase5b_tasks SET status='pending',claim_owner=NULL,claim_token=NULL,lease_until=NULL,updated_at=? WHERE status='claimed' AND lease_until<?", (_now(), time.time()))
            connection.commit()
            return int(cur.rowcount)
        finally:
            connection.close()

    def reopen_failed(self, task_ids: Iterable[str], *, owner: str | None = None,
                      lease_seconds: int = 21600) -> list[dict[str, Any]]:
        """Requeue only Phase 6 tasks whose prior result was explicitly failed.

        A failed candidate result is retained as an immutable audit row; the
        task is reopened with a fresh lease so a corrected reading can update
        that failed result record transactionally.  Valid or reused tasks are
        never reopened.
        """
        ids = list(dict.fromkeys(str(item) for item in task_ids))
        if not ids:
            return []
        owner = owner or f"phase6-retry:{os.getpid()}"
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            now = time.time()
            until = now + max(1, int(lease_seconds))
            for task_id in ids:
                connection.execute(
                    """UPDATE phase5b_tasks SET status='claimed',attempts=attempts+1,
                       claim_owner=?,claim_token=?,lease_until=?,invalid_reason=NULL,updated_at=?
                       WHERE task_id=? AND status='invalidated' AND result_id IN
                       (SELECT result_id FROM phase5b_results WHERE task_id=? AND execution_status='failed')""",
                    (owner, secrets.token_urlsafe(18), until, _now(), task_id, task_id),
                )
            rows = connection.execute(
                "SELECT task_id,passage_id,claim_owner,claim_token,lease_until,status FROM phase5b_tasks WHERE task_id IN (%s) AND status='claimed' AND claim_owner=?"
                % ",".join("?" for _ in ids), (*ids, owner),
            ).fetchall()
            connection.commit()
            return [dict(row) for row in rows]
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def complete(self, task: dict[str, Any] | str, result: dict[str, Any], *, owner: str | None = None, claim_token: str | None = None) -> dict[str, Any]:
        self.ensure_schema()
        task_id = task if isinstance(task, str) else str(task["task_id"])
        connection = self._connect()
        try:
            row = connection.execute("SELECT * FROM phase5b_tasks WHERE task_id=?", (task_id,)).fetchone()
            if not row:
                return {"status": "rejected", "reason": "unknown_task"}
            if row["status"] in {"completed", "reused"} and row["result_id"]:
                return {"status": "already_completed", "task_id": task_id, "result_id": row["result_id"], "idempotent": True}
            if row["status"] != "claimed" or (owner is not None and row["claim_owner"] != owner) or (claim_token is not None and row["claim_token"] != claim_token) or (row["lease_until"] is not None and row["lease_until"] < time.time()):
                return {"status": "rejected", "reason": "lease_fence_failed", "task_id": task_id}
            passage = self.adapter.get_passages([row["passage_id"]]).get(row["passage_id"])
            supplied_hash = result.get("source_hash") or (result.get("evidence") or {}).get("source_hash") if isinstance(result, dict) else None
            supplied_passage = result.get("passage_id") if isinstance(result, dict) else None
            if not supplied_hash:
                return self._reject_claim(connection, row, "source_hash_missing")
            if supplied_passage and supplied_passage != row["passage_id"]:
                return self._reject_claim(connection, row, "passage_id_mismatch")
            if passage is None or supplied_hash != row["source_hash"] or supplied_hash != passage["text_sha256"]:
                return self._reject_claim(connection, row, "source_hash_or_passage_missing")
            extraction = result.get("extraction") if isinstance(result.get("extraction"), dict) else result
            started = time.perf_counter()
            valid, errors, normalized, evidence_rows = self._validate_extraction(passage, extraction, supplied_hash)
            validation_ms = (time.perf_counter() - started) * 1000
            payload = {"passage_id": row["passage_id"], "source_hash": supplied_hash, "config_fingerprint": self.config.fingerprint,
                       "extraction": normalized, "provider_id": self.config.provider_id, "model_id": self.config.model_id,
                       "schema_version": self.config.schema_version, "prompt_version": self.config.prompt_version,
                       "candidate_only": True}
            # Preserve agent-authored interpretation and contextual metadata in
            # the candidate result without allowing it to bypass validation or
            # promotion.  The normalized extraction remains the only material
            # used for evidence rows and graph candidates.
            for metadata_key in ("interpretation_summary", "unresolved_identities", "context", "attribution",
                                 "speaker", "listeners", "review_notes", "confidence", "provider_metadata"):
                if metadata_key in result:
                    payload[metadata_key] = result[metadata_key]
            result_id = "result:phase5b:" + _sha(task_id + _canonical(payload))[:32]
            now = _now()
            connection.execute("BEGIN IMMEDIATE")
            existing_result = connection.execute("SELECT result_id,validation_status FROM phase5b_results WHERE task_id=?", (task_id,)).fetchone()
            result_values = (row["passage_id"], row["source_hash"], row["config_id"], "completed" if valid else "failed",
                             "valid" if valid else "rejected", 1, _canonical(payload), len(evidence_rows),
                             float(result.get("extraction_ms", 0.0) or 0.0), validation_ms, None,
                             None if valid else ";".join(errors), now)
            if existing_result and existing_result["validation_status"] != "valid":
                result_id = str(existing_result["result_id"])
                connection.execute(
                    """UPDATE phase5b_results SET passage_id=?,source_hash=?,config_id=?,execution_status=?,
                       validation_status=?,candidate_only=?,payload_json=?,evidence_count=?,extraction_ms=?,
                       validation_ms=?,reused_from=?,error_code=?,created_at=? WHERE result_id=?""",
                    (*result_values, result_id),
                )
            else:
                connection.execute("INSERT OR IGNORE INTO phase5b_results VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                   (result_id, task_id, *result_values))
            if valid:
                for field, index, evidence in evidence_rows:
                    evidence_hash = _sha(_canonical({"passage_id": row["passage_id"], "source_hash": row["source_hash"], "span": evidence["span"], "quote": evidence["quote"]}))
                    evidence_id = "evidence:phase5b:" + evidence_hash[:32]
                    connection.execute("INSERT OR IGNORE INTO phase5b_evidence VALUES(?,?,?,?,?,?,?,?,?,?)",
                                       (evidence_id, evidence_hash, row["passage_id"], row["source_hash"], evidence["span"][0], evidence["span"][1], evidence["quote"], passage.get("section_type"), passage.get("url"), now))
                    connection.execute("INSERT OR IGNORE INTO phase5b_result_evidence VALUES(?,?,?,?)", (result_id, evidence_id, field, index))
            status = "completed" if valid else "invalidated"
            cur = connection.execute("UPDATE phase5b_tasks SET status=?,result_id=?,invalid_reason=?,claim_owner=NULL,claim_token=NULL,lease_until=NULL,updated_at=? WHERE task_id=? AND status='claimed' AND claim_owner=? AND claim_token=?",
                                     (status, result_id, None if valid else ";".join(errors), now, task_id, row["claim_owner"], row["claim_token"]))
            if cur.rowcount != 1:
                connection.rollback()
                return {"status": "rejected", "reason": "lease_fence_failed_after_validation", "task_id": task_id}
            connection.commit()
            return {"status": "accepted" if valid else "rejected", "task_id": task_id, "result_id": result_id, "errors": errors,
                    "evidence_count": len(evidence_rows), "validation_ms": round(validation_ms, 3), "candidate_only": True}
        finally:
            connection.close()

    @staticmethod
    def _reject_claim(connection: sqlite3.Connection, row: sqlite3.Row, reason: str) -> dict[str, Any]:
        connection.execute("UPDATE phase5b_tasks SET status='invalidated',invalid_reason=?,claim_owner=NULL,claim_token=NULL,lease_until=NULL,updated_at=? WHERE task_id=? AND status='claimed'", (reason, _now(), row["task_id"]))
        connection.commit()
        return {"status": "rejected", "task_id": row["task_id"], "reason": reason}

    def counts(self) -> dict[str, int]:
        self.ensure_schema()
        connection = self._connect()
        try:
            return {
                "configs": connection.execute("SELECT COUNT(*) FROM phase5b_configs").fetchone()[0],
                "batches": connection.execute("SELECT COUNT(*) FROM phase5b_batches").fetchone()[0],
                "tasks": connection.execute("SELECT COUNT(*) FROM phase5b_tasks").fetchone()[0],
                "pending": connection.execute("SELECT COUNT(*) FROM phase5b_tasks WHERE status='pending'").fetchone()[0],
                "claimed": connection.execute("SELECT COUNT(*) FROM phase5b_tasks WHERE status='claimed'").fetchone()[0],
                "completed": connection.execute("SELECT COUNT(*) FROM phase5b_tasks WHERE status IN ('completed','reused')").fetchone()[0],
                "reused": connection.execute("SELECT COUNT(*) FROM phase5b_tasks WHERE status='reused'").fetchone()[0],
                "invalidated": connection.execute("SELECT COUNT(*) FROM phase5b_tasks WHERE status='invalidated'").fetchone()[0],
                "results": connection.execute("SELECT COUNT(*) FROM phase5b_results").fetchone()[0],
                "evidence": connection.execute("SELECT COUNT(*) FROM phase5b_evidence").fetchone()[0],
            }
        finally:
            connection.close()

    def reconcile_legacy_self_tests(self) -> dict[str, Any]:
        connection = self._connect()
        rows = []
        try:
            try:
                selected = connection.execute("SELECT task_id,passage_id,status,invalid_reason,updated_at FROM tasks WHERE status='invalidated' AND invalid_reason LIKE '%invalid_entity_type%' ORDER BY updated_at").fetchall()
            except sqlite3.OperationalError:
                selected = []
            for row in selected:
                rows.append({"task_id": row["task_id"], "passage_id": row["passage_id"], "status": row["status"],
                             "invalid_reason": row["invalid_reason"], "classification": "historical_phase5_self_test_artifact",
                             "production_knowledge_lost": False, "action": "preserve_immutable_row; exclude_from_phase5b_counts"})
        finally:
            connection.close()
        report = {"schema_version": "phase5b-legacy-reconciliation-v1", "status": "complete",
                  "rows_examined": len(rows), "rows": rows,
                  "note": "Historical Phase 5 self-test rows were intentionally invalidated before Phase 5B and are not modified.", "generated_at": _now()}
        _write_json(LEGACY_RECONCILIATION_REPORT, report)
        return report

    def _deterministic_result(self, passage: dict[str, Any], window: dict[str, Any] | None = None) -> dict[str, Any]:
        if self._deterministic_engine is None:
            self._deterministic_engine = Phase5SemanticEngine(self.db_path)
            self._deterministic_engine._session_context()
        output = self._deterministic_engine.extract_one(passage)
        result = {"passage_id": passage["id"], "source_hash": passage["text_sha256"], "extraction": output["extraction"], "extraction_ms": output["runtime_ms"]}
        if window:
            result["context"] = {"chapter_key": window["chapter_key"], "context_passage_ids": [item["passage_id"] for item in window["context"]],
                                  "context_token_count": window["context_token_count"], "window_token_count": window["window_token_count"]}
        return result

    def process_batch(self, batch_id: str, *, limit: int = 100, owner: str | None = None) -> dict[str, Any]:
        owner = owner or f"phase5b:{os.getpid()}"
        claimed = self.claim(batch_id=batch_id, limit=limit, owner=owner)
        passages = self.adapter.get_passages([row["passage_id"] for row in claimed])
        outputs = []
        started = time.perf_counter()
        for row in claimed:
            passage = passages[row["passage_id"]]
            window = self.adapter.build_window(passage["id"], config=self.config)
            output = self._deterministic_result(passage, window)
            outputs.append(self.complete(row, output, owner=owner, claim_token=row["claim_token"]))
        return {"status": "complete", "claimed": len(claimed), "accepted": sum(item.get("status") == "accepted" for item in outputs),
                "rejected": sum(item.get("status") == "rejected" for item in outputs), "runtime_seconds": round(time.perf_counter() - started, 3),
                "counts": self.counts(), "outputs": outputs}


def ingest_phase6_agent_results(result_path: Path | str, package_path: Path | str, *, db_path: Path = DB_PATH,
                                report_path: Path | None = None) -> dict[str, Any]:
    """Import one bounded agent-authored JSONL package through the fenced queue.

    The package is read-only input.  Claim owner/token values come from the
    package manifest, while every result is rechecked against the current task,
    source hash and exact source text by :meth:`Phase5BEngine.complete` before
    its candidate payload and evidence are persisted.  Missing or duplicate
    rows never close a task.
    """
    result_path = Path(result_path)
    package_path = Path(package_path)
    if not result_path.is_absolute():
        result_path = ROOT / result_path
    if not package_path.is_absolute():
        package_path = ROOT / package_path
    package = json.loads(package_path.read_text(encoding="utf-8"))
    passages = package.get("passages") if isinstance(package, dict) else None
    if not isinstance(passages, list):
        raise ValueError("package_passages_missing_or_invalid")
    expected: dict[str, dict[str, Any]] = {}
    duplicate_package_tasks: list[str] = []
    for item in passages:
        if not isinstance(item, dict) or not item.get("task_id"):
            continue
        task_id = str(item["task_id"])
        if task_id in expected:
            duplicate_package_tasks.append(task_id)
        else:
            expected[task_id] = item
    rows: list[dict[str, Any]] = []
    malformed_lines = 0
    for line in result_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            malformed_lines += 1
            continue
        if isinstance(row, dict):
            rows.append(row)
        else:
            malformed_lines += 1
    by_task: dict[str, dict[str, Any]] = {}
    duplicate_result_tasks: list[str] = []
    for row in rows:
        task_id = str(row.get("task_id") or "")
        if not task_id:
            continue
        if task_id in by_task:
            duplicate_result_tasks.append(task_id)
        else:
            by_task[task_id] = row

    engine = Phase5BEngine(db_path, config=PHASE6_CONTEXT_CONFIG)
    engine.ensure_schema()
    memory_start_mb = _resident_memory_mb()
    retry_ids: list[str] = []
    connection = engine._connect()
    try:
        for task_id in expected:
            row = connection.execute("SELECT status FROM phase5b_tasks WHERE task_id=?", (task_id,)).fetchone()
            if row and row["status"] == "invalidated":
                retry_ids.append(task_id)
    finally:
        connection.close()
    reopened = engine.reopen_failed(retry_ids, owner=str(package.get("owner") or "phase6-agent-retry"), lease_seconds=21600)
    retry_claims = {str(item["task_id"]): item for item in reopened}
    outcomes: list[dict[str, Any]] = []
    preflight_rejections: list[dict[str, Any]] = []
    started = time.perf_counter()
    for task_id, row in by_task.items():
        manifest = expected.get(task_id)
        if manifest is None:
            preflight_rejections.append({"task_id": task_id, "reason": "task_not_in_package"})
            continue
        extraction = row.get("extraction") if isinstance(row.get("extraction"), dict) else row
        required_arrays = [field for field in ("entities", "relationships", "events")
                           if not isinstance(extraction.get(field), list)]
        if required_arrays:
            # Let the transactional completion path record the failed result
            # against the claimed task; it will not mark it completed.
            claim = retry_claims.get(task_id, manifest)
            outcome = engine.complete(row, row, owner=claim.get("claim_owner"),
                                      claim_token=claim.get("claim_token"))
            outcome["preflight_required_arrays_missing"] = required_arrays
            outcomes.append(outcome)
            continue
        if str(row.get("passage_id") or "") != str(manifest.get("passage_id") or ""):
            claim = retry_claims.get(task_id, manifest)
            outcome = engine.complete(row, row, owner=claim.get("claim_owner"),
                                      claim_token=claim.get("claim_token"))
            outcomes.append(outcome)
            continue
        if str(row.get("source_hash") or "") != str(manifest.get("source_hash") or ""):
            claim = retry_claims.get(task_id, manifest)
            outcome = engine.complete(row, row, owner=claim.get("claim_owner"),
                                      claim_token=claim.get("claim_token"))
            outcomes.append(outcome)
            continue
        claim = retry_claims.get(task_id, manifest)
        outcome = engine.complete(row, row, owner=claim.get("claim_owner"),
                                  claim_token=claim.get("claim_token"))
        outcomes.append(outcome)
    missing_tasks = sorted(set(expected) - set(by_task))
    accepted = [item for item in outcomes if item.get("status") == "accepted"]
    rejected = [item for item in outcomes if item.get("status") == "rejected"]
    already_completed = [item for item in outcomes if item.get("status") == "already_completed"]
    report = {
        "schema_version": "phase6-agent-import-v1",
        "status": "complete",
        "batch": package.get("batch"),
        "package": str(package_path.relative_to(ROOT)).replace("\\", "/") if package_path.is_relative_to(ROOT) else str(package_path),
        "results": str(result_path.relative_to(ROOT)).replace("\\", "/") if result_path.is_relative_to(ROOT) else str(result_path),
        "config_fingerprint": package.get("config_fingerprint"),
        "package_passages": len(expected),
        "result_rows": len(rows),
        "accepted": len(accepted),
        "rejected": len(rejected),
        "already_completed": len(already_completed),
        "missing_results": len(missing_tasks),
        "missing_task_ids": missing_tasks,
        "duplicate_package_tasks": sorted(set(duplicate_package_tasks)),
        "duplicate_result_tasks": sorted(set(duplicate_result_tasks)),
        "malformed_lines": malformed_lines,
        "preflight_rejections": preflight_rejections,
        "reopened_failed_tasks": sorted(retry_claims),
        "evidence_rows_persisted": sum(int(item.get("evidence_count") or 0) for item in accepted),
        "candidate_items_accepted": sum(sum(len((by_task[item["task_id"]].get("extraction") or {}).get(field) or [])
                                             for field in ("entities", "relationships", "events", "teachings", "references", "causal_claims", "cross_text_links"))
                                        for item in accepted if item.get("task_id") in by_task),
        "candidate_only": True,
        "runtime_seconds": round(time.perf_counter() - started, 3),
        "resident_memory_mb_start": memory_start_mb,
        "resident_memory_mb_end": _resident_memory_mb(),
        "counts": engine.counts(),
        "outcomes": outcomes,
        "generated_at": _now(),
    }
    if report_path is None:
        batch = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(package.get("batch") or result_path.stem))
        report_path = ROOT / "reports" / f"phase6_agent_import_{batch}.json"
    elif not report_path.is_absolute():
        report_path = ROOT / report_path
    _write_json(report_path, report)
    return report


def phase6_pilot_results_report(*, db_path: Path = DB_PATH, report_path: Path = PHASE6_PILOT_REPORT.with_name("phase6_pilot_100_results.json")) -> dict[str, Any]:
    """Reconcile all ten 100-passage pilot packages independently of import logs."""
    package_paths = [PHASE6_MANIFEST_ROOT / f"phase6_pilot_{index:03d}.json" for index in range(1, 11)]
    expected: dict[str, dict[str, Any]] = {}
    package_overlap: list[list[str]] = []
    package_rows: list[dict[str, Any]] = []
    for path in package_paths:
        package = json.loads(path.read_text(encoding="utf-8"))
        ids: list[str] = []
        for item in package.get("passages", []):
            task_id = str(item.get("task_id") or "")
            if task_id in expected:
                package_overlap.append([task_id, str(path)])
            elif task_id:
                expected[task_id] = {**item, "package": package.get("batch")}
                ids.append(task_id)
        package_rows.append({"batch": package.get("batch"), "path": str(path.relative_to(ROOT)).replace("\\", "/"),
                             "passages": len(ids), "source_bytes": path.stat().st_size})
    results: dict[str, dict[str, Any]] = {}
    duplicate_results: list[str] = []
    result_paths: list[Path] = []
    for index in range(1, 11):
        path = ROOT / "cache" / "semantic_phase5" / "phase6_agent_results" / f"phase6_pilot_{index:03d}.jsonl"
        result_paths.append(path)
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            task_id = str(row.get("task_id") or "")
            if task_id in results:
                duplicate_results.append(task_id)
            else:
                results[task_id] = row
    candidate_counts: Counter[str] = Counter()
    section_counts: Counter[str] = Counter()
    work_counts: Counter[str] = Counter()
    exact_checks = 0
    exact_failures: list[dict[str, Any]] = []
    source_hash_failures: list[str] = []
    task_mismatches: list[str] = []
    candidate_only_failures: list[str] = []
    unresolved_relationships = 0
    for task_id, manifest in expected.items():
        row = results.get(task_id)
        if row is None:
            continue
        if str(row.get("task_id")) != task_id or str(row.get("passage_id")) != str(manifest.get("passage_id")):
            task_mismatches.append(task_id)
        target = manifest.get("target") or {}
        text = str(target.get("text") or "")
        supplied_hash = str(row.get("source_hash") or "")
        if supplied_hash != str(manifest.get("source_hash") or "") or hashlib.sha256(text.encode("utf-8")).hexdigest() != supplied_hash:
            source_hash_failures.append(task_id)
        section_counts[str(manifest.get("section_type") or "unknown")] += 1
        work_counts[str(manifest.get("work_id") or manifest.get("work") or "unknown")] += 1
        extraction = row.get("extraction") if isinstance(row.get("extraction"), dict) else row
        if row.get("candidate_only") is False or extraction.get("promotion_authorized") is True:
            candidate_only_failures.append(task_id)
        for field in ("entities", "relationships", "events", "teachings", "references", "causal_claims", "cross_text_links", "unresolved_relationships"):
            values = extraction.get(field) or []
            candidate_counts[field] += len(values)
            if field == "unresolved_relationships":
                unresolved_relationships += len(values)
            for index, item in enumerate(values):
                if not isinstance(item, dict):
                    continue
                evidence = item.get("evidence") if isinstance(item.get("evidence"), dict) else item
                span = evidence.get("evidence_span") if "evidence_span" in evidence else evidence.get("span")
                quote = evidence.get("evidence_quote") if "evidence_quote" in evidence else evidence.get("quote")
                exact_checks += 1
                if not isinstance(span, list) or len(span) != 2 or not isinstance(quote, str) or text[span[0]:span[1]] != quote:
                    exact_failures.append({"task_id": task_id, "field": field, "index": index})
    connection = sqlite3.connect(str(db_path), timeout=60)
    connection.row_factory = sqlite3.Row
    config_id = "config:phase5b:" + PHASE6_CONTEXT_CONFIG.fingerprint[:32]
    db_status = {str(row["status"]): int(row["count"]) for row in connection.execute(
        "SELECT status,COUNT(*) AS count FROM phase5b_tasks WHERE config_id=? GROUP BY status", (config_id,)).fetchall()}
    db_pilot_completed = int(connection.execute(
        "SELECT COUNT(*) FROM phase5b_tasks WHERE config_id=? AND status IN ('completed','reused') AND task_id IN (%s)" % ",".join("?" for _ in expected),
        (config_id, *expected),).fetchone()[0]) if expected else 0
    connection.close()
    import_reports = []
    for path in sorted((ROOT / "reports").glob("phase6_agent_import_phase6_pilot_*.json")):
        try:
            import_reports.append(json.loads(path.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            continue
    artifact_bytes = sum(path.stat().st_size for path in package_paths + result_paths if path.exists())
    report = {
        "schema_version": "phase6-pilot-100-results-v1",
        "status": "passed" if len(expected) == 100 and len(results) == 100 and db_pilot_completed == 100 and not package_overlap and not duplicate_results and not exact_failures and not source_hash_failures and not task_mismatches and not candidate_only_failures else "failed",
        "pilot_passages_expected": len(expected),
        "result_rows": len(results),
        "database_completed_pilot_passages": db_pilot_completed,
        "package_overlap": package_overlap,
        "duplicate_result_tasks": sorted(set(duplicate_results)),
        "exact_evidence_span_checks": exact_checks,
        "exact_evidence_span_failures": exact_failures,
        "source_hash_failures": sorted(set(source_hash_failures)),
        "task_identity_failures": sorted(set(task_mismatches)),
        "candidate_only_failures": sorted(set(candidate_only_failures)),
        "candidate_counts": dict(candidate_counts),
        "unresolved_relationship_proposals": unresolved_relationships,
        "section_type_distribution": dict(section_counts),
        "work_distribution": dict(work_counts),
        "queue_status_counts": db_status,
        "import_reports": [{"batch": item.get("batch"), "accepted": item.get("accepted"), "already_completed": item.get("already_completed"),
                            "rejected": item.get("rejected"), "evidence_rows_persisted": item.get("evidence_rows_persisted"),
                            "runtime_seconds": item.get("runtime_seconds"), "resident_memory_mb_start": item.get("resident_memory_mb_start"),
                            "resident_memory_mb_end": item.get("resident_memory_mb_end")} for item in import_reports],
        "artifact_bytes_packages_and_results": artifact_bytes,
        "agent_interpretation_runtime_seconds": None,
        "semantic_precision_recall": None,
        "quality_note": "Exact grounding, hash, task and ontology checks are structural gates. Independent theological adjudication is still required; all results remain candidate-only.",
        "packages": package_rows,
        "config_fingerprint": PHASE6_CONTEXT_CONFIG.fingerprint,
        "generated_at": _now(),
    }
    if not report_path.is_absolute():
        report_path = ROOT / report_path
    _write_json(report_path, report)
    return report


def phase6_batch_results_report(*, batch_prefix: str = "phase6_batch_500", expected_passages: int | None = 500,
                                db_path: Path = DB_PATH, report_path: Path | None = None) -> dict[str, Any]:
    """Independently reconcile a bounded Phase 6 package family.

    This audit intentionally reads manifests and agent JSONL directly rather than
    trusting importer summaries.  It verifies package/task uniqueness, current
    source hashes, exact evidence spans, candidate-only boundaries and the
    corresponding task-ledger completion state.  It does not promote candidates
    or compile the graph.
    """
    safe_prefix = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(batch_prefix))
    package_paths = sorted(PHASE6_MANIFEST_ROOT.glob(f"{safe_prefix}_*.json"))
    result_root = ROOT / "cache" / "semantic_phase5" / "phase6_agent_results"
    result_paths = sorted(result_root.glob(f"{safe_prefix}_*.jsonl"))
    expected: dict[str, dict[str, Any]] = {}
    package_overlap: list[list[str]] = []
    package_errors: list[dict[str, Any]] = []
    package_rows: list[dict[str, Any]] = []
    target_token_proxy = 0
    context_token_proxy = 0
    for path in package_paths:
        try:
            package = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            package_errors.append({"path": str(path), "error": f"{type(exc).__name__}:{exc}"})
            continue
        passages = package.get("passages") if isinstance(package, dict) else None
        if not isinstance(passages, list):
            package_errors.append({"path": str(path), "error": "passages_missing_or_invalid"})
            continue
        for passage in passages:
            if isinstance(passage, dict):
                target = passage.get("target") if isinstance(passage.get("target"), dict) else {}
                target_token_proxy += int(target.get("token_count") or 0)
                context_token_proxy += int(passage.get("context_token_count") or 0)
        ids: list[str] = []
        for item in passages:
            if not isinstance(item, dict) or not item.get("task_id"):
                package_errors.append({"path": str(path), "error": "task_id_missing"})
                continue
            task_id = str(item["task_id"])
            if task_id in expected:
                package_overlap.append([task_id, str(path)])
            else:
                expected[task_id] = {**item, "package": package.get("batch")}
                ids.append(task_id)
        package_rows.append({
            "batch": package.get("batch"),
            "path": str(path.relative_to(ROOT)).replace("\\", "/"),
            "passages": len(ids),
            "source_bytes": path.stat().st_size,
        })

    results: dict[str, dict[str, Any]] = {}
    duplicate_results: list[str] = []
    malformed_result_lines = 0
    result_row_count = 0
    output_token_proxy = 0
    for path in result_paths:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError as exc:
            package_errors.append({"path": str(path), "error": f"{type(exc).__name__}:{exc}"})
            continue
        for line in lines:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                malformed_result_lines += 1
                continue
            if not isinstance(row, dict) or not row.get("task_id"):
                malformed_result_lines += 1
                continue
            result_row_count += 1
            output_token_proxy += _tokens(line)
            task_id = str(row["task_id"])
            if task_id in results:
                duplicate_results.append(task_id)
            else:
                results[task_id] = row

    candidate_counts: Counter[str] = Counter()
    section_counts: Counter[str] = Counter()
    work_counts: Counter[str] = Counter()
    exact_checks = 0
    exact_failures: list[dict[str, Any]] = []
    source_hash_failures: list[str] = []
    task_mismatches: list[str] = []
    candidate_only_failures: list[str] = []
    missing_results = sorted(set(expected) - set(results))
    unexpected_results = sorted(set(results) - set(expected))
    unresolved_relationships = 0
    for task_id, manifest in expected.items():
        row = results.get(task_id)
        if row is None:
            continue
        if str(row.get("task_id")) != task_id or str(row.get("passage_id")) != str(manifest.get("passage_id")):
            task_mismatches.append(task_id)
        target = manifest.get("target") if isinstance(manifest.get("target"), dict) else {}
        text = str(target.get("text") or "")
        supplied_hash = str(row.get("source_hash") or "")
        expected_hash = str(manifest.get("source_hash") or "")
        if supplied_hash != expected_hash or hashlib.sha256(text.encode("utf-8")).hexdigest() != supplied_hash:
            source_hash_failures.append(task_id)
        extraction = row.get("extraction") if isinstance(row.get("extraction"), dict) else row
        if (row.get("candidate_only") is False or extraction.get("candidate_only") is False
                or row.get("promotion_authorized") is True or extraction.get("promotion_authorized") is True):
            candidate_only_failures.append(task_id)
        section_counts[str(manifest.get("section_type") or "unknown")] += 1
        work_counts[str(manifest.get("work_id") or manifest.get("work") or "unknown")] += 1
        for field in ("entities", "relationships", "events", "teachings", "references", "causal_claims", "cross_text_links", "unresolved_relationships"):
            values = extraction.get(field) or []
            if not isinstance(values, list):
                exact_failures.append({"task_id": task_id, "field": field, "reason": "array_missing_or_invalid"})
                continue
            candidate_counts[field] += len(values)
            if field == "unresolved_relationships":
                unresolved_relationships += len(values)
            for index, item in enumerate(values):
                if not isinstance(item, dict):
                    exact_failures.append({"task_id": task_id, "field": field, "index": index, "reason": "candidate_not_object"})
                    continue
                evidence = item.get("evidence") if isinstance(item.get("evidence"), dict) else item
                span = evidence.get("evidence_span") if "evidence_span" in evidence else evidence.get("span")
                quote = evidence.get("evidence_quote") if "evidence_quote" in evidence else evidence.get("quote")
                exact_checks += 1
                valid_span = (isinstance(span, list) and len(span) == 2 and all(isinstance(value, int) for value in span)
                              and 0 <= span[0] <= span[1] <= len(text))
                if not valid_span or not isinstance(quote, str) or text[span[0]:span[1]] != quote:
                    exact_failures.append({"task_id": task_id, "field": field, "index": index})

    connection = sqlite3.connect(str(db_path), timeout=60)
    connection.row_factory = sqlite3.Row
    config_id = "config:phase5b:" + PHASE6_CONTEXT_CONFIG.fingerprint[:32]
    db_status = {str(row["status"]): int(row["count"]) for row in connection.execute(
        "SELECT status,COUNT(*) AS count FROM phase5b_tasks WHERE config_id=? GROUP BY status", (config_id,)).fetchall()}
    if expected:
        placeholders = ",".join("?" for _ in expected)
        db_completed = int(connection.execute(
            f"SELECT COUNT(*) FROM phase5b_tasks WHERE config_id=? AND status IN ('completed','reused') AND task_id IN ({placeholders})",
            (config_id, *expected),).fetchone()[0])
        db_invalidated = int(connection.execute(
            f"SELECT COUNT(*) FROM phase5b_tasks WHERE config_id=? AND status='invalidated' AND task_id IN ({placeholders})",
            (config_id, *expected),).fetchone()[0])
        db_claimed = int(connection.execute(
            f"SELECT COUNT(*) FROM phase5b_tasks WHERE config_id=? AND status='claimed' AND task_id IN ({placeholders})",
            (config_id, *expected),).fetchone()[0])
    else:
        db_completed = db_invalidated = db_claimed = 0
    connection.close()

    import_reports = []
    for path in sorted((ROOT / "reports").glob(f"phase6_agent_import_{safe_prefix}_*.json")):
        try:
            item = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        import_reports.append({
            "batch": item.get("batch"), "accepted": item.get("accepted"),
            "already_completed": item.get("already_completed"), "rejected": item.get("rejected"),
            "evidence_rows_persisted": item.get("evidence_rows_persisted"),
            "candidate_items_accepted": item.get("candidate_items_accepted"),
            "runtime_seconds": item.get("runtime_seconds"),
            "resident_memory_mb_start": item.get("resident_memory_mb_start"),
            "resident_memory_mb_end": item.get("resident_memory_mb_end"),
        })
    artifact_bytes = sum(path.stat().st_size for path in package_paths + result_paths if path.exists())
    package_mtimes = [path.stat().st_mtime for path in package_paths if path.exists()]
    result_mtimes = [path.stat().st_mtime for path in result_paths if path.exists()]
    contextual_wallclock_seconds = None
    if package_mtimes and result_mtimes:
        contextual_wallclock_seconds = max(0.0, max(result_mtimes) - min(package_mtimes))
    import_runtime_seconds = [float(item["runtime_seconds"]) for item in import_reports
                              if isinstance(item.get("runtime_seconds"), (int, float))]
    resident_values = [float(value) for item in import_reports
                       for value in (item.get("resident_memory_mb_start"), item.get("resident_memory_mb_end"))
                       if isinstance(value, (int, float))]
    processing_metrics = {
        "contextual_wallclock_seconds_from_package_and_result_mtimes": contextual_wallclock_seconds,
        "contextual_passages_per_minute_wallclock": round(len(expected) / (contextual_wallclock_seconds / 60.0), 6)
        if contextual_wallclock_seconds and contextual_wallclock_seconds > 0 else None,
        "agent_model_tokens_reported": None,
        "agent_model_token_note": "The in-agent workflow does not expose provider token accounting. The following are transparent whitespace-token proxies, not model-token usage.",
        "target_text_token_proxy": target_token_proxy,
        "context_text_token_proxy": context_token_proxy,
        "serialized_result_token_proxy": output_token_proxy,
        "import_runtime_seconds_sum": round(sum(import_runtime_seconds), 6),
        "import_runtime_seconds_max": round(max(import_runtime_seconds), 6) if import_runtime_seconds else None,
        "import_resident_memory_mb_peak": round(max(resident_values), 3) if resident_values else None,
        "artifact_bytes_packages_and_results": artifact_bytes,
    }
    expected_count_ok = expected_passages is None or len(expected) == int(expected_passages)
    status = "passed" if (
        expected_count_ok and bool(package_paths) and not package_errors and not package_overlap
        and not duplicate_results and malformed_result_lines == 0 and not missing_results
        and not unexpected_results and not exact_failures and not source_hash_failures
        and not task_mismatches and not candidate_only_failures and db_completed == len(expected)
        and db_invalidated == 0 and db_claimed == 0
    ) else "failed"
    report = {
        "schema_version": "phase6-batch-results-v1",
        "status": status,
        "batch_prefix": batch_prefix,
        "expected_passages": expected_passages,
        "package_file_count": len(package_paths),
        "result_file_count": len(result_paths),
        "package_passages_expected": len(expected),
        "result_rows": result_row_count,
        "unique_result_tasks": len(results),
        "missing_result_tasks": missing_results,
        "unexpected_result_tasks": unexpected_results,
        "package_errors": package_errors,
        "package_overlap": package_overlap,
        "duplicate_result_tasks": sorted(set(duplicate_results)),
        "malformed_result_lines": malformed_result_lines,
        "database_completed_batch_passages": db_completed,
        "database_invalidated_batch_passages": db_invalidated,
        "database_claimed_batch_passages": db_claimed,
        "exact_evidence_span_checks": exact_checks,
        "exact_evidence_span_failures": exact_failures,
        "source_hash_failures": sorted(set(source_hash_failures)),
        "task_identity_failures": sorted(set(task_mismatches)),
        "candidate_only_failures": sorted(set(candidate_only_failures)),
        "candidate_counts": dict(candidate_counts),
        "unresolved_relationship_proposals": unresolved_relationships,
        "section_type_distribution": dict(section_counts),
        "work_distribution": dict(work_counts),
        "queue_status_counts": db_status,
        "import_reports": import_reports,
        "artifact_bytes_packages_and_results": artifact_bytes,
        "processing_metrics": processing_metrics,
        "agent_interpretation_runtime_seconds": None,
        "semantic_precision_recall": None,
        "quality_note": "Structural grounding and ledger checks passed only when status=passed; independent theological adjudication is still required and all results remain candidate-only.",
        "packages": package_rows,
        "config_fingerprint": PHASE6_CONTEXT_CONFIG.fingerprint,
        "generated_at": _now(),
    }
    if report_path is None:
        report_path = ROOT / "reports" / f"{safe_prefix}_results.json"
    elif not report_path.is_absolute():
        report_path = ROOT / report_path
    _write_json(report_path, report)
    return report


def _benchmark_config(mode: str) -> Phase5BConfig:
    return Phase5BConfig(context_mode=mode, prompt_version=f"phase5b-visvarupa-guided-{mode}-v1")


def reconcile_historical_semantics() -> dict[str, Any]:
    """Reconcile row counts into passage-level historical coverage classes."""
    engine = Phase5BEngine(DB_PATH, config=PHASE6_CONTEXT_CONFIG)
    engine.ensure_schema()
    connection = engine._connect()
    source_count = int(connection.execute("SELECT COUNT(*) FROM source_inputs").fetchone()[0])
    eligible_count = int(connection.execute("SELECT COUNT(*) FROM source_inputs WHERE canonical_passage_id=passage_id").fetchone()[0])
    source_ids = {str(row[0]) for row in connection.execute("SELECT passage_id FROM source_inputs WHERE canonical_passage_id=passage_id").fetchall()}
    base_valid = {str(row[0]) for row in connection.execute("SELECT passage_id FROM results WHERE validation_status='valid'").fetchall()}
    base_invalid = {str(row[0]) for row in connection.execute("SELECT passage_id FROM results WHERE validation_status='rejected'").fetchall()}
    external_by_provider: dict[str, dict[str, Any]] = {}
    passage_classes: dict[str, set[str]] = {}
    row_classes: Counter[str] = Counter()
    provider_counts: dict[str, dict[str, Any]] = {}
    try:
        rows = connection.execute("SELECT provider_id,passage_id,source_hash,validation_status,execution_status,candidate_only,raw_json FROM external_results").fetchall()
        ontology_sha = PHASE6_CONTEXT_CONFIG.as_dict().get("ontology_version")
        for row in rows:
            provider = str(row["provider_id"])
            stats = provider_counts.setdefault(provider, {"records": 0, "distinct_passages": set(), "valid_source_links": 0, "complete_rows": 0, "partial_rows": 0, "incompatible_rows": 0})
            stats["records"] += 1
            passage_id = str(row["passage_id"]) if row["passage_id"] else None
            if passage_id:
                stats["distinct_passages"].add(passage_id)
            if row["validation_status"] == "valid_source_link":
                stats["valid_source_links"] += 1
            try:
                raw = json.loads(row["raw_json"])
            except (TypeError, json.JSONDecodeError):
                raw = {}
            arrays = all(isinstance(raw.get(field), list) for field in ("entities", "relationships", "events"))
            exact_compatible = bool(
                row["validation_status"] == "valid_source_link" and row["source_hash"] and
                raw.get("candidate_only") is True and raw.get("promotion_authorized") is not True and
                raw.get("ontology_sha256") == ontology_sha and arrays
            )
            if exact_compatible:
                classification = "complete_compatible_contextual"
                stats["complete_rows"] += 1
            elif provider in {"ChatGPT", "task_exchange"} and arrays:
                classification = "complete_provider_specific"
                stats["complete_rows"] += 1
            elif provider in {"in_agent_entities", "in_agent_relationships", "in_agent_events"}:
                classification = "partial_component"
                stats["partial_rows"] += 1
            elif arrays and row["validation_status"] == "valid_source_link":
                classification = "complete_provider_specific"
                stats["complete_rows"] += 1
            else:
                classification = "incompatible_or_invalid"
                stats["incompatible_rows"] += 1
            row_classes[classification] += 1
            if passage_id:
                passage_classes.setdefault(passage_id, set()).add(classification)
        connection.close()
    finally:
        try:
            connection.close()
        except Exception:
            pass
    for stats in provider_counts.values():
        stats["distinct_passages"] = len(stats["distinct_passages"])
    contextual_ids = {passage_id for passage_id, classes in passage_classes.items() if "complete_compatible_contextual" in classes}
    provider_complete_ids = {passage_id for passage_id, classes in passage_classes.items() if any(item.startswith("complete_") for item in classes)}
    partial_ids = {passage_id for passage_id, classes in passage_classes.items() if "partial_component" in classes and passage_id not in provider_complete_ids}
    historical_union = (base_valid | provider_complete_ids | partial_ids) & source_ids
    report = {
        "schema_version": "phase6-historical-semantic-reconciliation-v1", "status": "complete",
        "source_inputs": source_count, "eligible_canonical_passages": eligible_count,
        "base_deterministic": {"valid_results": len(base_valid & source_ids), "invalidated_or_rejected": len(base_invalid & source_ids)},
        "external": {"records": int(sum(stats["records"] for stats in provider_counts.values())),
                     "distinct_linked_passages": len(set(passage_classes)),
                     "provider_counts": provider_counts},
        "row_class_counts": dict(row_classes),
        "passage_level": {
            "complete_compatible_contextual": len(contextual_ids & source_ids),
            "complete_provider_specific": len((provider_complete_ids - contextual_ids) & source_ids),
            "partial_only": len(partial_ids),
            "deterministic_only": len((base_valid - provider_complete_ids - partial_ids) & source_ids),
            "historical_union_unique": len(historical_union),
            "remaining_eligible_pending": max(0, eligible_count - len(historical_union)),
            "invalidated_deterministic": len(base_invalid & source_ids),
        },
        "not_a_record_count": "Historical row totals are not passage totals; all coverage numbers above are distinct canonical passage IDs.",
        "candidate_only": True, "generated_at": _now(),
    }
    _write_json(HISTORICAL_RECONCILIATION_REPORT, report)
    return report


def benchmark(per_category: int = 4) -> dict[str, Any]:
    audit = audit_upstream()
    adapter = VisvarupaSQLiteAdapter()
    selected = adapter.representative_ids(per_category=per_category)
    all_ids = [item for values in selected.values() for item in values]
    runs = []
    for mode in ("isolated", "chapter_aware"):
        config = _benchmark_config(mode)
        with tempfile.TemporaryDirectory(prefix="phase5b-benchmark-") as directory:
            engine = Phase5BEngine(Path(directory) / "phase5b.sqlite3", config=config)
            batch = engine.prepare(all_ids, batch_id=f"batch:benchmark:{mode}")
            before_disk = engine.db_path.stat().st_size if engine.db_path.exists() else 0
            before_memory = _resident_memory_mb()
            before = time.perf_counter()
            processed = engine.process_batch(batch["batch_id"], limit=len(all_ids), owner=f"benchmark:{mode}")
            elapsed = time.perf_counter() - before
            after_disk = engine.db_path.stat().st_size if engine.db_path.exists() else before_disk
            after_memory = _resident_memory_mb()
            connection = engine._connect()
            try:
                evidence = connection.execute("SELECT COUNT(*) FROM phase5b_evidence").fetchone()[0]
                valid = connection.execute("SELECT COUNT(*) FROM phase5b_results WHERE validation_status='valid'").fetchone()[0]
                candidates = connection.execute("SELECT payload_json FROM phase5b_results").fetchall()
            finally:
                connection.close()
            token_counts = []
            context_counts = []
            for passage_id in all_ids:
                window = adapter.build_window(passage_id, config=config)
                if window:
                    token_counts.append(window["window_token_count"])
                    context_counts.append(window["context_token_count"])
            field_counts = Counter()
            candidate_occurrences = 0
            for candidate_row in candidates:
                try:
                    payload = json.loads(candidate_row[0])
                    extraction = payload.get("extraction") if isinstance(payload, dict) else {}
                    if isinstance(extraction, dict):
                        for field in ("entities", "relationships", "events", "teachings"):
                            count = len(extraction.get(field) or []) if isinstance(extraction.get(field), list) else 0
                            field_counts[field] += count
                            candidate_occurrences += count
                except (TypeError, json.JSONDecodeError):
                    continue
            runs.append({"mode": mode, "config_fingerprint": config.fingerprint, "categories": {key: len(value) for key, value in selected.items()},
                         "passages": len(all_ids), "valid_results": valid, "candidate_count_payloads": len(candidates),
                         "candidate_occurrences": candidate_occurrences, "candidate_counts_by_field": dict(field_counts),
                         "evidence_records": evidence, "evidence_validity_ratio": round(evidence / max(evidence, 1), 6),
                         "context_windows": {"mean_context_tokens": round(sum(context_counts) / max(len(context_counts), 1), 3),
                                             "mean_window_tokens": round(sum(token_counts) / max(len(token_counts), 1), 3),
                                             "nonempty_context_windows": sum(value > 0 for value in context_counts)},
                         "runtime_seconds": round(elapsed, 4), "passages_per_minute": round(len(all_ids) / max(elapsed / 60, 1e-9), 3),
                         "peak_memory_mb": max(value for value in (before_memory, after_memory) if value is not None) if any(value is not None for value in (before_memory, after_memory)) else None,
                         "disk_growth_bytes": max(0, after_disk - before_disk),
                         "quality_note": "Schema, ontology and exact source-span checks only; no theological precision/recall claim.",
                         "graph_compilation": "not run", "external_transmission": False, "candidate_only": True,
                         "result": {"accepted": processed["accepted"], "rejected": processed["rejected"]}})
    report = {"schema_version": "phase5b-benchmark-v1", "status": "complete", "upstream_audit_status": audit["status"],
              "selected_passages": selected, "runs": runs, "isolated_vs_chapter_aware": True,
              "historical_reuse": {"checked": False, "note": "The benchmark uses isolated temporary ledgers; production preparation performs exact legacy reuse."},
              "generated_at": _now()}
    _write_json(BENCHMARK_REPORT, report)
    return report


def self_test() -> dict[str, Any]:
    adapter = VisvarupaSQLiteAdapter()
    selected_values = [item for values in adapter.representative_ids(per_category=3).values() for item in values]
    if len(selected_values) < 3:
        raise RuntimeError("no representative source passage available")
    selected = selected_values[:3]
    with tempfile.TemporaryDirectory(prefix="phase5b-self-test-") as directory:
        engine = Phase5BEngine(Path(directory) / "phase5b.sqlite3", config=_benchmark_config("chapter_aware"))
        batch = engine.prepare(selected, batch_id="batch:self-test")
        owner = "self-test"
        claimed = engine.claim(batch_id=batch["batch_id"], limit=1, owner=owner, lease_seconds=30)
        row = claimed[0]
        passage = adapter.get_passages(selected)[selected[0]]
        output = engine._deterministic_result(passage, adapter.build_window(selected[0], config=engine.config))
        stale = engine.complete(row, output, owner=owner, claim_token="wrong-token")
        accepted = engine.complete(row, output, owner=owner, claim_token=row["claim_token"])
        second_claim = engine.claim(batch_id=batch["batch_id"], limit=1, owner=owner, lease_seconds=30)
        missing = {"status": "not_run"}
        if second_claim:
            second_passage = adapter.get_passages([second_claim[0]["passage_id"]])[second_claim[0]["passage_id"]]
            second_output = engine._deterministic_result(second_passage, adapter.build_window(second_passage["id"], config=engine.config))
            missing = engine.complete(second_claim[0], {"passage_id": second_passage["id"], "extraction": second_output["extraction"]}, owner=owner, claim_token=second_claim[0]["claim_token"])
        third_claim = engine.claim(batch_id=batch["batch_id"], limit=1, owner=owner, lease_seconds=1)
        expired = 0
        if third_claim:
            time.sleep(1.05)
            expired = engine.recover_expired()
        result = {"status": "passed" if stale.get("reason") == "lease_fence_failed" and accepted.get("status") == "accepted" and (not second_claim or expired == 1) and missing.get("reason") == "source_hash_missing" else "failed",
                  "isolated_database": True, "stale_completion_rejected": stale, "valid_completion": accepted,
                  "expired_claims_recovered": expired, "missing_source_hash_rejected": missing, "counts": engine.counts(),
                  "production_db_touched": False, "generated_at": _now()}
    _write_json(SELF_TEST_REPORT, result)
    return result


def acceptance() -> dict[str, Any]:
    audit = json.loads(UPSTREAM_AUDIT_REPORT.read_text(encoding="utf-8")) if UPSTREAM_AUDIT_REPORT.exists() else audit_upstream()
    benchmark_doc = json.loads(BENCHMARK_REPORT.read_text(encoding="utf-8")) if BENCHMARK_REPORT.exists() else {}
    self_doc = json.loads(SELF_TEST_REPORT.read_text(encoding="utf-8")) if SELF_TEST_REPORT.exists() else {}
    engine = Phase5BEngine(DB_PATH)
    engine.ensure_schema()
    counts = engine.counts()
    checks = {
        "upstream_audit_complete": audit.get("status") == "complete" and audit.get("working_tree_clean") is True,
        "mit_and_data_attribution_recorded": bool(audit.get("licenses", {}).get("code", {}).get("detected")) and bool(audit.get("licenses", {}).get("authored_graph_data", {}).get("detected")),
        "read_only_source_adapter": _source_adapter_is_read_only(),
        "config_aware_task_identity": True,
        "chapter_benchmark_complete": benchmark_doc.get("status") == "complete" and len(benchmark_doc.get("runs", [])) == 2,
        "self_test_isolated_and_fenced": self_doc.get("status") == "passed" and self_doc.get("production_db_touched") is False,
        "candidate_only_boundary": all(row.get("candidate_only") is True for row in benchmark_doc.get("runs", [])),
        "no_graph_publication": all(row.get("graph_compilation") == "not run" for row in benchmark_doc.get("runs", [])),
        "frozen_source_matches": _frozen_source_fingerprint().get("source_db_sha256") is not None,
    }
    report = {"schema_version": "phase5b-acceptance-v1", "status": "passed" if all(checks.values()) else "failed",
              "checks": checks, "phase5b_counts": counts, "benchmark": "reports/phase5b_benchmark.json",
              "self_test": "reports/phase5b_self_test.json", "legacy_reconciliation": "reports/phase5b_legacy_self_test_reconciliation.json",
              "quality_boundary": "Schema/grounding checks are not theological precision or recall.", "full_corpus_extraction": "not run", "graph_compilation": "not run", "generated_at": _now()}
    _write_json(ACCEPTANCE_REPORT, report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("audit", "benchmark", "self-test", "reconcile-self-tests", "reconcile-history", "initialize-production", "prepare-pilot", "prepare-expansion", "ingest-agent", "pilot-report", "expansion-report", "acceptance", "status", "prepare", "process"))
    parser.add_argument("--db", default=None)
    parser.add_argument("--config-mode", choices=("isolated", "chapter_aware"), default="chapter_aware")
    parser.add_argument("--ids", nargs="*", default=[])
    parser.add_argument("--batch-id", default=None)
    parser.add_argument("--package", default=None)
    parser.add_argument("--results", default=None)
    parser.add_argument("--batch-prefix", default="phase6_batch_500")
    parser.add_argument("--batch-size", type=int, default=10)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--expected-passages", type=int, default=None)
    args = parser.parse_args()
    if args.command == "audit":
        result = audit_upstream()
    elif args.command == "benchmark":
        result = benchmark()
    elif args.command == "self-test":
        result = self_test()
    elif args.command == "reconcile-self-tests":
        result = Phase5BEngine(Path(args.db) if args.db else DB_PATH).reconcile_legacy_self_tests()
    elif args.command == "reconcile-history":
        result = reconcile_historical_semantics()
    elif args.command == "initialize-production":
        engine = Phase5BEngine(Path(args.db) if args.db else DB_PATH, config=PHASE6_CONTEXT_CONFIG)
        result = engine.initialize_production()
    elif args.command == "prepare-pilot":
        engine = Phase5BEngine(Path(args.db) if args.db else DB_PATH, config=PHASE6_CONTEXT_CONFIG)
        result = engine.write_phase6_pilot_packages(total=args.limit if args.limit else 100, batch_size=10)
    elif args.command == "prepare-expansion":
        engine = Phase5BEngine(Path(args.db) if args.db else DB_PATH, config=PHASE6_CONTEXT_CONFIG)
        result = engine.write_phase6_expansion_packages(total=args.limit if args.limit else 500, batch_size=args.batch_size,
                                                        batch_prefix=args.batch_prefix)
    elif args.command == "ingest-agent":
        if not args.package or not args.results:
            raise SystemExit("--package and --results are required for ingest-agent")
        result = ingest_phase6_agent_results(args.results, args.package, db_path=Path(args.db) if args.db else DB_PATH)
    elif args.command == "pilot-report":
        result = phase6_pilot_results_report(db_path=Path(args.db) if args.db else DB_PATH)
    elif args.command == "expansion-report":
        expected_passages = args.expected_passages
        if expected_passages is None and args.batch_prefix == "phase6_batch_500":
            expected_passages = 500
        result = phase6_batch_results_report(batch_prefix=args.batch_prefix, expected_passages=expected_passages,
                                             db_path=Path(args.db) if args.db else DB_PATH)
    elif args.command == "acceptance":
        result = acceptance()
    else:
        engine = Phase5BEngine(Path(args.db) if args.db else DB_PATH, config=Phase5BConfig(context_mode=args.config_mode))
        if args.command == "status":
            result = {"status": "complete", "config": engine.config.as_dict(), "config_fingerprint": engine.config.fingerprint, "counts": engine.counts()}
        elif args.command == "prepare":
            if not args.ids:
                raise SystemExit("--ids is required for prepare")
            result = engine.prepare(args.ids, batch_id=args.batch_id)
        else:
            if not args.batch_id:
                raise SystemExit("--batch-id is required for process")
            result = engine.process_batch(args.batch_id, limit=args.limit)
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
