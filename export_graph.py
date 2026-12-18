"""Create a rights-aware manifest for the local JSONL graph export.

The graph's canonical representation is the validated JSONL snapshot under
``graph/``.  This command does not copy or publish protected source text.  It
records the exact snapshot, input fingerprints, artifact hashes and conversion
instructions so a local consumer can inspect or convert the export without an
LLM, server, database or network service.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
GRAPH = ROOT / "graph"
DEFAULT_OUTPUT = ROOT / "reports" / "graph_export_manifest.json"

CORE_ARTIFACTS = (
    ("assertions.jsonl", "accepted_assertions"),
    ("entities.jsonl", "entities"),
    ("mentions.jsonl", "mentions"),
    ("events.jsonl", "events"),
    ("references.jsonl", "references"),
    ("provenance.jsonl", "provenance"),
    ("candidates/assertions.jsonl", "candidate_assertions"),
    ("candidates/events.jsonl", "candidate_events"),
    ("review/accepted_relationships.jsonl", "review_accepted_relationships"),
    ("review/relationship_review_decisions.jsonl", "review_decisions"),
    ("review/unresolved_mentions.jsonl", "unresolved_mentions"),
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _jsonl_count(path: Path) -> int:
    if not path.exists() or path.suffix != ".jsonl":
        return 0
    with path.open(encoding="utf-8-sig") as handle:
        return sum(1 for line in handle if line.strip())


def build_manifest(output: Path = DEFAULT_OUTPUT) -> dict[str, Any]:
    graph_manifest_path = GRAPH / "manifest.json"
    checkpoint_path = GRAPH / "build_checkpoint.json"
    graph_manifest = json.loads(graph_manifest_path.read_text(encoding="utf-8-sig")) if graph_manifest_path.exists() else {}
    checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8-sig")) if checkpoint_path.exists() else {}
    artifacts: list[dict[str, Any]] = []
    missing: list[str] = []
    for relative, role in CORE_ARTIFACTS:
        path = GRAPH / relative
        if not path.exists():
            missing.append(relative)
            continue
        artifacts.append({
            "path": f"graph/{relative}",
            "role": role,
            "bytes": path.stat().st_size,
            "records": _jsonl_count(path),
            "sha256": _sha256(path),
        })
    inputs = checkpoint.get("inputs") or {}
    report: dict[str, Any] = {
        "version": "graph-export-manifest-v1",
        "status": "complete" if not missing and graph_manifest else "incomplete",
        "representation": "validated_local_jsonl_snapshot",
        "copy_mode": "manifest_only_no_source_copy",
        "snapshot": {
            "graph_manifest_sha256": _sha256(graph_manifest_path) if graph_manifest_path.exists() else None,
            "build_checkpoint_sha256": _sha256(checkpoint_path) if checkpoint_path.exists() else None,
            "corpus_sha256": graph_manifest.get("passages_sha256"),
            "ontology_sha256": inputs.get("ontology_sha256"),
            "rights_policy": graph_manifest.get("rights_policy", "local_only_scope_unconfirmed"),
            "compile_mode": graph_manifest.get("compile_mode"),
        },
        "artifacts": artifacts,
        "missing_artifacts": missing,
        "conversion": {
            "documentation": "docs/graph-export.md",
            "jsonl_contract": "schemas/README.md",
            "note": "Convert accepted assertions to RDF/GraphML only in an authorized local environment; preserve assertion IDs, evidence IDs, predicates, qualifiers and provenance.",
        },
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    args = parser.parse_args()
    output = Path(args.output)
    if not output.is_absolute():
        output = ROOT / output
    report = build_manifest(output)
    print(json.dumps({"status": report["status"], "artifacts": len(report["artifacts"]), "missing": report["missing_artifacts"], "output": str(output)}, ensure_ascii=True))


if __name__ == "__main__":
    main()
