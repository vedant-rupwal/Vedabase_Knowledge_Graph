"""Reconstruct a missing ChatGPT task manifest from the authoritative ledger.

Some historical reading bundles were delivered without their matching manifest.
The task ledger already stores the exact task metadata and source hash, so this
tool reconstructs only those rows.  It never changes task status, readings or
candidate artifacts; the normal importer remains the publication boundary.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from pipeline import write_jsonl


ROOT = Path(__file__).resolve().parent
DEFAULT_LEDGER = ROOT / "cache" / "in_agent_semantic" / "task_ledger.jsonl"


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def reconstruct(readings_path: Path, output_path: Path, ledger_path: Path = DEFAULT_LEDGER) -> dict[str, Any]:
    readings = _read_jsonl(readings_path)
    ledger_rows = _read_jsonl(ledger_path)
    by_task = {str(row.get("task_id") or row.get("id")): row for row in ledger_rows
               if row.get("task_id") or row.get("id")}
    output: list[dict[str, Any]] = []
    missing: list[str] = []
    duplicate_ids: set[str] = set()
    seen: set[str] = set()
    for reading in readings:
        task_id = str(reading.get("task_id") or reading.get("id") or "")
        if task_id in seen:
            duplicate_ids.add(task_id)
            continue
        seen.add(task_id)
        task = by_task.get(task_id)
        if not task:
            missing.append(task_id)
            continue
        row = dict(task)
        row["task_id"] = task_id
        row["id"] = task_id
        output.append(row)
    if missing:
        raise ValueError(f"missing {len(missing)} task IDs from authoritative ledger: {missing[:3]}")
    if len(output) != len(readings):
        raise ValueError(f"manifest reconstruction lost rows: {len(output)} != {len(readings)}")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    write_jsonl(output_path, output)
    return {
        "status": "reconstructed",
        "readings": len(readings),
        "manifest_rows": len(output),
        "duplicate_reading_ids": len(duplicate_ids),
        "missing_task_ids": len(missing),
        "source": str(readings_path.relative_to(ROOT)).replace("\\", "/") if readings_path.is_relative_to(ROOT) else str(readings_path),
        "output": str(output_path.relative_to(ROOT)).replace("\\", "/") if output_path.is_relative_to(ROOT) else str(output_path),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--readings", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--ledger", default=str(DEFAULT_LEDGER))
    args = parser.parse_args()
    resolve = lambda value: Path(value) if Path(value).is_absolute() else ROOT / value
    print(json.dumps(reconstruct(resolve(args.readings), resolve(args.output), resolve(args.ledger)), ensure_ascii=True))


if __name__ == "__main__":
    main()
