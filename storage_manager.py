"""Auditable storage and artifact lifecycle management.

The knowledge graph keeps canonical source and graph artifacts locally.  This
module manages only rebuildable/derived storage and never removes an
authoritative artifact without an explicit execution flag and an integrity
gate.  Source HTML is compressed losslessly after its raw hash has been
verified against the canonical passage registry; the fetcher can read the
compressed representation transparently.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import shutil
import subprocess
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


ROOT = Path(__file__).resolve().parent
POLICY_PATH = ROOT / "config" / "storage_policy.json"
DEFAULT_AUDIT_PATH = ROOT / "reports" / "storage_audit.json"
DEFAULT_CLEANUP_PATH = ROOT / "reports" / "storage_cleanup.json"
DEFAULT_CLEANUP_HISTORY_PATH = ROOT / "reports" / "storage_cleanup_history.jsonl"
DEFAULT_BUDGET_PATH = ROOT / "reports" / "storage_budget.json"
DEFAULT_RESTORATION_PATH = ROOT / "reports" / "storage_restoration_verification.json"
DEFAULT_REPOSITORY_GUARD_PATH = ROOT / "reports" / "repository_guard.json"
DEFAULT_REPOSITORY_MANIFEST_PATH = ROOT / "reports" / "repository_migration_manifest.jsonl"
DEFAULT_DEDUP_REPORT_PATH = ROOT / "reports" / "storage_deduplication.json"
DEFAULT_DEDUP_PREVIEW_PATH = ROOT / "reports" / "storage_deduplication_preview.json"
DEFAULT_LARGE_TRACKED_FILE_BYTES = 50 * 1024 * 1024
REBUILDABLE_INDEX_RULES = (
    ("cache/passage_overlap_audit.sqlite", "reports/passage_overlap_audit.json", "passage_overlap_audit", None),
    ("cache/normalized_graph.sqlite3", "reports/normalized_store.json", "normalized_graph", "reports/normalized_store_verification.json"),
)
GENERATED_REPOSITORY_PREFIXES = (
    "cache",
    "corpus",
    "graph",
    "registry",
    "data/ChatGPT",
    "data/source_archive",
    "data/source_store",
    "reports",
)
HARDLINK_DEDUP_PREFIXES = ("graph/", "reports/")
HARDLINK_DEDUP_EXACT_PATHS = frozenset({
    "registry/candidates.jsonl",
    "registry/normalized_candidates.jsonl",
    # These are immutable, derived recovery/result snapshots.  The importers
    # publish replacements atomically, so a later write detaches safely from
    # the shared inode.  Keep the scope explicit; do not deduplicate cache
    # files generally.
    "cache/in_agent_semantic/chatgpt_recovery/reconciled_existing_results.jsonl",
    "cache/in_agent_semantic/chatgpt_recovery/results_001.jsonl",
    "cache/in_agent_semantic/results_0ecece5965fdc01c3a4661e9.jsonl",
    "cache/in_agent_semantic/results_9656549bfca318ea6aa8b809.jsonl",
    "data/ChatGPT/chatgpt_batch13_500_report.json",
    "data/ChatGPT/chatgpt_batch13_500_report (1).json",
})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _read_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    if not path.exists():
        return ()
    rows: list[dict[str, Any]] = []
    try:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                value = json.loads(line)
                if isinstance(value, dict):
                    rows.append(value)
    except (OSError, json.JSONDecodeError):
        return ()
    return rows


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def _append_jsonl(path: Path, value: dict[str, Any]) -> None:
    """Append one durable lifecycle receipt without rewriting prior history."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _file_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _file_identity(path: Path) -> tuple[int, int] | None:
    """Return the filesystem identity used to detect existing hard links."""
    try:
        stat = path.stat()
    except OSError:
        return None
    return (int(getattr(stat, "st_dev", 0)), int(getattr(stat, "st_ino", 0)))


def _physical_bytes_estimate(files: Iterable[Path] | None = None) -> int:
    """Estimate physical bytes by counting each inode once.

    This is an allocation-independent lower-level measurement for hard-linked
    files. The ordinary storage audit intentionally continues to report
    logical path bytes as well.
    """
    paths = files if files is not None else _iter_files(ROOT, include_git=False)
    seen: set[tuple[int, int]] = set()
    total = 0
    for path in paths:
        identity = _file_identity(path)
        if identity is None or identity in seen:
            continue
        seen.add(identity)
        total += _file_size(path)
    return total


def _is_generated_repository_path(path: str) -> bool:
    """Return whether a repository-relative path is generated/local data."""
    normalized = str(path).replace("\\", "/").lstrip("./")
    if normalized == ".gitkeep":
        return False
    return any(
        normalized == prefix or normalized.startswith(prefix + "/")
        for prefix in GENERATED_REPOSITORY_PREFIXES
    )


def _git_tracked_paths() -> tuple[list[str], str | None]:
    """Read tracked paths without mutating Git or relying on shell parsing."""
    try:
        result = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=ROOT,
            check=True,
            capture_output=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        return [], str(exc)
    values = [value for value in result.stdout.decode("utf-8", errors="replace").split("\0") if value]
    return values, None


def _git_tracked_records() -> tuple[list[dict[str, Any]], str | None]:
    """Return Git index identities without reading or changing repository data."""
    try:
        result = subprocess.run(
            ["git", "ls-files", "--stage", "-z"],
            cwd=ROOT,
            check=True,
            capture_output=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        return [], str(exc)
    records: list[dict[str, Any]] = []
    for item in result.stdout.decode("utf-8", errors="replace").split("\0"):
        if not item:
            continue
        header, separator, path = item.partition("\t")
        fields = header.split()
        if not separator or len(fields) < 3:
            continue
        records.append({"path": path, "mode": fields[0], "git_blob_sha1": fields[1], "stage": fields[2]})
    return records, None


def repository_manifest(*, output: Path = DEFAULT_REPOSITORY_MANIFEST_PATH,
                        hash_present: bool = False) -> dict[str, Any]:
    """Write a complete, reviewable manifest of paths tracked by Git.

    The manifest is additive and read-only. Git blob IDs identify the indexed
    content even when a guarded cleanup has removed the working-tree copy.
    Optional working-tree SHA-256 values are available for an explicit,
    potentially slower audit.
    """
    started = time.perf_counter()
    records, git_error = _git_tracked_records()
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".tmp")
    count = 0
    generated_count = 0
    generated_bytes = 0
    missing_count = 0
    hashed_count = 0
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            relative = str(record["path"]).replace("\\", "/")
            path = ROOT / relative
            present = path.is_file()
            size = _file_size(path) if present else 0
            generated = _is_generated_repository_path(relative)
            if generated:
                generated_count += 1
                generated_bytes += size
            if not present:
                missing_count += 1
            working_sha256 = None
            if hash_present and present:
                working_sha256 = _sha256_file(path)
                hashed_count += 1
            row = {
                "path": relative,
                "role": _classify(Path(relative)),
                "generated_or_local": generated,
                "working_tree_status": "present" if present else "missing",
                "working_tree_bytes": size,
                "working_tree_sha256": working_sha256,
                **record,
            }
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            count += 1
    os.replace(temporary, output)
    return {
        "schema_version": "repository-migration-manifest-v1",
        "generated_at": _now(),
        "manifest_path": str(output.relative_to(ROOT)).replace("\\", "/") if output.is_relative_to(ROOT) else str(output),
        "git_error": git_error,
        "tracked_file_count": count,
        "tracked_generated_file_count": generated_count,
        "tracked_generated_bytes": generated_bytes,
        "missing_tracked_file_count": missing_count,
        "working_tree_hash_count": hashed_count,
        "runtime_seconds": round(time.perf_counter() - started, 3),
    }


def repository_guard(*, large_file_bytes: int = DEFAULT_LARGE_TRACKED_FILE_BYTES,
                     write_manifest: bool = False, hash_manifest_files: bool = False) -> dict[str, Any]:
    """Audit tracked generated data before a commit or repository migration.

    This is deliberately read-only. Existing tracked artifacts are reported so
    the owner can migrate them with an explicit, reviewable Git operation; the
    guard never removes files or rewrites history.
    """
    started = time.perf_counter()
    tracked, git_error = _git_tracked_paths()
    tracked_generated = [path for path in tracked if _is_generated_repository_path(path)]
    tracked_bytes = 0
    tracked_generated_bytes = 0
    missing_tracked: list[str] = []
    large_files: list[dict[str, Any]] = []
    for relative in tracked:
        path = ROOT / relative
        if not path.is_file():
            missing_tracked.append(relative)
            continue
        size = _file_size(path)
        tracked_bytes += size
        if _is_generated_repository_path(relative):
            tracked_generated_bytes += size
        if size >= large_file_bytes:
            large_files.append({"path": relative.replace("\\", "/"), "bytes": size})
    large_files.sort(key=lambda row: (-row["bytes"], row["path"]))
    status = "unavailable" if git_error else ("warning" if tracked_generated or large_files else "passed")
    result = {
        "schema_version": "repository-guard-v1",
        "generated_at": _now(),
        "status": status,
        "root": str(ROOT),
        "git_error": git_error,
        "large_file_threshold_bytes": int(large_file_bytes),
        "generated_prefixes": list(GENERATED_REPOSITORY_PREFIXES),
        "tracked_file_count": len(tracked),
        "tracked_bytes": tracked_bytes,
        "tracked_generated_file_count": len(tracked_generated),
        "tracked_generated_bytes": tracked_generated_bytes,
        "missing_tracked_file_count": len(missing_tracked),
        "missing_tracked_files": missing_tracked[:1000],
        "large_tracked_file_count": len(large_files),
        "large_tracked_files": large_files[:1000],
        "recommendation": (
            "Review tracked generated artifacts before future pushes; this guard is read-only."
            if status == "warning" else
            "No tracked generated artifacts or oversized tracked files were found."
        ),
        "runtime_seconds": round(time.perf_counter() - started, 3),
    }
    if write_manifest:
        manifest = repository_manifest(hash_present=hash_manifest_files)
        result["migration_manifest"] = manifest
    return result


def _tree_size(path: Path) -> int:
    total = 0
    if not path.exists():
        return total
    for item in path.rglob("*"):
        if item.is_file():
            total += _file_size(item)
    return total


def _policy() -> dict[str, Any]:
    value = _read_json(POLICY_PATH, {}) or {}
    value.setdefault("snapshot_retention", {}).setdefault("rollback_snapshots", 1)
    value.setdefault("staging_retention", {}).setdefault("max_age_hours", 24)
    value.setdefault("source_cache", {}).setdefault("compression", "gzip")
    value.setdefault("source_cache", {}).setdefault("keep_metadata", True)
    return value


def _budget_for_bytes(project_bytes: int) -> dict[str, Any]:
    """Return a deterministic ingestion-budget decision for active storage."""
    thresholds = (_policy().get("storage_thresholds") or {})
    warning = int(float(thresholds.get("warning_gib", 8)) * 1024 ** 3)
    critical = int(float(thresholds.get("critical_gib", 12)) * 1024 ** 3)
    if project_bytes >= critical:
        status = "critical"
    elif project_bytes >= warning:
        status = "warning"
    else:
        status = "normal"
    prevent = bool(thresholds.get("prevent_new_ingestion_at_critical", True))
    usage = shutil.disk_usage(ROOT)
    return {
        "project_bytes": project_bytes,
        "project_gib": round(project_bytes / 1024 ** 3, 3),
        "warning_threshold_bytes": warning,
        "critical_threshold_bytes": critical,
        "warning_threshold_gib": round(warning / 1024 ** 3, 3),
        "critical_threshold_gib": round(critical / 1024 ** 3, 3),
        "status": status,
        "prevent_new_ingestion_at_critical": prevent,
        "ingestion_allowed": not (status == "critical" and prevent),
        "disk_total_bytes": usage.total,
        "disk_free_bytes": usage.free,
        "disk_free_gib": round(usage.free / 1024 ** 3, 3),
    }


def budget_status() -> dict[str, Any]:
    """Measure active non-Git storage and return the current ingestion gate."""
    started = time.perf_counter()
    files = list(_iter_files(ROOT, include_git=False))
    total = sum(_file_size(path) for path in files)
    result = {
        "schema_version": "storage-budget-v1",
        "generated_at": _now(),
        **_budget_for_bytes(total),
        "physical_bytes_estimate": _physical_bytes_estimate(files),
        "runtime_seconds": round(time.perf_counter() - started, 3),
    }
    return result


def assert_ingestion_allowed() -> dict[str, Any]:
    """Refuse new acquisition/import only when the configured critical gate trips."""
    result = budget_status()
    if not result["ingestion_allowed"]:
        raise RuntimeError(
            "storage critical budget reached; new ingestion is blocked until derived storage is reclaimed "
            f"(project={result['project_gib']} GiB, critical={result['critical_threshold_gib']} GiB)"
        )
    return result


def _iter_files(root: Path, include_git: bool = False) -> Iterable[Path]:
    if not root.exists():
        return
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        try:
            relative = path.relative_to(root)
        except ValueError:
            continue
        if not include_git and ".git" in relative.parts:
            continue
        yield path


def _classify(relative: Path) -> str:
    parts = relative.parts
    if parts and parts[0] in {"corpus", "registry"}:
        return "authoritative_extracted_knowledge"
    if len(parts) >= 2 and parts[:2] in {("data", "source_archive"), ("data", "source_store")}:
        return "authoritative_extracted_knowledge"
    if parts and parts[0] == "graph":
        if ".previous" in parts:
            return "historical_backup"
        if ".staging" in parts:
            return "temporary_working_data"
        if "review" in parts:
            return "review_or_provenance"
        if "candidates" in parts:
            return "review_or_provenance"
        return "authoritative_extracted_knowledge"
    if parts and parts[0] == "cache":
        return "cache"
    if len(parts) >= 2 and parts[:2] == ("data", "ChatGPT"):
        return "review_or_provenance"
    if parts and parts[0] == "reports":
        return "review_or_provenance"
    if parts and parts[0] in {".pytest_cache", "__pycache__"}:
        return "temporary_working_data"
    if parts and parts[0] == ".git":
        return "git_object_storage"
    return "software_or_documentation"


def _duplicate_report(files: list[Path], root: Path) -> dict[str, Any]:
    by_size: dict[int, list[Path]] = defaultdict(list)
    for path in files:
        by_size[_file_size(path)].append(path)
    groups: dict[tuple[str, int], list[str]] = defaultdict(list)
    hashed = 0
    for size, candidates in by_size.items():
        if len(candidates) < 2:
            continue
        for path in candidates:
            try:
                digest = _sha256_file(path)
            except OSError:
                continue
            hashed += 1
            groups[(digest, size)].append(str(path.relative_to(root)).replace("\\", "/"))
    duplicate_groups = [
        {
            "sha256": digest,
            "size": size,
            "count": len(paths),
            "paths": sorted(paths),
            "filesystem_identities": len({
                identity for identity in (_file_identity(root / path) for path in paths)
                if identity is not None
            }),
        }
        for (digest, size), paths in groups.items()
        if len(paths) > 1
    ]
    duplicate_groups.sort(key=lambda row: row["size"] * (row["count"] - 1), reverse=True)
    return {
        "candidate_size_groups": sum(1 for values in by_size.values() if len(values) > 1),
        "hashed_files": hashed,
        "duplicate_groups": len(duplicate_groups),
        "duplicate_files": sum(row["count"] for row in duplicate_groups),
        "hardlinked_groups": sum(row["filesystem_identities"] == 1 for row in duplicate_groups),
        "hardlinked_files": sum(row["count"] for row in duplicate_groups if row["filesystem_identities"] == 1),
        "reclaimable_bytes_if_one_copy_retained": sum(
            row["size"] * (row["count"] - 1) for row in duplicate_groups
        ),
        "physical_reclaimable_bytes_if_one_copy_retained": sum(
            row["size"] * max(0, row["filesystem_identities"] - 1) for row in duplicate_groups
        ),
        "groups": duplicate_groups,
    }


def _dedup_scope(relative: str) -> bool:
    normalized = str(relative).replace("\\", "/").lstrip("./")
    return normalized in HARDLINK_DEDUP_EXACT_PATHS or any(
        normalized.startswith(prefix) for prefix in HARDLINK_DEDUP_PREFIXES
    )


def deduplicate_exact_files(*, execute: bool = False) -> dict[str, Any]:
    """Hard-link safe exact duplicates while preserving every logical path.

    Generated graph/report paths and explicitly allowlisted compatibility or
    derived-cache paths are eligible. No file is deleted and no authoritative
    source or corpus path is touched. Writers in the eligible layers publish
    through replacement semantics; a later write therefore detaches the hard
    link instead of mutating the retained copy. The operation is still
    guarded by the published graph integrity gate and the active-process lock.
    """
    started = time.perf_counter()
    files = list(_iter_files(ROOT, include_git=False))
    duplicate_report = _duplicate_report(files, ROOT)
    plan: list[dict[str, Any]] = []
    for group in duplicate_report.get("groups", []):
        paths = [ROOT / path for path in group.get("paths", [])]
        eligible_paths = [path for path in paths if _dedup_scope(str(path.relative_to(ROOT)))]
        excluded_paths = [str(path.relative_to(ROOT)).replace("\\", "/") for path in paths if path not in eligible_paths]
        if len(eligible_paths) < 2:
            continue
        # Prefer a current graph/report path as the canonical inode, keeping a
        # rollback path as a link target rather than the source of truth.
        eligible_paths.sort(key=lambda path: ("/.previous/" in str(path).replace("\\", "/"), str(path)))
        canonical = eligible_paths[0]
        canonical_identity = _file_identity(canonical)
        duplicates = [path for path in eligible_paths[1:] if _file_identity(path) != canonical_identity]
        if not duplicates:
            continue
        plan.append({
            "sha256": group["sha256"],
            "size": group["size"],
            "canonical": str(canonical.relative_to(ROOT)).replace("\\", "/"),
            "duplicates": [str(path.relative_to(ROOT)).replace("\\", "/") for path in duplicates],
            "excluded_paths": excluded_paths,
            "status": "planned",
        })
    integrity_before = _integrity_report()
    active, lock_data = _active_lock()
    historical_physical_reclaimed = 0
    if DEFAULT_CLEANUP_HISTORY_PATH.exists():
        for history_row in _read_jsonl(DEFAULT_CLEANUP_HISTORY_PATH):
            if history_row.get("schema_version") == "storage-deduplication-receipt-v1":
                historical_physical_reclaimed += int(history_row.get("physical_reclaimed_bytes", 0) or 0)
    report: dict[str, Any] = {
        "schema_version": "storage-deduplication-v1",
        "generated_at": _now(),
        "execute_requested": execute,
        "scope_prefixes": list(HARDLINK_DEDUP_PREFIXES),
        "scope_exact_paths": sorted(HARDLINK_DEDUP_EXACT_PATHS),
        "integrity_before": integrity_before,
        "active_lock_before": {"active": active, "data": lock_data},
        "groups_planned": len(plan),
        "paths_planned": sum(len(row["duplicates"]) for row in plan),
        "logical_reclaimable_bytes": sum(row["size"] * len(row["duplicates"]) for row in plan),
        "physical_bytes_before": _physical_bytes_estimate(files),
        "historical_physical_reclaimed_bytes": historical_physical_reclaimed,
        "actions": plan,
        "status": "preview",
    }
    if not execute:
        report["physical_bytes_after"] = report["physical_bytes_before"]
        report["physical_reclaimed_bytes"] = 0
        report["runtime_seconds"] = round(time.perf_counter() - started, 3)
        return report
    if active:
        raise RuntimeError("an active storage/ingestion lock is present; deduplication is refused")
    if not integrity_before.get("safe_for_derived_cleanup"):
        raise RuntimeError("graph integrity gate is not passed; deduplication is refused")
    lock = _write_active_lock()
    try:
        for action in plan:
            canonical = ROOT / action["canonical"]
            expected = action["sha256"]
            if not canonical.exists() or _sha256_file(canonical) != expected:
                raise RuntimeError(f"deduplication canonical changed before linking: {action['canonical']}")
            linked = []
            for relative in action["duplicates"]:
                duplicate = ROOT / relative
                if not duplicate.exists() or _sha256_file(duplicate) != expected:
                    raise RuntimeError(f"deduplication duplicate changed before linking: {relative}")
                if _file_identity(canonical) == _file_identity(duplicate):
                    linked.append(relative)
                    continue
                temporary = duplicate.with_name(duplicate.name + ".hardlink.tmp")
                temporary.unlink(missing_ok=True)
                try:
                    os.link(canonical, temporary)
                    if _sha256_file(temporary) != expected:
                        raise RuntimeError(f"hard-link verification failed: {relative}")
                    os.replace(temporary, duplicate)
                    linked.append(relative)
                finally:
                    temporary.unlink(missing_ok=True)
            action["linked"] = linked
            action["status"] = "hardlinked"
        after_files = list(_iter_files(ROOT, include_git=False))
        report["physical_bytes_after"] = _physical_bytes_estimate(after_files)
        report["physical_reclaimed_bytes"] = max(0, report["physical_bytes_before"] - report["physical_bytes_after"])
        report["integrity_after"] = _integrity_report()
        report["status"] = "deduplication_complete"
        report["runtime_seconds"] = round(time.perf_counter() - started, 3)
        _append_jsonl(DEFAULT_CLEANUP_HISTORY_PATH, {
            "schema_version": "storage-deduplication-receipt-v1",
            "generated_at": report["generated_at"],
            "status": report["status"],
            "groups": report["groups_planned"],
            "paths": report["paths_planned"],
            "logical_reclaimable_bytes": report["logical_reclaimable_bytes"],
            "physical_bytes_before": report["physical_bytes_before"],
            "physical_bytes_after": report["physical_bytes_after"],
            "physical_reclaimed_bytes": report["physical_reclaimed_bytes"],
            "integrity_before": integrity_before,
            "integrity_after": report["integrity_after"],
        })
        return report
    finally:
        _remove_active_lock(lock)


def _load_direct_source_index() -> dict[str, set[str]]:
    """Return URL -> raw page hashes represented by direct source passages."""
    index: dict[str, set[str]] = defaultdict(set)
    path = ROOT / "corpus" / "passages.jsonl"
    if not path.exists():
        return index
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if row.get("source_kind") != "direct_vedabase":
                continue
            url = row.get("url")
            raw_hash = row.get("raw_sha256")
            if url and raw_hash:
                index[str(url)].add(str(raw_hash))
    return index


def _source_cache_entries() -> list[dict[str, Any]]:
    cache = ROOT / "cache"
    direct_index = _load_direct_source_index()
    archive_index: dict[str, dict[str, Any]] = {}
    try:
        from source_archive import _index_rows as _source_archive_index_rows
        archive_index = {row["url"]: row for row in _source_archive_index_rows() if row.get("url")}
    except (ImportError, OSError, ValueError, KeyError):
        archive_index = {}
    entries: list[dict[str, Any]] = []
    for metadata_path in sorted(cache.glob("*.json")):
        metadata = _read_json(metadata_path)
        if not isinstance(metadata, dict) or not metadata.get("url") or not metadata.get("sha256"):
            continue
        stem = metadata_path.stem
        html_path = cache / f"{stem}.html"
        gzip_path = cache / f"{stem}.html.gz"
        raw_hash = str(metadata["sha256"])
        url = str(metadata["url"])
        direct_match = raw_hash in direct_index.get(url, set())
        archive = archive_index.get(url)
        archive_match = bool(archive and archive.get("raw_sha256") == raw_hash)
        payload = gzip_path if gzip_path.exists() else html_path if html_path.exists() else None
        storage_format = (
            "gzip" if gzip_path.exists() else
            "html" if html_path.exists() else
            "extracted_archive" if archive_match and metadata.get("storage_format") == "extracted_archive" else
            "missing"
        )
        entries.append(
            {
                "key": stem,
                "url": url,
                "metadata_path": str(metadata_path.relative_to(ROOT)).replace("\\", "/"),
                "html_path": str(html_path.relative_to(ROOT)).replace("\\", "/"),
                "gzip_path": str(gzip_path.relative_to(ROOT)).replace("\\", "/"),
                "payload_path": str(payload.relative_to(ROOT)).replace("\\", "/") if payload else None,
                "metadata_sha256": raw_hash,
                "storage_format": storage_format,
                "payload_bytes": _file_size(payload) if payload else 0,
                "direct_passage_hash_match": direct_match,
                "archive_path": archive.get("archive_path") if archive else None,
                "archive_raw_hash_match": archive_match,
                "archive_section_count": archive.get("section_count", 0) if archive else 0,
                "eligible_for_lossless_compression": bool(payload and html_path.exists()),
                "eligible_for_raw_purge": bool(payload and archive_match),
            }
        )
    return entries


def _rebuildable_index_entries() -> list[dict[str, Any]]:
    """Return derived indexes that have a retained, reproducible report."""
    entries: list[dict[str, Any]] = []
    for relative, report_relative, kind, verification_relative in REBUILDABLE_INDEX_RULES:
        path = ROOT / relative
        report_path = ROOT / report_relative
        report = _read_json(report_path, {}) or {}
        verification_path = ROOT / verification_relative if verification_relative else None
        verification = _read_json(verification_path, {}) if verification_path else {}
        report_ready = (
            report.get("status") == "complete"
            and report.get("passages_path") == "corpus/passages.jsonl"
            and int(report.get("passage_count", 0) or 0) > 0
        )
        if kind == "normalized_graph":
            report_ready = (
                report.get("schema_version") == "normalized-graph-v1"
                and int((report.get("stats") or {}).get("passages", {}).get("count", 0) or 0) > 0
                and verification.get("status") == "passed"
            )
            source_hashes = report.get("source_hashes") or {}
            if report_ready and source_hashes:
                for source_name, expected_hash in source_hashes.items():
                    source_paths = {
                        "passages": ROOT / "corpus" / "passages.jsonl",
                        "entities": ROOT / "graph" / "entities.jsonl",
                        "assertions": ROOT / "graph" / "assertions.jsonl",
                        "provenance": ROOT / "graph" / "provenance.jsonl",
                        "mentions": ROOT / "graph" / "mentions.jsonl",
                    }
                    source_path = source_paths.get(source_name)
                    if not source_path or not source_path.exists() or _sha256_file(source_path) != expected_hash:
                        report_ready = False
                        break
        eligible = bool(
            path.exists()
            and report_path.exists()
            and report_ready
        )
        entries.append({
            "path": relative,
            "report_path": report_relative,
            "kind": kind,
            "bytes": _file_size(path),
            "report_sha256": _sha256_file(report_path) if report_path.exists() else None,
            "verification_path": verification_relative,
            "verification_status": verification.get("status") if isinstance(verification, dict) else None,
            "report_passage_count": report.get("passage_count"),
            "eligible": eligible,
        })
    return entries


def _graph_snapshot_report() -> dict[str, Any]:
    graph = ROOT / "graph"
    previous = graph / ".previous"
    staging = graph / ".staging"
    snapshots = []
    for directory in sorted(previous.glob("*")) if previous.exists() else []:
        if not directory.is_dir():
            continue
        stat = directory.stat()
        snapshots.append(
            {
                "id": directory.name,
                "path": str(directory.relative_to(ROOT)).replace("\\", "/"),
                "bytes": _tree_size(directory),
                "last_write_time": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
            }
        )
    staging_rows = []
    for directory in sorted(staging.glob("*")) if staging.exists() else []:
        if not directory.is_dir():
            continue
        stat = directory.stat()
        staging_rows.append(
            {
                "id": directory.name,
                "path": str(directory.relative_to(ROOT)).replace("\\", "/"),
                "bytes": _tree_size(directory),
                "last_write_time": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
                "age_hours": max(0.0, (time.time() - stat.st_mtime) / 3600),
            }
        )
    publication = _read_json(graph / "publication.json", {}) or {}
    validation = _read_json(ROOT / "reports" / "graph_validation.json", {}) or {}
    return {
        "publication": publication,
        "validation": {
            "status": validation.get("status"),
            "failure_count": validation.get("failure_count"),
            "passages_checked": validation.get("passages_checked"),
            "entities_checked": validation.get("entities_checked"),
            "assertions_checked": validation.get("assertions_checked"),
            "corpus_sha256": validation.get("corpus_sha256"),
        },
        "previous_snapshots": snapshots,
        "staging_directories": staging_rows,
    }


def _integrity_report() -> dict[str, Any]:
    graph = _graph_snapshot_report()
    validation = graph["validation"]
    checks = {
        "published_snapshot_declared": graph["publication"].get("status") == "published_validated_snapshot",
        "graph_validation_passed": validation.get("status") == "passed_published_snapshot" and validation.get("failure_count") == 0,
        "corpus_exists": (ROOT / "corpus" / "passages.jsonl").exists(),
        "graph_manifest_exists": (ROOT / "graph" / "manifest.json").exists(),
    }
    return {"checks": checks, "safe_for_derived_cleanup": all(checks.values())}


def audit(*, include_git: bool = False, hash_duplicates: bool = True) -> dict[str, Any]:
    started = time.time()
    files = list(_iter_files(ROOT, include_git=include_git))
    by_top: dict[str, dict[str, int]] = defaultdict(lambda: {"files": 0, "bytes": 0})
    largest: list[tuple[int, str]] = []
    for path in files:
        relative = path.relative_to(ROOT)
        top = relative.parts[0] if relative.parts else "(root)"
        size = _file_size(path)
        by_top[top]["files"] += 1
        by_top[top]["bytes"] += size
        largest.append((size, str(relative).replace("\\", "/")))
    largest = sorted(largest, reverse=True)[:50]
    source_entries = _source_cache_entries()
    source_summary = {
        "metadata_files": len(source_entries),
        "html_payloads": sum(row["storage_format"] == "html" for row in source_entries),
        "gzip_payloads": sum(row["storage_format"] == "gzip" for row in source_entries),
        "extracted_archive_payloads": sum(row["storage_format"] == "extracted_archive" for row in source_entries),
        "missing_payloads": sum(row["storage_format"] == "missing" for row in source_entries),
        "direct_passage_hash_matches": sum(row["direct_passage_hash_match"] for row in source_entries),
        "unmatched_metadata_pages": sum(not row["direct_passage_hash_match"] for row in source_entries),
        "raw_html_bytes": sum(row["payload_bytes"] for row in source_entries if row["storage_format"] == "html"),
        "compressed_bytes": sum(row["payload_bytes"] for row in source_entries if row["storage_format"] == "gzip"),
        "lossless_compression_candidates": sum(row["eligible_for_lossless_compression"] for row in source_entries),
        "raw_purge_candidates": sum(row["eligible_for_raw_purge"] for row in source_entries),
        "archive_pages": sum(bool(row.get("archive_path")) for row in source_entries),
        "archive_hash_matches": sum(bool(row.get("archive_raw_hash_match")) for row in source_entries),
        "archive_sections": sum(int(row.get("archive_section_count", 0)) for row in source_entries),
    }
    logical_bytes = sum(row["bytes"] for row in by_top.values())
    report: dict[str, Any] = {
        "version": "storage-audit-v1",
        "generated_at": _now(),
        "root": str(ROOT),
        "policy_path": str(POLICY_PATH.relative_to(ROOT)).replace("\\", "/"),
        "policy": _policy(),
        "totals": {
            "files": len(files),
            "bytes": logical_bytes,
            "physical_bytes_estimate": _physical_bytes_estimate(files),
        },
        "by_top_level": dict(sorted(by_top.items())),
        "largest_files": [{"path": path, "bytes": size} for size, path in largest],
        "duplicates": _duplicate_report(files, ROOT) if hash_duplicates else {"status": "not_requested"},
        "source_cache": source_summary,
        "source_cache_entries": source_entries,
        "budget": _budget_for_bytes(sum(row["bytes"] for row in by_top.values())),
        "graph": _graph_snapshot_report(),
        "integrity": _integrity_report(),
        "elapsed_seconds": round(time.time() - started, 3),
    }
    return report


def _active_lock() -> tuple[bool, dict[str, Any] | None]:
    lock = ROOT / "cache" / "storage_manager" / "active.lock"
    data = _read_json(lock)
    if not data:
        return False, None
    pid = data.get("pid")
    if pid and int(pid) == os.getpid():
        return True, data
    if pid:
        try:
            os.kill(int(pid), 0)
            return True, data
        except (OSError, ValueError):
            return False, data
    return True, data


def _write_active_lock() -> Path:
    path = ROOT / "cache" / "storage_manager" / "active.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_json(path, {"pid": os.getpid(), "started_at": _now(), "purpose": "storage_cleanup"})
    return path


def _remove_active_lock(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def prune_graph_snapshots(*, keep: int = 1, dry_run: bool = True, protected: Iterable[str] = ()) -> dict[str, Any]:
    """Retain the newest rollback snapshots, always preserving ``protected``."""
    previous = ROOT / "graph" / ".previous"
    directories = [path for path in previous.glob("*") if path.is_dir()] if previous.exists() else []
    directories.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    keep_ids = set(protected)
    for path in directories:
        if len(keep_ids) >= max(0, keep):
            break
        keep_ids.add(path.name)
    candidates = [path for path in directories if path.name not in keep_ids]
    rows = [{"path": str(path.relative_to(ROOT)).replace("\\", "/"), "bytes": _tree_size(path)} for path in candidates]
    removed = []
    if not dry_run:
        for path in candidates:
            shutil.rmtree(path)
            removed.append(str(path.relative_to(ROOT)).replace("\\", "/"))
    return {
        "keep": keep,
        "kept_ids": sorted(keep_ids),
        "candidates": rows,
        "candidate_bytes": sum(row["bytes"] for row in rows),
        "removed": removed,
        "dry_run": dry_run,
    }


def _compress_entry(entry: dict[str, Any]) -> dict[str, Any]:
    html_path = ROOT / entry["html_path"]
    gzip_path = ROOT / entry["gzip_path"]
    metadata_path = ROOT / entry["metadata_path"]
    if not html_path.exists():
        return {"status": "skipped_missing_html", "path": entry["html_path"]}
    raw = html_path.read_bytes()
    actual = _sha256_bytes(raw)
    if actual != entry["metadata_sha256"]:
        raise ValueError(f"source hash mismatch before compression: {html_path}")
    compressed = gzip.compress(raw, compresslevel=9, mtime=0)
    if _sha256_bytes(gzip.decompress(compressed)) != actual:
        raise ValueError(f"lossless compression verification failed: {html_path}")
    temporary = gzip_path.with_name(gzip_path.name + ".tmp")
    temporary.write_bytes(compressed)
    os.replace(temporary, gzip_path)
    html_path.unlink()
    metadata = _read_json(metadata_path, {}) or {}
    metadata["storage_format"] = "gzip"
    metadata["storage_path"] = str(gzip_path.relative_to(ROOT)).replace("\\", "/")
    metadata["compressed_bytes"] = len(compressed)
    metadata["compressed_sha256"] = _sha256_bytes(compressed)
    _write_json(metadata_path, metadata)
    return {
        "status": "compressed",
        "path": entry["html_path"],
        "compressed_path": entry["gzip_path"],
        "raw_bytes": len(raw),
        "compressed_bytes": len(compressed),
        "reclaimed_bytes": len(raw) - len(compressed),
        "raw_sha256": actual,
    }


def verify_source_cache() -> dict[str, Any]:
    entries = _source_cache_entries()
    checked = 0
    failures: list[dict[str, Any]] = []
    for entry in entries:
        payload = ROOT / entry["payload_path"] if entry["payload_path"] else None
        if payload is None or not payload.exists():
            continue
        checked += 1
        try:
            raw = gzip.decompress(payload.read_bytes()) if payload.suffix == ".gz" else payload.read_bytes()
            actual = _sha256_bytes(raw)
            if actual != entry["metadata_sha256"]:
                failures.append({"path": entry["payload_path"], "expected": entry["metadata_sha256"], "actual": actual})
        except (OSError, gzip.BadGzipFile) as exc:
            failures.append({"path": entry["payload_path"], "error": str(exc)})
    archive_verification = None
    try:
        from source_archive import verify_archive
        archive_verification = verify_archive()
    except (ImportError, OSError, ValueError) as exc:
        archive_verification = {"status": "unavailable", "failure_count": 1, "failures": [{"error": str(exc)}]}
    failures.extend(archive_verification.get("failures", []) if archive_verification else [])
    return {
        "checked": checked,
        "failures": failures,
        "status": "passed" if not failures and (not archive_verification or archive_verification.get("status") == "passed") else "failed",
        "source_archive": archive_verification,
    }


def _rollback_snapshot_verification() -> dict[str, Any]:
    """Verify that the retained graph rollback can be read without mutation."""
    publication = _read_json(ROOT / "graph" / "publication.json", {}) or {}
    relative = publication.get("rollback_path")
    result: dict[str, Any] = {
        "status": "failed",
        "publication_status": publication.get("status"),
        "rollback_path": relative,
        "required_files": ["manifest.json", "build_checkpoint.json", "entities.jsonl", "assertions.jsonl"],
        "missing_files": [],
        "file_count": 0,
        "bytes": 0,
    }
    if not relative:
        result["error"] = "publication_has_no_rollback_path"
        return result
    snapshot = ROOT / str(relative)
    if not snapshot.is_dir():
        result["error"] = "rollback_snapshot_missing"
        return result
    files = list(_iter_files(snapshot, include_git=False))
    result["file_count"] = len(files)
    result["bytes"] = sum(_file_size(path) for path in files)
    missing = [name for name in result["required_files"] if not (snapshot / name).is_file()]
    result["missing_files"] = missing
    if missing:
        result["error"] = "rollback_snapshot_incomplete"
        return result
    try:
        manifest = _read_json(snapshot / "manifest.json", {}) or {}
        result["snapshot_id"] = publication.get("snapshot_id")
        result["manifest_version"] = manifest.get("version")
        result["manifest_assertion_count"] = manifest.get("assertion_count")
        result["manifest_entity_count"] = manifest.get("entity_count")
    except (OSError, ValueError, TypeError) as exc:
        result["error"] = f"rollback_manifest_invalid:{exc}"
        return result
    result["status"] = "passed"
    return result


def restoration_verification() -> dict[str, Any]:
    """Verify local restoration paths without downloading or mutating data.

    This checks the durable source archive, retained graph rollback, ChatGPT
    archive receipts, current integrity gate and disposable artifact catalog.
    It is intentionally read-only apart from its own report file.
    """
    started = time.perf_counter()
    integrity = _integrity_report()
    source_archive_report: dict[str, Any]
    source_replay: dict[str, Any] = {"status": "failed"}
    try:
        from source_archive import load_archived_page, render_archived_html, _index_rows
        rows = _index_rows()
        if rows:
            sample = rows[0]
            payload = load_archived_page(sample.get("url", ""))
            replay = render_archived_html(payload) if payload else b""
            source_replay = {
                "status": "passed" if payload and replay else "failed",
                "sample_url": sample.get("url"),
                "sample_archive_path": sample.get("archive_path"),
                "rendered_bytes": len(replay),
                "network_required": False,
            }
        else:
            source_replay = {"status": "failed", "error": "source_archive_index_empty"}
        from source_archive import verify_archive
        source_archive_report = verify_archive()
    except Exception as exc:  # pragma: no cover - defensive report path
        source_archive_report = {"status": "failed", "error": str(exc)}
        source_replay = {"status": "failed", "error": str(exc)}

    chatgpt_report: dict[str, Any]
    try:
        from chatgpt_lifecycle import verify_archive
        chatgpt_report = verify_archive(write_report=False)
    except Exception as exc:  # pragma: no cover - optional archive report
        chatgpt_report = {"status": "unavailable", "error": str(exc)}

    catalog_report: dict[str, Any]
    try:
        from storage_catalog import verify as verify_catalog
        catalog_report = verify_catalog()
    except Exception as exc:  # pragma: no cover - derived catalog is optional
        catalog_report = {"status": "unavailable", "error": str(exc)}

    rollback = _rollback_snapshot_verification()
    checks = {
        "current_integrity": bool(integrity.get("safe_for_derived_cleanup")),
        "source_archive": source_archive_report.get("status") == "passed",
        "source_replay": source_replay.get("status") == "passed" and source_replay.get("network_required") is False,
        "rollback_snapshot": rollback.get("status") == "passed",
        "chatgpt_archive": chatgpt_report.get("status") == "passed",
        "artifact_catalog": catalog_report.get("status") == "passed",
    }
    result = {
        "schema_version": "storage-restoration-verification-v1",
        "generated_at": _now(),
        "status": "passed" if all(checks.values()) else "failed",
        "checks": checks,
        "integrity": integrity,
        "source_archive": source_archive_report,
        "source_replay": source_replay,
        "rollback_snapshot": rollback,
        "chatgpt_archive": chatgpt_report,
        "artifact_catalog": catalog_report,
        "runtime_seconds": round(time.perf_counter() - started, 3),
    }
    return result


def cleanup(
    *,
    execute: bool = False,
    compress_source_cache: bool = True,
    prune_snapshots: bool = True,
    remove_staging: bool = False,
    include_unmatched_source_pages: bool = False,
    purge_source_cache: bool = False,
    remove_rebuildable_indexes: bool = False,
    retain_snapshots: int | None = None,
    staging_max_age_hours: float | None = None,
) -> dict[str, Any]:
    policy = _policy()
    keep = int(retain_snapshots if retain_snapshots is not None else policy["snapshot_retention"]["rollback_snapshots"])
    max_age = float(staging_max_age_hours if staging_max_age_hours is not None else policy["staging_retention"]["max_age_hours"])
    before = audit(include_git=False, hash_duplicates=False)
    integrity = _integrity_report()
    active, lock_data = _active_lock()
    actions: dict[str, Any] = {
        "source_compression": [],
        "source_purge": [],
        "rebuildable_indexes": [],
        "snapshot_retention": None,
        "staging": [],
    }
    entries = _source_cache_entries()
    archive_verification = None
    if purge_source_cache:
        try:
            from source_archive import verify_archive
            archive_verification = verify_archive()
        except (ImportError, OSError, ValueError) as exc:
            archive_verification = {"status": "unavailable", "failure_count": 1, "failures": [{"error": str(exc)}]}
        if archive_verification.get("status") != "passed":
            raise RuntimeError("source archive verification is required before raw HTML removal")
    # A purge request is terminal for the raw payload in this transaction;
    # compressing it first would make the planned path stale.  The archive
    # verification gate is the stronger operation in that mode.
    if compress_source_cache and not purge_source_cache:
        for entry in entries:
            if not entry["eligible_for_lossless_compression"]:
                continue
            if not include_unmatched_source_pages and not entry["direct_passage_hash_match"]:
                continue
            actions["source_compression"].append(
                {
                    "path": entry["html_path"],
                    "compressed_path": entry["gzip_path"],
                    "bytes": entry["payload_bytes"],
                    "direct_passage_hash_match": entry["direct_passage_hash_match"],
                }
            )
    if purge_source_cache:
        for entry in entries:
            if not entry["eligible_for_raw_purge"]:
                continue
            actions["source_purge"].append({
                "path": entry["payload_path"],
                "metadata_path": entry["metadata_path"],
                "archive_path": entry["archive_path"],
                "bytes": entry["payload_bytes"],
                "url": entry["url"],
            })
    if remove_rebuildable_indexes:
        actions["rebuildable_indexes"] = [
            row.copy() for row in _rebuildable_index_entries() if row.get("eligible")
        ]
    publication_id = (_read_json(ROOT / "graph" / "publication.json", {}) or {}).get("snapshot_id")
    if prune_snapshots:
        actions["snapshot_retention"] = prune_graph_snapshots(
            keep=keep, dry_run=True, protected=[publication_id] if publication_id else []
        )
    staging_root = ROOT / "graph" / ".staging"
    if remove_staging and staging_root.exists():
        for path in staging_root.glob("*"):
            if not path.is_dir():
                continue
            age = (time.time() - path.stat().st_mtime) / 3600
            if age >= max_age:
                actions["staging"].append({"path": str(path.relative_to(ROOT)).replace("\\", "/"), "bytes": _tree_size(path), "age_hours": round(age, 3)})
    planned_bytes = sum(row["bytes"] - _file_size(ROOT / row["compressed_path"]) for row in actions["source_compression"])
    planned_bytes += sum(row["bytes"] for row in actions["source_purge"])
    planned_bytes += sum(row["bytes"] for row in actions["rebuildable_indexes"])
    planned_bytes += (actions["snapshot_retention"] or {}).get("candidate_bytes", 0)
    planned_bytes += sum(row["bytes"] for row in actions["staging"])
    report: dict[str, Any] = {
        "version": "storage-cleanup-v1",
        "generated_at": _now(),
        "execute_requested": execute,
        "policy": policy,
        "integrity_before": integrity,
        "active_lock_before": {"active": active, "data": lock_data},
        "source_archive_verification": archive_verification,
        "actions_planned": actions,
        "estimated_reclaimable_bytes": max(0, planned_bytes),
        "status": "preview",
    }
    if not execute:
        return report
    if active:
        raise RuntimeError("an active storage/ingestion lock is present; cleanup is refused")
    if not integrity["safe_for_derived_cleanup"]:
        raise RuntimeError("graph integrity gate is not passed; derived cleanup is refused")
    lock = _write_active_lock()
    try:
        if compress_source_cache and not purge_source_cache:
            for row in actions["source_compression"]:
                entry = next(item for item in entries if item["html_path"] == row["path"])
                row.update(_compress_entry(entry))
        if purge_source_cache:
            for row in actions["source_purge"]:
                payload_path = ROOT / row["path"]
                if payload_path.exists():
                    actual = _sha256_file(payload_path)
                    # Gzip payloads are checked against the raw hash before
                    # removal; raw HTML is checked directly.
                    if payload_path.suffix == ".gz":
                        actual = _sha256_bytes(gzip.decompress(payload_path.read_bytes()))
                    metadata = _read_json(ROOT / row["metadata_path"], {}) or {}
                    if actual != metadata.get("sha256"):
                        raise RuntimeError(f"source hash mismatch before raw purge: {row['path']}")
                    payload_path.unlink()
                    metadata.update({
                        "storage_format": "extracted_archive",
                        "storage_path": row["archive_path"],
                        "raw_payload_removed_at": _now(),
                        "raw_payload_sha256": actual,
                    })
                    _write_json(ROOT / row["metadata_path"], metadata)
                    row["status"] = "removed_after_archive_verification"
        if remove_rebuildable_indexes:
            for row in actions["rebuildable_indexes"]:
                index_path = ROOT / row["path"]
                report_path = ROOT / row["report_path"]
                if not index_path.exists():
                    row["status"] = "already_missing"
                    continue
                if not report_path.exists() or _sha256_file(report_path) != row.get("report_sha256"):
                    raise RuntimeError(f"rebuildable-index report changed before removal: {row['report_path']}")
                index_path.unlink()
                row["status"] = "removed_with_retained_report"
        if prune_snapshots and actions["snapshot_retention"] is not None:
            actions["snapshot_retention"] = prune_graph_snapshots(
                keep=keep, dry_run=False, protected=[publication_id] if publication_id else []
            )
        if remove_staging:
            for row in actions["staging"]:
                path = ROOT / row["path"]
                if path.exists():
                    shutil.rmtree(path)
                    row["status"] = "removed"
        after = audit(include_git=False, hash_duplicates=False)
        cache_verification = verify_source_cache()
        report["status"] = "cleanup_complete" if cache_verification["status"] == "passed" else "cleanup_completed_with_verification_failures"
        report["actions"] = actions
        report["integrity_after"] = _integrity_report()
        report["source_cache_verification"] = cache_verification
        report["source_archive_verification"] = archive_verification
        report["before_bytes"] = before["totals"]["bytes"]
        report["after_bytes"] = after["totals"]["bytes"]
        report["reclaimed_bytes"] = max(0, report["before_bytes"] - report["after_bytes"])
        report_bytes = json.dumps(report, ensure_ascii=False, sort_keys=True).encode("utf-8")
        _append_jsonl(DEFAULT_CLEANUP_HISTORY_PATH, {
            "schema_version": "storage-cleanup-receipt-v1",
            "generated_at": report["generated_at"],
            "status": report["status"],
            "before_bytes": report["before_bytes"],
            "after_bytes": report["after_bytes"],
            "reclaimed_bytes": report["reclaimed_bytes"],
            "source_purge_count": len(report.get("actions", {}).get("source_purge", [])),
            "rebuildable_index_count": len(report.get("actions", {}).get("rebuildable_indexes", [])),
            "source_archive_status": (report.get("source_archive_verification") or {}).get("status"),
            "source_cache_status": (report.get("source_cache_verification") or {}).get("status"),
            "integrity_before": report.get("integrity_before"),
            "integrity_after": report.get("integrity_after"),
            "report_sha256": _sha256_bytes(report_bytes),
        })
        return report
    finally:
        _remove_active_lock(lock)


def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("audit", "verify", "restore-verify", "cleanup", "budget", "repo-check", "deduplicate"))
    parser.add_argument("--output", default=None)
    parser.add_argument("--include-git", action="store_true")
    parser.add_argument("--no-duplicate-hash", action="store_true")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--no-source-compression", action="store_true")
    parser.add_argument("--no-snapshot-prune", action="store_true")
    parser.add_argument("--remove-staging", action="store_true")
    parser.add_argument("--include-unmatched-source-pages", action="store_true")
    parser.add_argument("--purge-source-html", action="store_true",
                        help="Remove raw HTML/gzip payloads only after a verified extracted-source archive")
    parser.add_argument("--remove-rebuildable-indexes", action="store_true",
                        help="Remove eligible derived indexes after retaining their verified reports")
    parser.add_argument("--retain-snapshots", type=int, default=None)
    parser.add_argument("--staging-max-age-hours", type=float, default=None)
    parser.add_argument("--large-file-mib", type=float, default=50.0,
                        help="Repository guard threshold for tracked files (MiB)")
    parser.add_argument("--write-manifest", action="store_true",
                        help="Write a complete tracked-path migration manifest (read-only)")
    parser.add_argument("--hash-manifest-files", action="store_true",
                        help="Include working-tree SHA-256 values in the migration manifest")
    args = parser.parse_args()
    if args.command == "audit":
        result = audit(include_git=args.include_git, hash_duplicates=not args.no_duplicate_hash)
        output = Path(args.output) if args.output else DEFAULT_AUDIT_PATH
    elif args.command == "deduplicate":
        result = deduplicate_exact_files(execute=args.execute)
        output = Path(args.output) if args.output else (
            DEFAULT_DEDUP_REPORT_PATH if args.execute else DEFAULT_DEDUP_PREVIEW_PATH
        )
    elif args.command == "budget":
        result = budget_status()
        output = Path(args.output) if args.output else DEFAULT_BUDGET_PATH
    elif args.command == "repo-check":
        result = repository_guard(
            large_file_bytes=max(0, int(args.large_file_mib * 1024 * 1024)),
            write_manifest=args.write_manifest,
            hash_manifest_files=args.hash_manifest_files,
        )
        output = Path(args.output) if args.output else DEFAULT_REPOSITORY_GUARD_PATH
    elif args.command == "verify":
        result = {"version": "storage-verification-v1", "generated_at": _now(), "integrity": _integrity_report(), "source_cache": verify_source_cache()}
        output = Path(args.output) if args.output else ROOT / "reports" / "storage_verification.json"
    elif args.command == "restore-verify":
        result = restoration_verification()
        output = Path(args.output) if args.output else DEFAULT_RESTORATION_PATH
    else:
        result = cleanup(
            execute=args.execute,
            compress_source_cache=not args.no_source_compression,
            prune_snapshots=not args.no_snapshot_prune,
            remove_staging=args.remove_staging,
            include_unmatched_source_pages=args.include_unmatched_source_pages,
            purge_source_cache=args.purge_source_html,
            remove_rebuildable_indexes=args.remove_rebuildable_indexes,
            retain_snapshots=args.retain_snapshots,
            staging_max_age_hours=args.staging_max_age_hours,
        )
        output = Path(args.output) if args.output else DEFAULT_CLEANUP_PATH
    _write_json(output, result)
    print(json.dumps({"status": result.get("status", "complete"), "output": str(output), "estimated_reclaimable_bytes": result.get("estimated_reclaimable_bytes"), "reclaimed_bytes": result.get("reclaimed_bytes")}, ensure_ascii=True))
    if args.command == "restore-verify" and result.get("status") != "passed":
        raise SystemExit(1)


if __name__ == "__main__":
    _main()
