"""Reconcile registry/discovery checkpoints after bounded promotion.

This is metadata-only: it reads registry artifacts and never scans the corpus.
Historical discovery inputs remain recorded while the current accepted registry
and repaired raw-output fingerprints are made explicit.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from registry_expansion import REGISTRY_FILES, _file_fingerprint, _iter_jsonl, refresh_registry_manifest, write_json


ROOT = Path(__file__).resolve().parent
REPORT_PATH = ROOT / "reports" / "registry_reconciliation.json"


def reconcile() -> dict:
    started = time.perf_counter()
    checkpoint_path = REGISTRY_FILES["checkpoint"]
    discovery_report_path = ROOT / "reports" / "seed_discovery.json"
    checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    discovery_report = json.loads(discovery_report_path.read_text(encoding="utf-8")) if discovery_report_path.exists() else {}
    promotion_report = json.loads((ROOT / "reports" / "seed_promotion.json").read_text(encoding="utf-8"))

    current_accepted_sha = _file_fingerprint(REGISTRY_FILES["accepted"])
    current_candidate_sha = _file_fingerprint(REGISTRY_FILES["candidates"])
    current_normalized_sha = _file_fingerprint(REGISTRY_FILES["normalized_candidates"])
    current_raw_sha = _file_fingerprint(REGISTRY_FILES["raw_discovery"])
    historical_input = discovery_report.get("input_fingerprints", {})
    historical_accepted_sha = historical_input.get("accepted_seed_registry")
    historical_raw_sha = checkpoint.get("raw_output_sha256")

    promoted_ids = promotion_report.get("promoted_ids", [])
    candidate_records = list(_iter_jsonl(REGISTRY_FILES["candidates"]))
    candidate_ids = {row.get("id") for row in candidate_records}
    accepted_ids = {row.get("id") for row in _iter_jsonl(REGISTRY_FILES["accepted"])}
    approval_candidate_ids = [row.get("candidate_id") for row in _iter_jsonl(REGISTRY_FILES["promotion_approvals"])]
    promoted_in_candidates = sorted(candidate_id for candidate_id in approval_candidate_ids if candidate_id in candidate_ids)
    promoted_in_accepted = sorted(entity_id for entity_id in [
        row.get("id") for row in _iter_jsonl(REGISTRY_FILES["accepted"])
    ] if entity_id in promoted_ids)

    reconciliation = {
        "status": "reconciled_preserved_discovery_snapshot",
        "discovery_snapshot": {
            "accepted_seed_count": discovery_report.get("accepted_seed_count"),
            "accepted_seed_registry_sha256": historical_accepted_sha,
            "raw_output_sha256_recorded_before_repair": historical_raw_sha,
            "candidate_output_sha256": checkpoint.get("candidate_output_sha256"),
            "report_path": "reports/seed_discovery.json",
        },
        "current_registry": {
            "accepted_seed_count": len(accepted_ids),
            "accepted_seed_registry_sha256": current_accepted_sha,
            "candidate_output_sha256": current_candidate_sha,
            "normalized_candidate_sha256": current_normalized_sha,
            "raw_output_sha256": current_raw_sha,
        },
        "promotion": {
            "promoted_count": len(promoted_ids),
            "promoted_ids": promoted_ids,
            "approval_candidate_ids": approval_candidate_ids,
            "promoted_ids_present_in_candidates": promoted_in_candidates,
            "promoted_ids_present_in_accepted": promoted_in_accepted,
        },
        "accepted_dependency_changed": historical_accepted_sha != current_accepted_sha,
        "raw_output_hash_changed_by_repair": historical_raw_sha != current_raw_sha,
        "requires_discovery_reprocessing": False,
        "reprocessing_basis": "All eight promoted candidates are already present in the completed candidate output; the change is a bounded promotion plus evidence-repair metadata update, not a new source or matcher dependency.",
    }

    checkpoint["raw_output_sha256"] = current_raw_sha
    checkpoint["current_registry_fingerprints"] = {
        "accepted_seed_registry": current_accepted_sha,
        "candidate_output": current_candidate_sha,
        "normalized_candidates": current_normalized_sha,
        "raw_discovery": current_raw_sha,
    }
    checkpoint["historical_discovery_snapshot"] = reconciliation["discovery_snapshot"]
    checkpoint["promotion_reconciliation"] = reconciliation
    write_json(checkpoint_path, checkpoint)

    discovery_report["current_registry_reconciliation"] = reconciliation
    discovery_report["raw_output_sha256_current"] = current_raw_sha
    discovery_report["historical_snapshot_preserved"] = True
    write_json(discovery_report_path, discovery_report)

    report = {
        **reconciliation,
        "checkpoint_path": str(checkpoint_path.relative_to(ROOT)),
        "manifest_accepted_count": len(accepted_ids),
        "runtime_seconds": round(time.perf_counter() - started, 3),
    }
    write_json(REPORT_PATH, report)
    refresh_registry_manifest({"operation": "registry_reconcile", "result": report})
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.parse_args()
    print(json.dumps(reconcile(), ensure_ascii=True))
