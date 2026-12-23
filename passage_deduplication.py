"""Build a non-destructive, source-aware passage alias registry.

The canonical corpus remains authoritative.  Exact text equality alone is not
enough to merge passages because quoted scripture, chapter representations and
Chroma/direct mirrors have distinct provenance.  This module only aliases a
record when its source identity, locator metadata and content hashes all agree.
All other overlap groups are retained as distinct records and are reported for
review rather than silently removed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


ROOT = Path(__file__).resolve().parent
CORPUS_PATH = ROOT / "corpus" / "passages.jsonl"
OVERLAP_REPORT_PATH = ROOT / "reports" / "passage_overlap_audit.json"
ALIAS_PATH = ROOT / "registry" / "passage_aliases.jsonl"
REPORT_PATH = ROOT / "reports" / "passage_deduplication.json"
SCHEMA_VERSION = "passage-deduplication-v1"

# These fields establish that two rows refer to the same source location and
# extraction unit.  ``source_order`` is important for direct pages containing
# repeated text at different positions.
IDENTITY_FIELDS = (
    "source_kind",
    "url",
    "work_id",
    "edition_id",
    "language",
    "canonical_ref",
    "reference",
    "section_type",
    "source_order",
    "title",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _iter_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    if not path.exists():
        return
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSONL at {path}:{line_number}: {exc}") from exc
            if isinstance(row, dict):
                yield row


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _display_path(path: Path) -> str:
    """Use repository-relative paths when possible, absolute paths in tests."""
    try:
        return str(path.relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return str(path)


def _load_overlap_report(path: Path) -> dict[str, Any]:
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read overlap report {path}: {exc}") from exc
    if not isinstance(report, dict) or not isinstance(report.get("exact_duplicate_groups"), list):
        raise ValueError("overlap report does not contain exact_duplicate_groups")
    return report


def _load_rows_for_groups(corpus_path: Path, groups: list[list[str]]) -> dict[str, dict[str, Any]]:
    wanted = {passage_id for group in groups for passage_id in group}
    rows: dict[str, dict[str, Any]] = {}
    for row in _iter_jsonl(corpus_path):
        passage_id = row.get("id")
        if passage_id in wanted:
            rows[passage_id] = row
    return rows


def _same_identity(rows: list[dict[str, Any]]) -> bool:
    if not rows:
        return False
    identities = {tuple(row.get(field) for field in IDENTITY_FIELDS) for row in rows}
    hashes = {(row.get("text_sha256"), row.get("raw_sha256")) for row in rows}
    return len(identities) == 1 and len(hashes) == 1 and None not in hashes


def _classify_group(rows: list[dict[str, Any]]) -> tuple[str, bool]:
    if not rows:
        return "missing_corpus_rows", False
    kinds = {row.get("source_kind") for row in rows}
    urls = {row.get("url") for row in rows}
    raw_hashes = {row.get("raw_sha256") for row in rows}
    if len(kinds) == len(urls) == len(raw_hashes) == 1:
        if _same_identity(rows):
            return "same_source_same_url_same_locator", True
        return "same_source_same_url_distinct_locator", False
    if len(urls) == 1 and len(kinds) > 1:
        return "cross_source_same_url_mirror", False
    return "cross_url_reused_text", False


def build_policy(
    *,
    corpus_path: Path = CORPUS_PATH,
    overlap_report_path: Path = OVERLAP_REPORT_PATH,
    alias_path: Path = ALIAS_PATH,
    report_path: Path = REPORT_PATH,
) -> dict[str, Any]:
    """Build aliases and a review report without changing corpus or graph rows."""
    started = time.perf_counter()
    overlap = _load_overlap_report(overlap_report_path)
    groups = overlap["exact_duplicate_groups"]
    if any(not isinstance(group, list) or not group for group in groups):
        raise ValueError("overlap report contains an empty or invalid exact group")
    rows = _load_rows_for_groups(corpus_path, groups)

    aliases: list[dict[str, Any]] = []
    classifications: Counter[str] = Counter()
    safe_groups = 0
    preserved_groups = 0
    missing_rows = 0
    group_records: list[dict[str, Any]] = []

    for group in groups:
        group_rows = [rows[passage_id] for passage_id in group if passage_id in rows]
        if len(group_rows) != len(group):
            missing_rows += 1
        if len(group_rows) != len(group):
            label, safe = "missing_corpus_rows", False
        else:
            label, safe = _classify_group(group_rows)
        classifications[label] += 1
        if safe:
            safe_groups += 1
            canonical = min(row["id"] for row in group_rows)
            for row in sorted(group_rows, key=lambda item: item["id"]):
                if row["id"] == canonical:
                    continue
                aliases.append({
                    "schema_version": SCHEMA_VERSION,
                    "alias_id": row["id"],
                    "canonical_id": canonical,
                    "reason": label,
                    "resolution": "deterministic_source_identity_alias",
                    "text_sha256": row.get("text_sha256"),
                    "raw_sha256": row.get("raw_sha256"),
                    "source_kind": row.get("source_kind"),
                    "url": row.get("url"),
                    "work_id": row.get("work_id"),
                    "reference": row.get("reference"),
                    "section_type": row.get("section_type"),
                    "source_order": row.get("source_order"),
                    "evidence": {
                        "corpus_path": _display_path(corpus_path),
                        "overlap_report": _display_path(overlap_report_path),
                        "exact_group_size": len(group),
                    },
                })
        else:
            preserved_groups += 1
        group_records.append({
            "group": group,
            "classification": label,
            "safe_alias": safe,
            "row_count": len(group_rows),
            "record_count_preserved": len(group_rows) if not safe else 1,
        })

    aliases.sort(key=lambda row: row["alias_id"])
    alias_lines = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in aliases)
    _atomic_write(alias_path, alias_lines)

    report: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": _now(),
        "status": "passed" if not missing_rows else "failed",
        "corpus_path": _display_path(corpus_path),
        "overlap_report_path": _display_path(overlap_report_path),
        "alias_path": _display_path(alias_path),
        "passage_count": sum(1 for _ in _iter_jsonl(corpus_path)),
        "exact_duplicate_group_count": len(groups),
        "classification_counts": dict(classifications),
        "safe_alias_group_count": safe_groups,
        "safe_alias_record_count": len(aliases),
        "preserved_group_count": preserved_groups,
        "missing_corpus_group_count": missing_rows,
        "runtime_seconds": round(time.perf_counter() - started, 3),
        "alias_sha256": _sha256(alias_path),
        "policy": {
            "merge_condition": list(IDENTITY_FIELDS) + ["text_sha256", "raw_sha256"],
            "cross_source_mirrors_preserved": True,
            "different_locator_records_preserved": True,
            "corpus_modified": False,
            "graph_modified": False,
            "automatic_deletion": False,
        },
        "groups": group_records,
    }
    _atomic_write(report_path, json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=CORPUS_PATH)
    parser.add_argument("--overlap-report", type=Path, default=OVERLAP_REPORT_PATH)
    parser.add_argument("--aliases", type=Path, default=ALIAS_PATH)
    parser.add_argument("--report", type=Path, default=REPORT_PATH)
    args = parser.parse_args()
    report = build_policy(
        corpus_path=args.corpus,
        overlap_report_path=args.overlap_report,
        alias_path=args.aliases,
        report_path=args.report,
    )
    print(json.dumps({
        "status": report["status"],
        "exact_duplicate_group_count": report["exact_duplicate_group_count"],
        "safe_alias_group_count": report["safe_alias_group_count"],
        "safe_alias_record_count": report["safe_alias_record_count"],
        "preserved_group_count": report["preserved_group_count"],
        "missing_corpus_group_count": report["missing_corpus_group_count"],
    }, ensure_ascii=False))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
