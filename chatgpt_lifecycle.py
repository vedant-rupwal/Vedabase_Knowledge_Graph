"""Create immutable ChatGPT batch lifecycle receipts.

Receipts summarize existing manifests/readings and the authoritative local
result ledger.  They do not alter semantic candidates or promote model output.
The source bundles remain available for audit; a later archival job may
compress verified bundles without changing receipt identities.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent
CHATGPT_ROOT = ROOT / "data" / "ChatGPT"
RESULT_LEDGER = ROOT / "cache" / "task_exchange" / "results.jsonl"
TASK_LEDGER = ROOT / "cache" / "in_agent_semantic" / "task_ledger.jsonl"
RECEIPT_PATH = ROOT / "cache" / "task_exchange" / "chatgpt_lifecycle_receipts.jsonl"
REPORT_PATH = ROOT / "reports" / "chatgpt_lifecycle_receipts.json"
ARCHIVE_ROOT = CHATGPT_ROOT / "archive"
ARCHIVE_INDEX = ARCHIVE_ROOT / "index.jsonl"
MANIFEST_PATTERN = re.compile(r"^chatgpt_batch(?P<batch>\d+)_\d+_manifest(?:_reconstructed)?\.jsonl$")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _rows(path: Path):
    """Stream JSONL from a working file or a verified gzip archive bundle."""
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSON at {path}:{line_number}: {exc}") from exc


def _read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _gzip_copy(source: Path, target: Path) -> dict:
    """Create a deterministic gzip copy and verify its decompressed bytes."""
    raw_hash = _sha256(source)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    with source.open("rb") as source_handle, gzip.GzipFile(filename=str(temporary), mode="wb", compresslevel=9, mtime=0) as target_handle:
        for chunk in iter(lambda: source_handle.read(1024 * 1024), b""):
            target_handle.write(chunk)
    with gzip.open(temporary, "rb") as check:
        digest = hashlib.sha256()
        for chunk in iter(lambda: check.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != raw_hash:
        temporary.unlink(missing_ok=True)
        raise ValueError(f"archive hash mismatch for {source}")
    os.replace(temporary, target)
    return {"source_sha256": raw_hash, "archive_sha256": _sha256(target), "archive_bytes": target.stat().st_size}


def _ledger_index(path: Path, task_ids: set[str]) -> dict[str, dict]:
    index = {}
    if not path.exists():
        return index
    for row in _rows(path):
        task_id = row.get("task_id") or row.get("id")
        if task_id in task_ids:
            index[task_id] = row
    return index


def _batch_pairs(*, include_archived: bool = True) -> list[dict]:
    """Return working pairs, then archive-backed pairs for cleaned batches.

    The working files are preferred when present.  Once a reconciled pair has
    been archived and cleaned, its immutable archive index is the source of
    truth for receipt/report reconstruction; no deleted working directory is
    required.
    """
    pairs: list[dict] = []
    seen_batches: set[str] = set()
    for manifest in sorted(CHATGPT_ROOT.glob("chatgpt_batch*_manifest*.jsonl")):
        match = MANIFEST_PATTERN.match(manifest.name)
        if not match:
            continue
        batch = match.group("batch")
        readings = sorted(CHATGPT_ROOT.glob(f"chatgpt_batch{batch}_*_readings.jsonl"))
        if not readings:
            continue
        # Prefer the same size/name family; for reconstructed batch 6 the
        # family has one reading file and is unambiguous.
        readings_path = readings[0]
        pairs.append({
            "batch": batch,
            "manifest": manifest,
            "readings": readings_path,
            "manifest_source": str(manifest.relative_to(ROOT)).replace("\\", "/"),
            "readings_source": str(readings_path.relative_to(ROOT)).replace("\\", "/"),
            "manifest_sha256": _sha256(manifest),
            "readings_sha256": _sha256(readings_path),
            "archived": False,
        })
        seen_batches.add(batch)
    if include_archived and ARCHIVE_INDEX.exists():
        for archive_row in _rows(ARCHIVE_INDEX):
            batch = str(archive_row.get("batch", ""))
            if not batch or batch in seen_batches:
                continue
            manifest_archive = ROOT / str(archive_row.get("manifest_archive", ""))
            readings_archive = ROOT / str(archive_row.get("readings_archive", ""))
            if not manifest_archive.exists() or not readings_archive.exists():
                continue
            manifest_meta = archive_row.get("manifest") or {}
            readings_meta = archive_row.get("readings") or {}
            pairs.append({
                "batch": batch,
                "manifest": manifest_archive,
                "readings": readings_archive,
                "manifest_source": archive_row.get("manifest_source") or str(manifest_archive.relative_to(ROOT)).replace("\\", "/"),
                "readings_source": archive_row.get("readings_source") or str(readings_archive.relative_to(ROOT)).replace("\\", "/"),
                "manifest_sha256": manifest_meta.get("source_sha256") or _sha256_uncompressed(manifest_archive),
                "readings_sha256": readings_meta.get("source_sha256") or _sha256_uncompressed(readings_archive),
                "archived": True,
                "manifest_archive": str(manifest_archive.relative_to(ROOT)).replace("\\", "/"),
                "readings_archive": str(readings_archive.relative_to(ROOT)).replace("\\", "/"),
            })
            seen_batches.add(batch)
    pairs.sort(key=lambda row: int(row["batch"]))
    return pairs


def _sha256_uncompressed(path: Path) -> str:
    digest = hashlib.sha256()
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _receipt(pair: dict, result_index: dict[str, dict], task_index: dict[str, dict]) -> dict:
    batch = str(pair["batch"])
    manifest = Path(pair["manifest"])
    readings = Path(pair["readings"])
    manifest_rows = list(_rows(manifest))
    reading_rows = list(_rows(readings))
    manifest_ids = {row.get("task_id") or row.get("id") for row in manifest_rows if row.get("task_id") or row.get("id")}
    reading_ids = {row.get("task_id") or row.get("id") for row in reading_rows if row.get("task_id") or row.get("id")}
    manifest_hashes = {row.get("source_hash") for row in manifest_rows if row.get("source_hash")}
    reading_hashes = {row.get("source_hash") for row in reading_rows if row.get("source_hash")}
    manifest_hash_by_task = {
        row.get("task_id") or row.get("id"): row.get("source_hash")
        for row in manifest_rows if row.get("task_id") or row.get("id")
    }
    valid_source_hashes = all(
        row.get("source_hash") == manifest_hash_by_task.get(row.get("task_id") or row.get("id"))
        for row in reading_rows
    )
    identity_complete = manifest_ids == reading_ids
    ledger_rows = [result_index[task_id] for task_id in manifest_ids if task_id in result_index]
    valid_completed = sum(
        row.get("validation_status") == "valid" and row.get("execution_status") in {"completed", "imported", "validated"}
        for row in ledger_rows
    )
    task_rows = [task_index[task_id] for task_id in manifest_ids if task_id in task_index]
    task_completed = sum(row.get("status") == "completed" for row in task_rows)
    report_candidates = sorted(CHATGPT_ROOT.glob(f"chatgpt_batch{batch}_*_report.json"))
    source_report = _read_json(report_candidates[0]) if report_candidates else {}
    if not manifest_rows:
        state = "PREPARED"
    elif not reading_rows:
        state = "PREPARED"
    elif not identity_complete or not valid_source_hashes:
        state = "RECEIVED"
    elif valid_completed == len(manifest_ids) and manifest_ids:
        state = "RECONCILED" if task_completed == len(manifest_ids) else "IMPORTED"
    else:
        state = "VALIDATED"
    manifest_sha256 = str(pair.get("manifest_sha256") or _sha256_uncompressed(manifest))
    readings_sha256 = str(pair.get("readings_sha256") or _sha256_uncompressed(readings))
    identity = hashlib.sha256((f"{manifest_sha256}:{readings_sha256}").encode()).hexdigest()
    return {
        "schema_version": "chatgpt-lifecycle-receipt-v1",
        "receipt_id": f"receipt:chatgpt:{identity[:32]}",
        "batch": int(batch),
        "state": state,
        "manifest": pair.get("manifest_source") or str(manifest.relative_to(ROOT)).replace("\\", "/"),
        "readings": pair.get("readings_source") or str(readings.relative_to(ROOT)).replace("\\", "/"),
        "manifest_sha256": manifest_sha256,
        "readings_sha256": readings_sha256,
        "manifest_rows": len(manifest_rows),
        "reading_rows": len(reading_rows),
        "distinct_manifest_task_ids": len(manifest_ids),
        "distinct_reading_task_ids": len(reading_ids),
        "ledger_valid_completed_rows": valid_completed,
        "task_ledger_completed_rows": task_completed,
        "identity_complete": identity_complete,
        "source_hashes_present": bool(manifest_hashes and reading_hashes),
        "source_hashes_consistent": valid_source_hashes,
        "candidate_only": all(row.get("candidate_only", True) for row in reading_rows),
        "promotion_authorized": any(row.get("promotion_authorized") for row in reading_rows),
        "source_report": str(report_candidates[0].relative_to(ROOT)).replace("\\", "/") if report_candidates else None,
        "source_report_sha256": _sha256(report_candidates[0]) if report_candidates else None,
        "source_report_evidence_failures": source_report.get("evidence_failures"),
        "archived": bool(pair.get("archived")),
        "cleaned": bool(pair.get("archived")),
        "archive_backed": bool(pair.get("archived")),
        "manifest_archive": pair.get("manifest_archive"),
        "readings_archive": pair.get("readings_archive"),
        "generated_at": _now(),
    }


def build_receipts(*, append: bool = True) -> dict:
    started = time.perf_counter()
    pairs = _batch_pairs()
    task_ids = set()
    for pair in pairs:
        for row in _rows(Path(pair["manifest"])):
            if row.get("task_id") or row.get("id"):
                task_ids.add(row.get("task_id") or row.get("id"))
    result_index = _ledger_index(RESULT_LEDGER, task_ids)
    task_index = _ledger_index(TASK_LEDGER, task_ids)
    receipts = [_receipt(pair, result_index, task_index) for pair in pairs]
    existing_ids = set()
    if RECEIPT_PATH.exists():
        for row in _rows(RECEIPT_PATH):
            if row.get("receipt_id"):
                existing_ids.add(row["receipt_id"])
    new_receipts = [row for row in receipts if row["receipt_id"] not in existing_ids]
    if append and new_receipts:
        RECEIPT_PATH.parent.mkdir(parents=True, exist_ok=True)
        with RECEIPT_PATH.open("a", encoding="utf-8", newline="\n") as handle:
            for row in new_receipts:
                handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    counts = {}
    for row in receipts:
        counts[row["state"]] = counts.get(row["state"], 0) + 1
    report = {
        "schema_version": "chatgpt-lifecycle-report-v1",
        "generated_at": _now(),
        "receipt_path": str(RECEIPT_PATH.relative_to(ROOT)).replace("\\", "/"),
        "batch_pairs": len(pairs),
        "receipts_total": len(receipts),
        "receipts_appended": len(new_receipts),
        "state_counts": counts,
        "manifest_rows": sum(row["manifest_rows"] for row in receipts),
        "reading_rows": sum(row["reading_rows"] for row in receipts),
        "ledger_valid_completed_rows": sum(row["ledger_valid_completed_rows"] for row in receipts),
        "task_ledger_completed_rows": sum(row["task_ledger_completed_rows"] for row in receipts),
        "candidate_only_violations": sum(not row["candidate_only"] for row in receipts),
        "runtime_seconds": round(time.perf_counter() - started, 3),
    }
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


def archive_batches(*, execute: bool = False, clean_working: bool = False) -> dict:
    """Compress reconciled source bundles without changing their receipt IDs."""
    started = time.perf_counter()
    pairs = _batch_pairs(include_archived=False)
    ARCHIVE_ROOT.mkdir(parents=True, exist_ok=True)
    # Retain existing verified archive rows when their working sources have
    # already been cleaned.  Re-running this command must be idempotent rather
    # than replacing the archive index with an empty list.
    existing_rows = {}
    if ARCHIVE_INDEX.exists():
        for existing in _rows(ARCHIVE_INDEX):
            batch_key = str(existing.get("batch", ""))
            if batch_key:
                existing_rows[batch_key] = existing
    rows_by_batch = dict(existing_rows)
    failures = []
    removed = []
    retained_existing = 0
    for pair in pairs:
        batch = str(pair["batch"])
        manifest = Path(pair["manifest"])
        readings = Path(pair["readings"])
        receipt_seed = f"{_sha256(manifest)}:{_sha256(readings)}"
        receipt_id = f"receipt:chatgpt:{hashlib.sha256(receipt_seed.encode()).hexdigest()[:32]}"
        manifest_target = ARCHIVE_ROOT / (manifest.name + ".gz")
        readings_target = ARCHIVE_ROOT / (readings.name + ".gz")
        try:
            manifest_info = _gzip_copy(manifest, manifest_target)
            readings_info = _gzip_copy(readings, readings_target)
            manifest_count = sum(1 for _ in _rows(manifest))
            reading_count = sum(1 for _ in _rows(readings))
            row = {
                "schema_version": "chatgpt-archive-index-v1",
                "receipt_id": receipt_id,
                "batch": int(batch),
                "manifest_source": str(manifest.relative_to(ROOT)).replace("\\", "/"),
                "readings_source": str(readings.relative_to(ROOT)).replace("\\", "/"),
                "manifest_archive": str(manifest_target.relative_to(ROOT)).replace("\\", "/"),
                "readings_archive": str(readings_target.relative_to(ROOT)).replace("\\", "/"),
                "manifest_rows": manifest_count,
                "reading_rows": reading_count,
                "manifest": manifest_info,
                "readings": readings_info,
                "verified": True,
                "cleaned": False,
                "generated_at": _now(),
            }
            if execute and clean_working:
                manifest.unlink()
                readings.unlink()
                row["cleaned"] = True
                removed.extend([row["manifest_source"], row["readings_source"]])
            rows_by_batch[batch] = row
        except (OSError, ValueError) as exc:
            failures.append({"batch": int(batch), "error": str(exc)})
    retained_existing = sum(1 for batch in existing_rows if batch not in {str(pair["batch"]) for pair in pairs})
    rows = sorted(rows_by_batch.values(), key=lambda row: int(row["batch"]))
    encoded = b"".join((json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8") for row in rows)
    temporary = ARCHIVE_INDEX.with_name(ARCHIVE_INDEX.name + ".tmp")
    temporary.write_bytes(encoded)
    os.replace(temporary, ARCHIVE_INDEX)
    report = {
        "schema_version": "chatgpt-archive-report-v1",
        "generated_at": _now(),
        "archive_index": str(ARCHIVE_INDEX.relative_to(ROOT)).replace("\\", "/"),
        "batch_pairs": len(pairs),
        "archived_batches": len(rows),
        "retained_existing_batches": retained_existing,
        "failure_count": len(failures),
        "failures": failures,
        "cleaned_working_files": removed,
        "execute_requested": execute,
        "clean_working_requested": clean_working,
        "runtime_seconds": round(time.perf_counter() - started, 3),
    }
    report_path = ROOT / "reports" / "chatgpt_archive.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


def verify_archive(*, write_report: bool = True) -> dict:
    """Verify every compressed bundle against its immutable archive index."""
    started = time.perf_counter()
    failures = []
    rows = list(_rows(ARCHIVE_INDEX)) if ARCHIVE_INDEX.exists() else []
    receipt_ids = {row.get("receipt_id") for row in _rows(RECEIPT_PATH)} if RECEIPT_PATH.exists() else set()
    for row in rows:
        if row.get("receipt_id") not in receipt_ids:
            failures.append({"batch": row.get("batch"), "error": "receipt_missing"})
        for label in ("manifest", "readings"):
            archive_path = ROOT / row.get(f"{label}_archive", "")
            expected = (row.get(label) or {}).get("source_sha256")
            if not archive_path.exists():
                failures.append({"batch": row.get("batch"), "label": label, "error": "archive_missing"})
                continue
            try:
                digest = hashlib.sha256()
                count = 0
                with gzip.open(archive_path, "rb") as handle:
                    for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                        digest.update(chunk)
                        count += chunk.count(b"\n")
                if digest.hexdigest() != expected:
                    failures.append({"batch": row.get("batch"), "label": label, "error": "source_hash_mismatch"})
                expected_rows = row.get("manifest_rows" if label == "manifest" else "reading_rows")
                if count != expected_rows:
                    failures.append({"batch": row.get("batch"), "label": label, "error": "row_count_mismatch", "actual": count})
            except (OSError, gzip.BadGzipFile) as exc:
                failures.append({"batch": row.get("batch"), "label": label, "error": str(exc)})
    result = {
        "schema_version": "chatgpt-archive-verification-v1",
        "generated_at": _now(),
        "status": "passed" if rows and not failures else "failed",
        "archive_rows": len(rows),
        "bundles_checked": len(rows) * 2,
        "failure_count": len(failures),
        "failures": failures,
        "runtime_seconds": round(time.perf_counter() - started, 3),
    }
    if write_report:
        path = ROOT / "reports" / "chatgpt_archive_verification.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result


def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "report", "archive", "verify-archive"))
    parser.add_argument("--no-append", action="store_true")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--clean-working", action="store_true")
    args = parser.parse_args()
    report = (archive_batches(execute=args.execute, clean_working=args.clean_working)
              if args.command == "archive" else
              verify_archive() if args.command == "verify-archive" else
              build_receipts(append=not args.no_append))
    print(json.dumps(report, ensure_ascii=True))


if __name__ == "__main__":
    _main()
