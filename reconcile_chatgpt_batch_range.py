"""Reconcile staged ChatGPT batch manifests/reports with the local result ledger.

This is an audit-only tool. It never creates readings or promotes candidates.
It records missing reading bundles explicitly so a manifest/report cannot be
mistaken for an imported semantic result.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


COMPLETED_STATUSES = {"completed", "complete", "imported"}


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSONL at {path}:{line_number}: {exc}") from exc
            if not isinstance(value, dict):
                raise ValueError(f"non-object JSONL row at {path}:{line_number}")
            rows.append(value)
    return rows


def count_authoritative_results(path: Path) -> dict[str, int]:
    rows = read_jsonl(path)
    valid_completed = {
        row.get("task_id")
        for row in rows
        if row.get("task_id")
        and row.get("validation_status") == "valid"
        and row.get("execution_status") in COMPLETED_STATUSES
    }
    return {
        "rows": len(rows),
        "valid_completed_unique_tasks": len(valid_completed),
    }


def batch_report(root: Path, number: int) -> tuple[Path | None, dict[str, Any]]:
    candidates = [
        root / "reports" / f"chatgpt_batch{number}_reconcile_current.json",
        root / "reports" / f"chatgpt_batch{number}_import.json",
    ]
    for path in candidates:
        if path.exists():
            return path, json.loads(path.read_text(encoding="utf-8"))
    return None, {}


def reconcile(root: Path, first: int, last: int) -> dict[str, Any]:
    batches: list[dict[str, Any]] = []
    totals = {
        "manifest_passages": 0,
        "readings_passages": 0,
        "missing_readings_passages": 0,
        "valid_imported_rows": 0,
        "duplicate_valid_completed_rows": 0,
    }

    for number in range(first, last + 1):
        prefix = root / "data" / "ChatGPT" / f"chatgpt_batch{number}_500"
        manifest_candidates = [
            prefix.with_name(prefix.name + "_manifest.jsonl"),
            prefix.with_name(prefix.name + "_manifest_reconstructed.jsonl"),
        ]
        manifest_path = next((path for path in manifest_candidates if path.exists()), manifest_candidates[0])
        readings_path = prefix.with_name(prefix.name + "_readings.jsonl")
        source_report_path = prefix.with_name(prefix.name + "_report.json")
        report_path, report = batch_report(root, number)
        manifest_rows = read_jsonl(manifest_path)
        reading_rows = read_jsonl(readings_path)
        counts = report.get("counts", {}) if isinstance(report, dict) else {}
        imported = report.get("status") == "import_complete" if report else False
        eligible = counts.get("eligible_missing_import")
        duplicate = counts.get("duplicate_valid_completed")
        if eligible is None:
            eligible = 0 if imported else None
        if duplicate is None:
            duplicate = 0

        missing_readings = bool(manifest_rows) and not readings_path.exists()
        if missing_readings:
            totals["missing_readings_passages"] += len(manifest_rows)
        totals["manifest_passages"] += len(manifest_rows)
        totals["readings_passages"] += len(reading_rows)
        totals["valid_imported_rows"] += int(counts.get("validation_valid", 0) or 0)
        totals["duplicate_valid_completed_rows"] += int(duplicate or 0)

        batches.append(
            {
                "batch": number,
                "manifest_path": str(manifest_path.relative_to(root)) if manifest_path.exists() else None,
                "manifest_rows": len(manifest_rows),
                "readings_path": str(readings_path.relative_to(root)) if readings_path.exists() else None,
                "reading_rows": len(reading_rows),
                "source_report_path": str(source_report_path.relative_to(root)) if source_report_path.exists() else None,
                "import_report_path": str(report_path.relative_to(root)) if report_path else None,
                "import_status": report.get("status") if report else "missing_import_report",
                "validation_valid": counts.get("validation_valid"),
                "eligible_missing_import": eligible,
                "duplicate_valid_completed": duplicate,
                "missing_readings_bundle": missing_readings,
                "candidate_only": report.get("promotion_authorized") is False if report else True,
            }
        )

    ledger = count_authoritative_results(root / "cache" / "task_exchange" / "results.jsonl")
    missing = totals["missing_readings_passages"]
    supplied = totals["readings_passages"]
    return {
        "version": "chatgpt-batch-range-reconciliation-v1",
        "range": {"first_batch": first, "last_batch": last},
        "batches": batches,
        "totals": totals,
        "expected_passages_if_all_manifests_had_readings": totals["manifest_passages"],
        "supplied_reading_passages": supplied,
        "missing_reading_passages": missing,
        "authoritative_result_ledger": ledger,
        "current_completed_passages": ledger["valid_completed_unique_tasks"],
        "expected_after_missing_bundle": ledger["valid_completed_unique_tasks"] + missing,
        "reconciliation_status": "complete_with_missing_bundle" if missing else "complete",
        "semantic_extraction_repeated": False,
        "promotion_authorized": False,
        "notes": [
            "A manifest or source report is not treated as a reading bundle.",
            "Missing readings remain unresolved rather than being reconstructed or fabricated.",
            "All imported ChatGPT results remain candidate-only pending semantic review.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--first-batch", type=int, default=6)
    parser.add_argument("--last-batch", type=int, default=14)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("reports/chatgpt_batches_6_14_reconciliation.json"),
    )
    args = parser.parse_args()
    root = args.root.resolve()
    output = args.output if args.output.is_absolute() else root / args.output
    result = reconcile(root, args.first_batch, args.last_batch)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output), "status": result["reconciliation_status"], "current_completed_passages": result["current_completed_passages"], "missing_reading_passages": result["missing_reading_passages"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
