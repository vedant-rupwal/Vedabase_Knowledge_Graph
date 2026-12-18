"""Read-only Viśvarūpa reuse and reconciliation adapter.

This module is deliberately kept in the Vedabase repository.  The sibling
``visvarupa`` checkout is an upstream, MIT-licensed code/data source and is
never edited by this adapter.  Alias registries are imported as *candidate
provenance only*; upstream graph edges, theological assertions and source
passages are not imported into the Vedabase graph.

The adapter produces four audit artifacts:

* ``reports/visvarupa_source_inventory.json``
* ``reports/visvarupa_reuse_matrix.json`` (+ Markdown)
* ``reports/visvarupa_ontology_crosswalk.json`` (+ Markdown)
* ``reports/visvarupa_entity_reconciliation.json`` and
  ``registry/upstream_reconciliation.jsonl``

The normalization helpers below are a small MIT-attributed port of the
dependency-free portions of ``visvarupa/pipeline/visvarupa/translit.py``.
The upstream implementation imports ``indic-transliteration`` at module load;
the local project intentionally has no such dependency, so the adapter uses
the equivalent match-key algorithm without changing the upstream checkout.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
UPSTREAM_ROOT = ROOT.parent / "visvarupa"
PACKS_ROOT = UPSTREAM_ROOT / "packs"
REGISTRY_ROOT = ROOT / "registry"
REPORTS_ROOT = ROOT / "reports"
RECONCILIATION_PATH = REGISTRY_ROOT / "upstream_reconciliation.jsonl"

TYPE_MAP = {
    "person": "Personality",
    "concept": "PhilosophicalConcept",
    "place": "Place",
    "group": "Lineage",
    "lineage": "Lineage",
    "object": "SacredObject",
    "text": "Work",
    "practice": "SpiritualPractice",
    "event": "Event",
    "story": "Event",
    "emotion": "PhilosophicalConcept",
    "meter": "Term",
    "ascription": "Term",
}

HIGH_VALUE_TYPES = {
    "Personality", "Place", "Lineage", "Event", "SacredObject",
    "SpiritualPractice", "Work",
}


def _sha256(path: Path) -> str | None:
    if not path.exists():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                         encoding="utf-8")
    temporary.replace(path)


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text("".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
                                     for row in sorted(rows, key=lambda row: str(row.get("id", "")))),
                         encoding="utf-8")
    temporary.replace(path)


# MIT-attributed port of Viśvarūpa's ``translit.match_key``.  This is used for
# comparison only; a collision is recorded as ambiguous and never becomes an
# identity assertion.
def upstream_match_key(value: str) -> str:
    value = unicodedata.normalize("NFC", str(value)).lower()
    for before, after in (("ṛ", "r"), ("ṝ", "r"), ("ś", "s"), ("ṣ", "s"),
                          ("sh", "s"), ("ri", "r"), ("ch", "c"), ("ṃ", "m"),
                          ("ṁ", "m"), ("ḥ", ""), ("aa", "a"), ("ee", "i"),
                          ("oo", "u")):
        value = value.replace(before, after)
    value = unicodedata.normalize("NFKD", value)
    value = "".join(char for char in value if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]", "", value)


def _canonical_key(value: str) -> str:
    value = unicodedata.normalize("NFKD", str(value)).casefold()
    value = "".join(char for char in value if not unicodedata.combining(char))
    value = re.sub(r"[^a-z0-9]+", " ", value).strip()
    return value or "unicode:" + hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:24]


def _upstream_label(entity: dict) -> str:
    for key in ("en", "label", "sa"):
        if isinstance(entity.get(key), str) and entity[key].strip():
            return entity[key].strip()
    for alias in entity.get("aliases", []):
        value = alias.get("a") if isinstance(alias, dict) else alias
        if isinstance(value, str) and value.strip():
            return value.strip()
    return str(entity.get("id", "unknown"))


def _upstream_aliases(entity: dict) -> list[str]:
    values: list[str] = []
    for key in ("label", "en", "sa"):
        if isinstance(entity.get(key), str) and entity[key].strip():
            values.append(entity[key].strip())
    for alias in entity.get("aliases", []):
        value = alias.get("a") if isinstance(alias, dict) else alias
        if isinstance(value, str) and value.strip():
            values.append(value.strip())
    return sorted(set(values))


def source_inventory() -> dict:
    """Inventory pack manifests, licences and upstream edge files read-only."""
    packs: list[dict] = []
    total_alias_entities = 0
    total_aliases = 0
    total_edge_records = 0
    relationship_predicates: Counter[str] = Counter()
    for pack_root in sorted(path for path in PACKS_ROOT.iterdir() if path.is_dir()):
        manifest_path = pack_root / "manifest.json"
        alias_path = pack_root / "alias_registry.json"
        manifest = _read_json(manifest_path, {}) or {}
        alias_doc = _read_json(alias_path, {}) or {}
        alias_entities = alias_doc.get("entities", []) if isinstance(alias_doc, dict) else []
        edge_files = sorted((pack_root / "edges").glob("*.jsonl")) if (pack_root / "edges").exists() else []
        edge_records = 0
        for edge_file in edge_files:
            for row in _read_jsonl(edge_file):
                edge_records += 1
                predicate = row.get("p") or row.get("predicate") or row.get("type")
                if predicate:
                    relationship_predicates[str(predicate)] += 1
        sources = manifest.get("sources", []) if isinstance(manifest, dict) else []
        packs.append({
            "pack": pack_root.name,
            "manifest": str(manifest_path.relative_to(UPSTREAM_ROOT)).replace("\\", "/"),
            "manifest_sha256": _sha256(manifest_path),
            "alias_registry": str(alias_path.relative_to(UPSTREAM_ROOT)).replace("\\", "/"),
            "alias_registry_sha256": _sha256(alias_path),
            "alias_entity_count": len(alias_entities),
            "alias_count": sum(len(entity.get("aliases", [])) for entity in alias_entities),
            "edge_files": [str(path.relative_to(UPSTREAM_ROOT)).replace("\\", "/") for path in edge_files],
            "edge_record_count": edge_records,
            "sources": [
                {key: source.get(key) for key in ("id", "role", "lang", "title", "licence", "redistribute", "url", "commit")}
                for source in sources if isinstance(source, dict)
            ],
        })
        total_alias_entities += len(alias_entities)
        total_aliases += sum(len(entity.get("aliases", [])) for entity in alias_entities)
        total_edge_records += edge_records
    return {
        "upstream_root": str(UPSTREAM_ROOT),
        "code_license": {"path": "visvarupa/LICENSE", "license": "MIT", "sha256": _sha256(UPSTREAM_ROOT / "LICENSE")},
        "graph_data_license": {"path": "visvarupa/DATA_LICENSE.md", "license": "CC BY 4.0 for authored graph data; source-specific otherwise",
                               "sha256": _sha256(UPSTREAM_ROOT / "DATA_LICENSE.md")},
        "pack_count": len(packs),
        "packs": packs,
        "totals": {
            "alias_entities_examined": total_alias_entities,
            "alias_values_examined": total_aliases,
            "edge_records_examined_for_inventory_only": total_edge_records,
            "relationship_predicate_counts_inventory_only": dict(sorted(relationship_predicates.items())),
        },
        "relationship_import_policy": "Upstream edges are hypotheses/reference inventory only and are not imported into the Vedabase graph.",
        "nonredistributable_source_policy": "Only alias metadata and provenance are retained locally; source passages remain governed by each manifest source licence.",
    }


def reuse_matrix() -> dict:
    """Document exact upstream components and their target treatment."""
    entries = [
        {
            "component": "Deterministic transliteration and matching",
            "source": "visvarupa/pipeline/visvarupa/translit.py",
            "functions": ["readable_fold", "slugify", "match_key", "sa_norm", "english_variants"],
            "dependencies": ["indic-transliteration (only for Devanāgari↔IAST helpers)"],
            "license": "MIT code; attribution retained in visvarupa_reuse.py",
            "decision": "adapt-modify",
            "target_integration": "upstream_match_key is used for spelling comparison in reconciliation; identity collisions remain ambiguous",
            "changes": ["dependency-free local port for match_key", "no upstream file edits", "no automatic identity merge"],
        },
        {
            "component": "Source parser, spine and deterministic hub tagging",
            "source": "visvarupa/pipeline/visvarupa/newtext.py",
            "functions": ["parse_source", "parse_text", "build_spine", "speaker_name", "tag_hubs", "speaker_turns"],
            "dependencies": ["visvarupa.newpack", "visvarupa.translit", "visvarupa.util"],
            "license": "MIT code; source text licences remain per manifest",
            "decision": "adapt",
            "target_integration": "parser and speaker heuristics are a reference for future Vedabase source adapters; existing canonical corpus is not reacquired",
            "changes": ["map to passage IDs/text_sha256 rather than pack loci", "retain Bengali/English section context", "do not rewrite corpus"],
        },
        {
            "component": "Inflection-aware alias matcher and discourse segments",
            "source": "visvarupa/pipeline/visvarupa/itihasa/tag.py",
            "functions": ["inflect", "Matcher", "english_index", "build_segments", "_refine_addressees"],
            "dependencies": ["seed_aliases", "DuckDB staged epic tables"],
            "license": "MIT code",
            "decision": "adapt-modify",
            "target_integration": "local MultiPatternMatcher/Aho–Corasick and speaker/addressee candidate lifecycle; no pack-handle imports",
            "changes": ["Unicode-aware Vedabase offsets", "candidate-only ambiguity", "map turns to target evidence schema"],
        },
        {
            "component": "Bounded in-agent extraction queue",
            "source": "visvarupa/pipeline/visvarupa/itihasa/workqueue.py + visvarupa/workqueue/EXTRACTION_SPEC.md",
            "functions": ["build_queues", "claim", "complete", "batch_handles", "_render"],
            "dependencies": ["DuckDB staging", "claims.schema.json"],
            "license": "MIT code; specification is upstream project documentation",
            "decision": "adapt",
            "target_integration": "task_exchange.py, portable_worker.py and groq_semantic.py; source_hash/schema/prompt checkpoints remain authoritative",
            "changes": ["canonical passage task manifests", "provider-neutral result import", "no raw workqueue reads in main session"],
        },
        {
            "component": "Pack contract, provenance and aliases",
            "source": "visvarupa/pipeline/visvarupa/contract.py + visvarupa/pipeline/visvarupa/schemas/*.json",
            "functions": ["Prov", "Node", "Edge", "AliasRegistry", "load_pack"],
            "dependencies": ["pydantic", "visvarupa pack files"],
            "license": "MIT code; pack graph data CC BY 4.0 where stated",
            "decision": "adapt",
            "target_integration": "evidence/identity/review principles crosswalk to ontology_engine.py; no direct pack loader replacement",
            "changes": ["target uses passage_id/source_url/text_sha256/span", "accepted graph remains separate from candidate registry"],
        },
        {
            "component": "Validation gates and quote grounding",
            "source": "visvarupa/pipeline/visvarupa/gates.py",
            "functions": ["SpineIndex", "run_gates", "validate_path", "_passage_text"],
            "dependencies": ["pydantic pack contract", "rapidfuzz", "compiled pack layout"],
            "license": "MIT code",
            "decision": "adapt-modify",
            "target_integration": "ontology_engine.py, graph validation and evidence validators already enforce target hashes/spans",
            "changes": ["target graph has no Viśvarūpa web compile step", "semantic assertions stay candidate-only until review"],
        },
        {
            "component": "Compile/layout/topology and web bridge builders",
            "source": "visvarupa/pipeline/visvarupa/compile.py, bridges.py, topology_metrics.py",
            "functions": ["compile_pack", "build_bridges", "validate_bridges", "topology"],
            "dependencies": ["networkx", "static web artifacts"],
            "license": "MIT code; authored graph data CC BY 4.0",
            "decision": "unsuitable-for-current-scope",
            "target_integration": "audit/reference only; frontend, visualization and unrelated deployment are explicitly out of scope",
            "changes": ["none", "do not copy web or runtime graph infrastructure"],
        },
        {
            "component": "Cross-text parallel finder",
            "source": "visvarupa/pipeline/visvarupa/parallels.py",
            "functions": ["load_corpora", "find_parallels", "run"],
            "dependencies": ["committed pack corpora", "optional DuckDB/VedaGraph read-only source"],
            "license": "MIT code; each source corpus licence applies",
            "decision": "reference-only",
            "target_integration": "possible future REFERENCES_VERSE/REFERS_TO candidate generation after source authorization",
            "changes": ["no source passage import", "no cross-tradition assertion promotion"],
        },
        {
            "component": "Alias registries and upstream pack metadata",
            "source": "visvarupa/packs/*/alias_registry.json + manifest.json",
            "functions": ["AliasEntity/aliases metadata; manifest.sources licence declarations"],
            "dependencies": ["JSON/JSONL only"],
            "license": "Graph data CC BY 4.0 where declared; source-specific licences and redistribute flags are preserved",
            "decision": "reusable-as-candidates",
            "target_integration": "registry/upstream_candidates.jsonl and registry/upstream_reconciliation.jsonl with upstream_provenance",
            "changes": ["no upstream assertion import", "no homonym merge", "Vedabase evidence required for review/promotion"],
        },
    ]
    return {
        "version": "visvarupa-reuse-matrix-v1",
        "upstream_license_policy": "MIT code may be reused with attribution; data and source licences are not broadened by this adapter.",
        "upstream_root": str(UPSTREAM_ROOT),
        "entries": entries,
    }


def ontology_crosswalk() -> dict:
    """Map upstream kinds/predicates to local types without asserting equivalence."""
    kind_rows = [
        ("person", "Personality", "direct-with-context", "Preserve deity, sage, devotee and teacher subclasses in qualifiers; do not merge homonyms."),
        ("group", "Lineage", "direct-with-context", "A group is not a person; retain group/dynasty/parampara distinction."),
        ("lineage", "Lineage", "direct", "Use only when the source names a lineage/succession."),
        ("place", "Place", "direct-with-context", "Keep geography separate from event/battle identities."),
        ("concept", "PhilosophicalConcept", "direct-with-context", "Do not equate related theological concepts without explicit source evidence."),
        ("practice", "SpiritualPractice", "direct", "Keep practice distinct from the broader philosophical discipline."),
        ("object", "SacredObject", "direct-with-context", "Require named-object evidence; do not infer from co-occurrence."),
        ("text", "Work", "direct", "Keep scriptural work identity distinct from a section or reference."),
        ("event/story", "Event", "adapt", "Story spans remain candidate events until exact Vedabase evidence and event type are reviewed."),
        ("curse/boon/vow/conflict/prophecy", "no current direct type", "candidate-only", "Require a local ontology extension; never silently collapse mechanics into Event or Concept."),
        ("emotion/meter/ascription", "Term or PhilosophicalConcept", "review", "Classification depends on section context; not an automatic personality/entity."),
    ]
    predicate_rows = [
        ("FATHER_OF", "PARENT_OF", "adapt-with-qualifier", "Store parent_relation=father; DIVINE_FATHER_OF and LEGAL_FATHER_OF remain distinct candidate extensions."),
        ("MOTHER_OF", "PARENT_OF", "adapt-with-qualifier", "Store parent_relation=mother; do not merge with generic parent evidence."),
        ("SPOUSE_OF", "SPOUSE_OF", "direct", "Symmetry and exact evidence are preserved."),
        ("SIBLING_OF", "SIBLING_OF", "direct", "Symmetry and exact evidence are preserved."),
        ("TEACHER_OF", "TEACHER_OF", "direct", "Enduring teacher-disciple relation requires explicit expression; an instruction alone is not enough."),
        ("DISCIPLE_OF", "DISCIPLE_OF", "direct", "Inverse is preserved; reported speech and identity resolution required."),
        ("PARTICIPATES_IN", "PARTICIPATES_IN", "direct", "Event endpoint must be an evidence-backed candidate."),
        ("OCCURS_AT", "OCCURRED_AT", "predicate-alias", "Target ontology uses OCCURRED_AT; source predicate is not copied verbatim."),
        ("TEACHES", "INSTRUCTS or EXPLAINS_CONCEPT", "contextual", "Choose by endpoint and explicit instruction/definition; keep verse attribution and listener qualifiers."),
        ("DEFINES_CONCEPT", "EXPLAINS_CONCEPT", "contextual", "Only explicit definitions; explanations do not become definitions automatically."),
        ("MANIFESTS_AS", "MANIFESTATION_OF", "inverse-and-theology-review", "Only with explicit theological attribution; preserve manifestation versus personality distinctions."),
        ("ADDRESSED_TO", "no direct target predicate", "candidate-only", "Speaker/addressee is discourse context, not a teacher-disciple assertion."),
        ("MENTIONS", "no direct semantic equivalent", "derived-reference-only", "Lexical mention does not imply REFERS_TO without explicit textual reference evidence."),
        ("CAUSES", "CAUSES", "direct-with-causal-qualifier", "Require explicit causal marker, modality and negation handling."),
        ("ENABLES/PREVENTS/MOTIVATES", "no current direct predicate", "candidate-only", "Propose ontology extension only after local evidence review."),
        ("CURSED_BY", "RECEIVES_CURSE", "inverse-and-qualifier", "Target subject is recipient; preserve curser identity in qualifier."),
        ("BOON_GRANTED", "RECEIVES_BOON", "inverse-and-qualifier", "Target subject is recipient; preserve giver identity in qualifier."),
        ("VOW_TAKEN", "no current direct predicate", "candidate-only", "Keep vow as a reified mechanic if the local ontology is extended."),
        ("TRIGGERED_BY/FULFILLED_IN/etc.", "no current direct predicate", "candidate-only", "Causal-chain predicates require props.causal explicit|implied and exact evidence."),
    ]
    return {
        "version": "visvarupa-vedabase-ontology-crosswalk-v1",
        "source_ontology": "visvarupa/pipeline/visvarupa/core_ontology.json",
        "target_ontology": "vedabase-knowledge-graph/ontology.json",
        "target_ontology_version": (_read_json(ROOT / "ontology.json", {}) or {}).get("version"),
        "kinds": [{"upstream": a, "target": b, "status": c, "guard": d} for a, b, c, d in kind_rows],
        "predicates": [{"upstream": a, "target": b, "status": c, "guard": d} for a, b, c, d in predicate_rows],
        "promotion_policy": "This crosswalk changes interpretation only; it never promotes upstream assertions. Every target candidate still requires local exact evidence, resolved endpoints, ontology validation and review.",
    }


def _candidate_maps() -> tuple[dict[str, dict], dict[tuple[str, str], list[dict]], dict[str, dict], list[dict]]:
    upstream = _read_jsonl(REGISTRY_ROOT / "upstream_candidates.jsonl")
    candidates = _read_jsonl(REGISTRY_ROOT / "candidates.jsonl")
    classified = {row.get("id"): row for row in _read_jsonl(REGISTRY_ROOT / "classified_candidates.jsonl")
                  if row.get("id")}
    by_upstream_id: dict[str, dict] = {}
    by_key: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in candidates:
        for upstream_id in row.get("upstream_entity_ids", []) or []:
            if upstream_id:
                by_upstream_id[str(upstream_id)] = row
        key = (str(row.get("type", "Term")), _canonical_key(row.get("canonical_name", row.get("label", ""))))
        by_key[key].append(row)
    return by_upstream_id, by_key, classified, upstream


def reconcile_entities() -> dict:
    """Reconcile every upstream alias entity against local evidence snapshots."""
    by_upstream_id, by_key, classified, upstream_candidates = _candidate_maps()
    records: list[dict] = []
    counts: Counter[str] = Counter()
    type_counts: Counter[str] = Counter()
    pack_counts: Counter[str] = Counter()
    alias_key_owners: dict[str, set[str]] = defaultdict(set)
    source_by_pack: dict[str, list[dict]] = {}
    for pack_root in sorted(path for path in PACKS_ROOT.iterdir() if path.is_dir()):
        manifest = _read_json(pack_root / "manifest.json", {}) or {}
        source_by_pack[pack_root.name] = manifest.get("sources", []) if isinstance(manifest, dict) else []
    for pack_root in sorted(path for path in PACKS_ROOT.iterdir() if path.is_dir()):
        alias_path = pack_root / "alias_registry.json"
        document = _read_json(alias_path, {}) or {}
        for entity in document.get("entities", []) if isinstance(document, dict) else []:
            source_id = str(entity.get("id", ""))
            upstream_kind = str(entity.get("kind", "term")).casefold()
            local_type = TYPE_MAP.get(upstream_kind, "Term")
            label = _upstream_label(entity)
            aliases = _upstream_aliases(entity)
            for alias in aliases:
                match_key = upstream_match_key(alias)
                if match_key:
                    alias_key_owners[match_key].add(f"{pack_root.name}:{source_id}")
            candidate = by_upstream_id.get(source_id)
            if candidate is None:
                possible = by_key.get((local_type, _canonical_key(label)), [])
                candidate = possible[0] if len(possible) == 1 else None
            candidate_id = candidate.get("id") if candidate else None
            classified_row = classified.get(candidate_id, {}) if candidate_id else {}
            accepted_matches = sorted(set(candidate.get("matched_accepted_ids", []))) if candidate else []
            upstream_ambiguous_aliases = sorted({str(a.get("a")) for a in entity.get("aliases", [])
                                                 if isinstance(a, dict) and a.get("ambiguous") and a.get("a")})
            identity_conflict = bool(candidate and (candidate.get("identity_conflict") or
                                                    len(candidate.get("upstream_entity_ids", [])) > 1 or
                                                    len(accepted_matches) > 1 or
                                                    candidate.get("ambiguity_status") not in {None, "clear", "upstream_candidate"}))
            evidence_count = int(candidate.get("evidence_count", 0) if candidate else 0)
            passage_count = int(candidate.get("distinct_passage_count", 0) if candidate else 0)
            if candidate and passage_count > 0:
                evidence_state = "corroborated_in_vedabase"
            elif candidate:
                evidence_state = "unsupported_in_vedabase"
            else:
                evidence_state = "no_reconciled_candidate"
            if identity_conflict:
                status = "ambiguous_identity"
            elif evidence_state != "corroborated_in_vedabase":
                status = evidence_state
            elif accepted_matches:
                status = "accepted_alias_overlap_corroborated"
            else:
                status = "new_corroborated_candidate"
            review_ready = bool(candidate and passage_count > 0 and not identity_conflict and
                                classified_row.get("evidence_invalid_count", 0) == 0)
            if review_ready:
                counts["review_ready_for_human"] += 1
            counts[status] += 1
            counts["upstream_entities_examined"] += 1
            counts["aliases_examined"] += len(aliases)
            if accepted_matches:
                counts["entities_matching_accepted_aliases"] += 1
            if upstream_ambiguous_aliases:
                counts["entities_with_upstream_ambiguous_aliases"] += 1
            type_counts[local_type] += 1
            pack_counts[pack_root.name] += 1
            records.append({
                "id": f"upstream-reconciliation:{pack_root.name}:{source_id}",
                "upstream_entity_id": source_id,
                "upstream_pack": pack_root.name,
                "upstream_alias_registry": str(alias_path.relative_to(UPSTREAM_ROOT)).replace("\\", "/"),
                "upstream_kind": upstream_kind,
                "target_entity_type": local_type,
                "canonical_name": label,
                "aliases": aliases,
                "upstream_match_keys": sorted({upstream_match_key(alias) for alias in aliases if upstream_match_key(alias)}),
                "upstream_ambiguous_aliases": upstream_ambiguous_aliases,
                "vedabase_candidate_id": candidate_id,
                "matched_accepted_ids": accepted_matches,
                "evidence_count": evidence_count,
                "distinct_passage_count": passage_count,
                "book_count": int(candidate.get("book_count", 0) if candidate else 0),
                "book_slugs": sorted(candidate.get("book_slugs", [])) if candidate else [],
                "supporting_source_mentions": (candidate.get("supporting_source_mentions", [])[:3]
                                                if candidate else []),
                "discovery_methods": sorted(candidate.get("discovery_methods", [])) if candidate else [],
                "classification": classified_row.get("classification"),
                "promotion_recommendation": classified_row.get("promotion_recommendation"),
                "classification_flags": sorted(classified_row.get("classification_flags", [])),
                "identity_conflict": identity_conflict,
                "evidence_state": evidence_state,
                "status": status,
                "review_ready_for_human": review_ready,
                "upstream_provenance": {
                    "source": "visvarupa",
                    "pack": pack_root.name,
                    "path": str(alias_path.relative_to(UPSTREAM_ROOT)).replace("\\", "/"),
                    "upstream_id": source_id,
                    "source_licences": [
                        {key: source.get(key) for key in ("id", "licence", "redistribute")}
                        for source in source_by_pack.get(pack_root.name, []) if isinstance(source, dict)
                    ],
                },
                "relationship_imported": False,
            })
    # Alias-key collisions are diagnostic only: same spelling is not identity.
    collision_count = sum(1 for owners in alias_key_owners.values() if len(owners) > 1)
    report = {
        "version": "visvarupa-entity-reconciliation-v1",
        "status": "complete",
        "upstream_alias_registry_files": len(list(PACKS_ROOT.rglob("alias_registry.json"))),
        "upstream_candidate_registry_count": len(upstream_candidates),
        "counts": dict(sorted(counts.items())),
        "entity_type_counts": dict(sorted(type_counts.items())),
        "pack_entity_counts": dict(sorted(pack_counts.items())),
        "alias_match_key_collision_count": collision_count,
        "alias_match_algorithm": "Viśvarūpa translit.match_key MIT-attributed port; collisions remain ambiguous",
        "upstream_relationships_imported": False,
        "vedabase_evidence_authority": "registry/candidates.jsonl and classified_candidates.jsonl; exact spans/hashes remain required",
        "promotion_policy": "No automatic promotion; review-ready means a human may inspect the local evidence, not that identity or theology is accepted.",
        "artifacts": {
            "reconciliation_jsonl": str(RECONCILIATION_PATH.relative_to(ROOT)).replace("\\", "/"),
            "source_inventory": "reports/visvarupa_source_inventory.json",
            "reuse_matrix": "reports/visvarupa_reuse_matrix.json",
            "ontology_crosswalk": "reports/visvarupa_ontology_crosswalk.json",
            "checkpoint": "reports/visvarupa_reuse_checkpoint.json",
        },
    }
    _write_jsonl(RECONCILIATION_PATH, records)
    _write_json(REPORTS_ROOT / "visvarupa_entity_reconciliation.json", report)
    return report


def _markdown_matrix(matrix: dict) -> str:
    lines = ["# Viśvarūpa reuse matrix", "", "Generated from the local read-only audit. Upstream files are not modified.", "",
             "| Component | Decision | Source/functions | Target treatment |", "|---|---|---|---|"]
    for entry in matrix["entries"]:
        source = f"`{entry['source']}`; " + ", ".join(f"`{item}`" for item in entry["functions"])
        target = entry["target_integration"]
        lines.append(f"| {entry['component']} | **{entry['decision']}** | {source} | {target} |")
    lines += ["", "License rule: MIT code is reused with attribution; graph/source data keeps the original licence and redistribute flag.", ""]
    return "\n".join(lines)


def _markdown_crosswalk(crosswalk: dict) -> str:
    lines = ["# Viśvarūpa → Vedabase ontology crosswalk", "", "Mappings are candidate interpretations, not assertions.", "",
             "## Entity kinds", "", "| Upstream | Target | Status | Guard |", "|---|---|---|---|"]
    for row in crosswalk["kinds"]:
        lines.append(f"| `{row['upstream']}` | `{row['target']}` | {row['status']} | {row['guard']} |")
    lines += ["", "## Predicates", "", "| Upstream | Target | Status | Guard |", "|---|---|---|---|"]
    for row in crosswalk["predicates"]:
        lines.append(f"| `{row['upstream']}` | `{row['target']}` | {row['status']} | {row['guard']} |")
    lines += ["", crosswalk["promotion_policy"], ""]
    return "\n".join(lines)


def build_artifacts() -> dict:
    """Build all audit artifacts without touching upstream or the accepted graph."""
    inventory = source_inventory()
    matrix = reuse_matrix()
    crosswalk = ontology_crosswalk()
    reconciliation = reconcile_entities()
    _write_json(REPORTS_ROOT / "visvarupa_source_inventory.json", inventory)
    _write_json(REPORTS_ROOT / "visvarupa_reuse_matrix.json", matrix)
    _write_json(REPORTS_ROOT / "visvarupa_ontology_crosswalk.json", crosswalk)
    (REPORTS_ROOT / "visvarupa_reuse_matrix.md").write_text(_markdown_matrix(matrix), encoding="utf-8")
    (REPORTS_ROOT / "visvarupa_ontology_crosswalk.md").write_text(_markdown_crosswalk(crosswalk), encoding="utf-8")
    checkpoint = {
        "version": "visvarupa-reuse-checkpoint-v1",
        "status": "complete",
        "created_at": time.time(),
        "input_fingerprints": {
            "upstream_alias_registries": [
                {"path": pack["alias_registry"], "sha256": pack["alias_registry_sha256"]}
                for pack in inventory["packs"]
            ],
            "upstream_manifests": [
                {"path": pack["manifest"], "sha256": pack["manifest_sha256"]}
                for pack in inventory["packs"]
            ],
            "vedabase_candidates": _sha256(REGISTRY_ROOT / "candidates.jsonl"),
            "vedabase_accepted": _sha256(REGISTRY_ROOT / "accepted.jsonl"),
            "vedabase_ontology": _sha256(ROOT / "ontology.json"),
        },
        "output_fingerprints": {
            "reconciliation": _sha256(RECONCILIATION_PATH),
            "source_inventory": _sha256(REPORTS_ROOT / "visvarupa_source_inventory.json"),
            "reuse_matrix": _sha256(REPORTS_ROOT / "visvarupa_reuse_matrix.json"),
            "ontology_crosswalk": _sha256(REPORTS_ROOT / "visvarupa_ontology_crosswalk.json"),
        },
        "upstream_modified": False,
        "promotion_performed": False,
    }
    _write_json(REPORTS_ROOT / "visvarupa_reuse_checkpoint.json", checkpoint)
    # Keep the registry manifest aware of this immutable, provenance-only
    # artifact without making it a discovery input.
    try:
        from registry_expansion import refresh_registry_manifest
        refresh_registry_manifest({"operation": "visvarupa_audit", "reconciliation": reconciliation})
    except Exception as exc:  # pragma: no cover - audit remains usable if the optional manifest refresh fails
        reconciliation["manifest_refresh_warning"] = str(exc)
        _write_json(REPORTS_ROOT / "visvarupa_entity_reconciliation.json", reconciliation)
    return {"inventory": inventory, "reconciliation": reconciliation,
            "reuse_matrix_entries": len(matrix["entries"]),
            "crosswalk_kinds": len(crosswalk["kinds"]),
            "crosswalk_predicates": len(crosswalk["predicates"]),
            "status": "complete"}


if __name__ == "__main__":
    print(json.dumps(build_artifacts(), ensure_ascii=False, sort_keys=True, indent=2))
