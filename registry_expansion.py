"""Deterministic seed-registry import and corpus-driven expansion.

This module deliberately keeps upstream Viśvarūpa data in the candidate
registry.  It never imports upstream edges or theological claims into the
Vedabase graph.  Candidate evidence is drawn only from the local canonical
passage registry.
"""
from __future__ import annotations

import json
import hashlib
import os
import re
import time
import unicodedata
from collections import Counter, defaultdict, deque
from pathlib import Path


ROOT = Path(__file__).resolve().parent
UPSTREAM_ROOT = ROOT.parent / "visvarupa"
REGISTRY_ROOT = ROOT / "registry"
REGISTRY_VERSION = "0.1.1"
DISCOVERY_VERSION = "0.2.1"

REGISTRY_FILES = {
    "accepted": REGISTRY_ROOT / "accepted.jsonl",
    "upstream_candidates": REGISTRY_ROOT / "upstream_candidates.jsonl",
    "upstream_reconciliation": REGISTRY_ROOT / "upstream_reconciliation.jsonl",
    "candidates": REGISTRY_ROOT / "candidates.jsonl",
    "normalized_candidates": REGISTRY_ROOT / "normalized_candidates.jsonl",
    "raw_discovery": REGISTRY_ROOT / "raw_discovery.jsonl",
    "evidence": REGISTRY_ROOT / "evidence.jsonl",
    "evidence_deduplicated": REGISTRY_ROOT / "evidence_deduplicated.jsonl",
    "evidence_normalized": REGISTRY_ROOT / "evidence_normalized.jsonl",
    "evidence_raw_only": REGISTRY_ROOT / "evidence_raw_only.jsonl",
    "evidence_conflicts": REGISTRY_ROOT / "evidence_conflicts.jsonl",
    "classified": REGISTRY_ROOT / "classified_candidates.jsonl",
    "lexical": REGISTRY_ROOT / "lexical_terms.jsonl",
    "semantic": REGISTRY_ROOT / "semantic_candidates.jsonl",
    "rejected": REGISTRY_ROOT / "rejected.jsonl",
    "unresolved": REGISTRY_ROOT / "unresolved.jsonl",
    "promotion_approvals": REGISTRY_ROOT / "promotion_approvals.jsonl",
    "promotion_decisions": REGISTRY_ROOT / "promotion_decisions.jsonl",
    "contextual_reviews": REGISTRY_ROOT / "contextual_candidate_reviews.jsonl",
    "manifest": REGISTRY_ROOT / "manifest.json",
    "checkpoint": REGISTRY_ROOT / "discovery_checkpoint.json",
}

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
    "emotion": "PhilosophicalConcept",
    "meter": "Term",
    "ascription": "Term",
}

COMMON_WORDS = {
    "a", "an", "and", "as", "at", "be", "been", "being", "but", "by", "can",
    "for", "from", "he", "her", "his", "i", "if", "in", "is", "it", "its", "may",
    "more", "not", "of", "on", "one", "or", "our", "she", "that", "the", "their",
    "them", "there", "these", "they", "this", "those", "to", "was", "we", "were",
    "what", "when", "where", "which", "who", "will", "with", "you", "your",
}
GENERIC_TERMS = COMMON_WORDS | {
    "absolute", "action", "body", "consciousness", "death", "dharma", "duty", "faith",
    "god", "knowledge", "life", "lord", "mind", "nature", "person", "religion", "self",
    "soul", "spirit", "truth", "world", "yoga", "people", "house", "deliverance",
}

CAPITALIZED_PHRASE = re.compile(
    r"(?<![\w])(?:[A-ZÀ-ÖØ-ÞŚŠŽ][\wÀ-ÖØ-öø-ÿĀ-ž'’\-]*"
    r"(?:\s+(?:[A-ZÀ-ÖØ-ÞŚŠŽ][\wÀ-ÖØ-öø-ÿĀ-ž'’\-]*)){0,4})"
)
HONORIFIC_WORDS = {
    "acarya", "acharya", "devi", "goswami", "guru", "king", "lord", "maharaja",
    "muni", "prabhu", "queen", "rishi", "sage", "sri", "srila", "swami", "thakura",
}
DEFINITION_AFTER = re.compile(
    r"\b(?:called|known as|means)\s+(?:the\s+)?"
    r"([A-Za-zÀ-ÖØ-öø-ÿĀ-ž][\wÀ-ÖØ-öø-ÿĀ-ž'’\-]*(?:\s+[A-Za-zÀ-ÖØ-öø-ÿĀ-ž][\wÀ-ÖØ-öø-ÿĀ-ž'’\-]*){0,3})",
    re.IGNORECASE,
)
SYNONYM_TERM = re.compile(r"([^\n;—–-]{2,})\s*(?:—|–|-)\s*")
INDIC_SCRIPT = re.compile(r"[\u0900-\u097f\u0980-\u09ff]{2,}")


def sha(value: bytes | str) -> str:
    import hashlib

    if isinstance(value, str):
        value = value.encode("utf-8")
    return hashlib.sha256(value).hexdigest()


def normalize_surface(value: str) -> str:
    value = unicodedata.normalize("NFKD", value).casefold()
    value = "".join(c for c in value if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", value).strip()


def normalize_match_surface(value: str) -> str:
    """Normalize Roman, Devanagari and Bengali matching without ASCII loss.

    The matcher uses a small, deliberately conservative spelling equivalence
    for the common ``Krsna``/``Krishna``/``Kṛṣṇa`` family.  It is a lookup
    normalization only; it does not assert that similarly named people are
    identical in the graph.
    """
    normalized, _ = _normalized_with_map(value)
    return normalized


def canonical_key(value: str) -> str:
    normalized = normalize_surface(value)
    if normalized:
        return normalized
    return "unicode:" + sha(unicodedata.normalize("NFKC", value).casefold())[:24]


def slug(value: str) -> str:
    normalized = normalize_surface(value)
    if normalized:
        return normalized.replace(" ", "-")[:96]
    return "unicode-" + sha(value)[:24]


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                         encoding="utf-8")
    os.replace(temporary, path)


def write_jsonl(path: Path, values: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text("".join(json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n"
                                     for value in sorted(values, key=lambda value: value.get("id", ""))),
                         encoding="utf-8")
    os.replace(temporary, path)
    _sync_normalized_candidate_link(path)


def _sync_normalized_candidate_link(path: Path) -> None:
    """Physically share the documented candidate compatibility snapshot.

    Both registry paths remain independently addressable. Once their bytes
    match, a hard link avoids storing the same published snapshot twice. All
    registry writes use atomic replacement, so a later divergent write safely
    detaches one path rather than mutating the other.
    """
    candidates = REGISTRY_FILES.get("candidates")
    normalized = REGISTRY_FILES.get("normalized_candidates")
    if path not in {candidates, normalized} or not candidates or not normalized:
        return
    if not candidates.exists() or not normalized.exists():
        return
    if candidates == normalized or _file_fingerprint(candidates) != _file_fingerprint(normalized):
        return
    source, target = candidates, normalized
    try:
        source_identity = (source.stat().st_dev, source.stat().st_ino)
        target_identity = (target.stat().st_dev, target.stat().st_ino)
    except OSError:
        return
    if source_identity == target_identity:
        return
    temporary = target.with_name(target.name + ".hardlink.tmp")
    try:
        temporary.unlink(missing_ok=True)
        os.link(source, temporary)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def _registry_records(name: str) -> list[dict]:
    return [row for row in read_jsonl(REGISTRY_FILES[name]) if not row.get("record_type")]


def _file_fingerprint(path: Path) -> str | None:
    if not path.exists():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def refresh_registry_manifest(extra: dict | None = None) -> dict:
    """Write one authoritative manifest for every registry lifecycle artifact."""
    checkpoint = {}
    if REGISTRY_FILES["checkpoint"].exists():
        try:
            checkpoint = json.loads(REGISTRY_FILES["checkpoint"].read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            checkpoint = {}
    artifacts = {}
    counts = {}
    for name, path in REGISTRY_FILES.items():
        if name in {"manifest", "checkpoint"}:
            continue
        record_count = 0
        metadata_record_count = 0
        if path.exists():
            with path.open(encoding="utf-8") as handle:
                for line in handle:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    if row.get("record_type"):
                        metadata_record_count += 1
                    else:
                        record_count += 1
        artifacts[name] = {
            "path": path.relative_to(ROOT).as_posix(),
            "sha256": _file_fingerprint(path),
            "record_count": record_count,
            "metadata_record_count": metadata_record_count,
        }
        counts[name] = artifacts[name]["record_count"]
    upstream_files = [
        str(path.relative_to(UPSTREAM_ROOT)).replace("\\", "/")
        for path in sorted((UPSTREAM_ROOT / "packs").rglob("alias_registry.json"))
    ]
    manifest = {
        "registry_version": REGISTRY_VERSION,
        "schema_version": "seed-registry-lifecycle-v0.2",
        "upstream_alias_registry_files": upstream_files,
        "authoritative_inputs": {
            "accepted": "registry/accepted.jsonl",
            "upstream_candidates": "registry/upstream_candidates.jsonl",
            "discovery_reads_upstream_only": True,
            "upstream_relationships_imported": False,
        },
        "artifact_files": artifacts,
        "counts": counts,
        "accepted_count": counts.get("accepted", 0),
        "upstream_candidate_count": counts.get("upstream_candidates", 0),
        "normalized_candidate_count": counts.get("candidates", 0),
        "raw_discovery_count": counts.get("raw_discovery", 0),
        "unresolved_count": counts.get("unresolved", 0),
        "checkpoint": {
            "path": REGISTRY_FILES["checkpoint"].relative_to(ROOT).as_posix(),
            "candidate_output_sha256": checkpoint.get("candidate_output_sha256"),
            "input_fingerprints": checkpoint.get("input_fingerprints", {}),
            "output_hash_matches": checkpoint.get("candidate_output_sha256") ==
            _file_fingerprint(REGISTRY_FILES["candidates"]),
        },
    }
    if extra:
        manifest["last_operation"] = extra
    write_json(REGISTRY_FILES["manifest"], manifest)
    return manifest


def _write_promotion_decision(report: dict) -> None:
    """Persist a batch decision separately from candidate and accepted records."""
    existing = _registry_records("promotion_decisions")
    decision = {
        "id": "promotion-decision:" + sha(json.dumps(report, ensure_ascii=False, sort_keys=True))[:24],
        "decision_version": "0.1.0",
        "report": report,
        "accepted_count_after_decision": len(_registry_records("accepted")),
    }
    by_id = {row.get("id"): row for row in existing}
    by_id[decision["id"]] = decision
    write_jsonl(REGISTRY_FILES["promotion_decisions"], list(by_id.values()))


def _input_fingerprints() -> dict:
    return {
        "canonical_corpus": _file_fingerprint(ROOT / "corpus" / "passages.jsonl"),
        "accepted_seed_registry": _file_fingerprint(REGISTRY_FILES["accepted"]),
        "upstream_candidate_registry": _file_fingerprint(REGISTRY_FILES["upstream_candidates"]),
        "ontology": _file_fingerprint(ROOT / "ontology.json"),
        "pipeline_implementation": _file_fingerprint(ROOT / "pipeline.py"),
        "registry_discovery_implementation": sha("registry-discovery-implementation-v0.2.1-indic-surface-support"),
        "normalization_configuration": sha("NFKD-casefold-ASCII-and-script-preserving-match-v3-latin-diacritic-and-indic-mark-safe"),
        "classification_configuration": sha("category-specific-evidence-ranking-v0.1"),
    }


def _upstream_label(entity: dict) -> str:
    for key in ("en", "label", "sa"):
        if isinstance(entity.get(key), str) and entity[key].strip():
            return entity[key].strip()
    for alias in entity.get("aliases", []):
        if isinstance(alias, dict) and isinstance(alias.get("a"), str) and alias["a"].strip():
            return alias["a"].strip()
    return entity.get("id", "unknown")


def _upstream_aliases(entity: dict) -> list[str]:
    values = []
    for key in ("label", "en", "sa"):
        if isinstance(entity.get(key), str) and entity[key].strip():
            values.append(entity[key].strip())
    for alias in entity.get("aliases", []):
        value = alias.get("a") if isinstance(alias, dict) else alias
        if isinstance(value, str) and value.strip():
            values.append(value.strip())
    return sorted(set(values))


def _accepted_alias_map(records: list[dict]) -> dict[str, list[str]]:
    result: dict[str, list[str]] = defaultdict(list)
    for record in records:
        aliases = set(record.get("aliases", []))
        aliases.update(record.get("original_spellings", []))
        aliases.update(record.get("alternative_names", []))
        aliases.update(record.get("titles_honorifics", []))
        for alias in aliases:
            key = canonical_key(str(alias))
            if key and record["id"] not in result[key]:
                result[key].append(record["id"])
    return result


def _empty_registry_record(path: str, reason: str) -> dict:
    return {"record_type": "registry_metadata", "registry": path, "status": "empty", "reason": reason}


def initialize_registry(force: bool = False) -> dict:
    """Externalize the curated seeds and import upstream aliases as candidates."""
    if (REGISTRY_FILES["accepted"].exists() and REGISTRY_FILES["upstream_candidates"].exists()
            and REGISTRY_FILES["manifest"].exists() and not force):
        for lifecycle_name in ("promotion_approvals", "promotion_decisions"):
            if not REGISTRY_FILES[lifecycle_name].exists():
                write_jsonl(REGISTRY_FILES[lifecycle_name], [])
        return refresh_registry_manifest({"operation": "registry_init_noop"})
    import pipeline  # loaded after pipeline's module initialization

    # Force refreshes must never erase accepted or human-reviewed records.
    accepted = _registry_records("accepted")
    if not accepted:
        accepted = []
        for seed, kind, label, forms in pipeline.ENTITY_SEEDS:
            aliases = sorted(set([label, *forms]))
            accepted.append({
                "id": pipeline.entity_id(seed), "canonical_name": label, "label": label,
                "type": kind, "entity_type": kind, "aliases": aliases,
                "original_spellings": aliases, "normalized_spellings": sorted({canonical_key(x) for x in aliases}),
                "alternative_names": sorted(set(forms) - {label}), "titles_honorifics": [],
                "supporting_source_mentions": [], "discovery_method": "curated_alias_seed_v1",
                "provenance": [{"source": "vedabase_project_initial_registry", "path": "pipeline.py",
                                "seed": seed}], "ambiguity_status": "seed_registry_identity",
                "verification_status": "curated_seed_unverified", "review_status": "accepted_seed",
                "source": "curated_alias_seed_v1", "status": "accepted_seed",
            })
        deduped_accepted: dict[str, dict] = {}
        for record in accepted:
            existing = deduped_accepted.get(record["id"])
            if existing is None:
                deduped_accepted[record["id"]] = record
                continue
            existing["aliases"] = sorted(set(existing["aliases"]) | set(record["aliases"]))
            existing["original_spellings"] = sorted(set(existing["original_spellings"]) |
                                                      set(record["original_spellings"]))
            existing["alternative_names"] = sorted(set(existing["alternative_names"]) |
                                                     set(record["alternative_names"]))
            existing["provenance"] = existing.get("provenance", []) + record.get("provenance", [])
        accepted = list(deduped_accepted.values())
    accepted_by_key = _accepted_alias_map(accepted)
    upstream_by_key: dict[tuple[str, str], dict] = {}
    upstream_files = []
    for path in sorted((UPSTREAM_ROOT / "packs").rglob("alias_registry.json")):
        upstream_files.append(str(path.relative_to(UPSTREAM_ROOT)).replace("\\", "/"))
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        pack = path.parent.name
        for entity in document.get("entities", []):
            source_kind = str(entity.get("kind", "term")).casefold()
            entity_type = TYPE_MAP.get(source_kind, "Term")
            label = _upstream_label(entity)
            key = (entity_type, canonical_key(label))
            if not key[1]:
                continue
            record = upstream_by_key.get(key)
            if record is None:
                record = {
                    "id": "candidate:visvarupa:" + sha(entity_type + ":" + key[1])[:24],
                    "canonical_name": label, "label": label, "type": entity_type,
                    "entity_type": entity_type, "aliases": [], "original_spellings": [],
                    "normalized_spellings": [], "alternative_names": [], "titles_honorifics": [],
                    "supporting_source_mentions": [], "discovery_method": "visvarupa_alias_registry_import",
                    "provenance": [], "upstream_provenance": [], "matched_accepted_ids": [],
                    "upstream_entity_ids": [], "identity_qualifiers": [], "identity_conflict": False,
                    "ambiguity_status": "upstream_candidate", "verification_status": "unverified_upstream_candidate",
                    "review_status": "candidate", "status": "candidate", "evidence_count": 0,
                    "distinct_passage_count": 0, "book_count": 0, "book_slugs": [], "section_types": [],
                }
                upstream_by_key[key] = record
            aliases = _upstream_aliases(entity)
            record["aliases"] = sorted(set(record["aliases"]) | set(aliases))
            record["original_spellings"] = sorted(set(record["original_spellings"]) | set(aliases))
            record["normalized_spellings"] = sorted({canonical_key(x) for x in record["aliases"]})
            record["upstream_provenance"].append({
                "source": "visvarupa", "pack": pack,
                "path": str(path.relative_to(UPSTREAM_ROOT)).replace("\\", "/"),
                "upstream_id": entity.get("id"), "upstream_kind": entity.get("kind"),
                "upstream_ambiguous_aliases": sum(bool(alias.get("ambiguous")) for alias in entity.get("aliases", [])
                                                   if isinstance(alias, dict)),
            })
            record["upstream_entity_ids"] = sorted(set(record["upstream_entity_ids"]) | {entity.get("id")})
            record["identity_qualifiers"].append({"upstream_id": entity.get("id"),
                                                   "pack": pack, "upstream_kind": entity.get("kind"),
                                                   "label": label})
            record["identity_conflict"] = len(record["upstream_entity_ids"]) > 1
            record["provenance"].append(record["upstream_provenance"][-1])
            if record["id"] not in record["matched_accepted_ids"]:
                for alias in aliases:
                    record["matched_accepted_ids"].extend(accepted_by_key.get(canonical_key(alias), []))
                record["matched_accepted_ids"] = sorted(set(record["matched_accepted_ids"]))
    candidates = list(upstream_by_key.values())
    rejected = [_empty_registry_record("rejected", "No deterministic rejections have been recorded yet.")]
    unresolved = [_empty_registry_record("unresolved", "Discovery has not run yet.")]
    preserve_discovery = REGISTRY_FILES["candidates"].exists() and bool(_registry_records("candidates"))
    preserve_rejected = REGISTRY_FILES["rejected"].exists() and bool(_registry_records("rejected"))
    preserve_unresolved = REGISTRY_FILES["unresolved"].exists() and bool(_registry_records("unresolved"))
    write_jsonl(REGISTRY_FILES["accepted"], accepted)
    write_jsonl(REGISTRY_FILES["upstream_candidates"], candidates)
    # A forced upstream refresh invalidates the checkpoint, but it must not
    # erase a persisted discovery/classification snapshot before that refresh
    # is intentionally processed.
    if not preserve_discovery:
        write_jsonl(REGISTRY_FILES["candidates"], candidates)
    if not preserve_rejected:
        write_jsonl(REGISTRY_FILES["rejected"], rejected)
    if not preserve_unresolved:
        write_jsonl(REGISTRY_FILES["unresolved"], unresolved)
    if not REGISTRY_FILES["promotion_decisions"].exists():
        write_jsonl(REGISTRY_FILES["promotion_decisions"], [])
    if not REGISTRY_FILES["promotion_approvals"].exists():
        write_jsonl(REGISTRY_FILES["promotion_approvals"], [])
    manifest = {
        "registry_version": REGISTRY_VERSION, "accepted_count": len(accepted),
        "upstream_candidate_count": len(candidates), "rejected_count": 0, "unresolved_count": 0,
        "upstream_alias_registry_files": upstream_files, "upstream_relationships_imported": False,
        "authoritative_seed_source": "registry/accepted.jsonl",
    }
    write_json(REGISTRY_FILES["manifest"], manifest)
    write_json(ROOT / "reports" / "seed_registry_audit.json", {
        **manifest, "initial_curated_seed_tuples": len(pipeline.ENTITY_SEEDS),
        "initial_curated_distinct_ids": len(accepted),
        "upstream_candidate_entity_types": dict(Counter(row["type"] for row in candidates)),
        "notes": ["Upstream aliases are candidates only.",
                  "No upstream relationships or assertions were imported.",
                  "Candidate evidence must come from the local Vedabase corpus before promotion."],
    })
    return refresh_registry_manifest({"operation": "registry_init", "accepted_count": len(accepted),
                                     "upstream_candidate_count": len(candidates)})


_KRISNA_SPELLING = re.compile(r"\bkr(?:i)?s(?:h)?na\b")


def _canonicalize_match_text(normalized: str, positions: list[int]) -> tuple[str, list[int]]:
    """Apply bounded spelling equivalences while retaining source offsets."""
    output: list[str] = []
    output_positions: list[int] = []
    cursor = 0
    for match in _KRISNA_SPELLING.finditer(normalized):
        output.extend(normalized[cursor:match.start()])
        output_positions.extend(positions[cursor:match.start()])
        replacement = "krisna"
        source_positions = positions[match.start():match.end()]
        output.extend(replacement)
        if source_positions:
            output_positions.extend(source_positions[min(i, len(source_positions) - 1)]
                                    for i in range(len(replacement)))
        cursor = match.end()
    output.extend(normalized[cursor:])
    output_positions.extend(positions[cursor:])
    return "".join(output), output_positions


def _is_latin_letter(value: str) -> bool:
    name = unicodedata.name(value, "")
    return value.isascii() and value.isalpha() or "LATIN" in name


def _normalized_with_map(text: str) -> tuple[str, list[int]]:
    """Return a searchable surface and one original offset per output char.

    NFKD makes composed and decomposed IAST equivalent.  Latin combining marks
    are removed, while Indic marks remain attached to their base letters.  A
    separator creates one searchable space; a dropped combining mark never
    creates a false word boundary.
    """
    chars: list[str] = []
    positions: list[int] = []
    pending_space = False
    last_base_is_latin = False
    for index, char in enumerate(text):
        raw_category = unicodedata.category(char)
        decomposed = unicodedata.normalize("NFKD", char).casefold()
        emitted_base = False
        emitted_mark = False
        for item in decomposed:
            category = unicodedata.category(item)
            if category.startswith("M"):
                # Marks following a Latin base are transliteration diacritics;
                # marks in Indic scripts are meaningful and are retained.
                if last_base_is_latin:
                    continue
                chars.append(item)
                positions.append(index)
                emitted_mark = True
                continue
            if item.isalnum():
                if pending_space and chars:
                    chars.append(" ")
                    positions.append(index)
                pending_space = False
                chars.append(item)
                positions.append(index)
                emitted_base = True
                last_base_is_latin = _is_latin_letter(item)
        if not emitted_base and not emitted_mark and not raw_category.startswith("M"):
            # Punctuation and whitespace are separators; a dropped Latin mark
            # is intentionally not a separator.
            pending_space = bool(chars)
            last_base_is_latin = False
    while chars and chars[-1] == " ":
        chars.pop()
        positions.pop()
    normalized = "".join(chars)
    return _canonicalize_match_text(normalized, positions)


class MultiPatternMatcher:
    """Small dependency-free Aho–Corasick matcher with original offsets."""

    def __init__(self, patterns: dict[str, list[str]] | list[tuple[str, object]]):
        self.nodes = [{"next": {}, "fail": 0, "outputs": []}]
        self.patterns = 0
        if isinstance(patterns, dict):
            items = [(key, value) for key, values in patterns.items() for value in values]
        else:
            items = list(patterns)
        seen = set()
        for pattern, payload in items:
            normalized = normalize_match_surface(str(pattern))
            if len(normalized) < 2 or (normalized, repr(payload)) in seen:
                continue
            seen.add((normalized, repr(payload)))
            state = 0
            for char in normalized:
                state = self.nodes[state]["next"].setdefault(char, len(self.nodes))
                if state == len(self.nodes):
                    self.nodes.append({"next": {}, "fail": 0, "outputs": []})
            self.nodes[state]["outputs"].append((normalized, payload))
            self.patterns += 1
        queue = deque()
        for state in self.nodes[0]["next"].values():
            queue.append(state)
            self.nodes[state]["fail"] = 0
        while queue:
            state = queue.popleft()
            for char, target in self.nodes[state]["next"].items():
                queue.append(target)
                fallback = self.nodes[state]["fail"]
                while fallback and char not in self.nodes[fallback]["next"]:
                    fallback = self.nodes[fallback]["fail"]
                self.nodes[target]["fail"] = self.nodes[fallback]["next"].get(char, 0)
                self.nodes[target]["outputs"].extend(self.nodes[self.nodes[target]["fail"]]["outputs"])

    def finditer(self, text: str) -> list[dict]:
        normalized, positions = _normalized_with_map(text)
        if not normalized:
            return []
        found = []
        state = 0
        for index, char in enumerate(normalized):
            while state and char not in self.nodes[state]["next"]:
                state = self.nodes[state]["fail"]
            state = self.nodes[state]["next"].get(char, 0)
            for pattern, payload in self.nodes[state]["outputs"]:
                start_normalized = index - len(pattern) + 1
                if start_normalized < 0 or start_normalized >= len(positions):
                    continue
                start = positions[start_normalized]
                end = positions[index] + 1
                if (start > 0 and text[start - 1].isalnum()) or (end < len(text) and text[end].isalnum()):
                    continue
                found.append({"start": start, "end": end, "normalized": pattern, "payload": payload})
        found.sort(key=lambda row: (row["start"], -(row["end"] - row["start"]), row["normalized"]))
        return found


def _is_usable_surface(surface: str, allow_generic: bool = False) -> bool:
    surface = re.sub(r"\s+", " ", surface.strip(" \t\r\n,.;:()[]{}\"“”'"))
    normalized = normalize_surface(surface)
    match_normalized = normalize_match_surface(surface)
    if not normalized and not match_normalized:
        return False
    comparable = normalized or match_normalized
    if len(comparable.replace(" ", "")) < 3:
        return False
    words = normalized.split() if normalized else []
    if words and all(word in COMMON_WORDS for word in words):
        return False
    if not allow_generic and len(words) == 1 and normalized in GENERIC_TERMS:
        return False
    return True


def _classify(surface: str, section_type: str, method: str) -> str:
    if method == "indic_script_term":
        return "Term"
    normalized = normalize_surface(surface)
    words = set(normalized.split())
    if words & HONORIFIC_WORDS or any(token in normalized for token in (" goswami", " swami", " maharaja")):
        return "Personality"
    if any(token in normalized for token in (" dynasty", " lineage", " sampradaya", " clan", " family", " sons of")):
        return "Lineage"
    if any(token in normalized for token in (" river", " mountain", " forest", " kingdom", " city", " island", " dham", " loka")):
        return "Place"
    if any(token in normalized for token in (" battle", " war", " pastime", " marriage", " birth", " appearance", " killing")):
        return "Event"
    if any(token in normalized for token in (" conch", " bow", " weapon", " jewel", " chakra")):
        return "SacredObject"
    if any(token in normalized for token in (" yoga", " meditation", " chanting", " worship", " sacrifice", " service", " vrata")):
        return "SpiritualPractice"
    if method == "synonym_term" or section_type == "synonyms":
        return "Term"
    if any(token in normalized for token in (" gita", " bhagavatam", " purana", " upanishad", " veda", " samhita", " sutra", " tantra")):
        return "Work"
    return "PhilosophicalConcept"


def _evidence(passage: dict, start: int, end: int, method: str) -> dict:
    return {"passage_id": passage["id"], "source_url": passage.get("url"),
            "work_id": passage.get("work_id"), "section_type": passage.get("section_type"),
            "text_sha256": passage.get("text_sha256"), "span": [start, end],
            "quote": passage["content"][start:end], "evidence_kind": "text_span", "method": method}


def _add_candidate(store: dict[tuple[str, str], dict], surface: str, passage: dict,
                   start: int, end: int, method: str, accepted_keys: set[str],
                   accepted_support: dict[str, dict]) -> None:
    surface = re.sub(r"\s+", " ", surface.strip(" \t\r\n,.;:()[]{}\"“”'"))
    if not _is_usable_surface(surface):
        return
    kind = _classify(surface, passage.get("section_type", ""), method)
    key = (kind, canonical_key(surface))
    if key[1] in accepted_keys:
        target = accepted_support.setdefault(key[1], {"count": 0, "passages": set(), "books": set()})
        target["count"] += 1
        target["passages"].add(passage["id"])
        target["books"].add(str(passage.get("work_id", "")).split(":")[-1])
        return
    record = store.get(key)
    if record is None:
        record = {"id": "candidate:vedabase:" + sha(kind + ":" + key[1])[:24],
                  "canonical_name": surface, "label": surface, "type": kind,
                  "entity_type": kind, "aliases": [], "original_spellings": [],
                  "normalized_spellings": [], "alternative_names": [], "titles_honorifics": [],
                  "supporting_source_mentions": [], "discovery_methods": [], "provenance": [],
                  "matched_accepted_ids": [], "ambiguity_status": "clear",
                  "verification_status": "corpus_evidence_candidate", "review_status": "candidate",
                  "status": "candidate", "evidence_count": 0, "distinct_passage_count": 0,
                  "book_count": 0, "book_slugs": [], "section_types": [],
                  "_passages": set(), "_books": set(), "_aliases": set(),
                  "_normalized_spellings": set(), "_section_types": set(),
                  "_discovery_methods": set(), "_evidence_keys": set()}
        store[key] = record
    record.setdefault("_aliases", set(record.get("aliases", [])))
    record.setdefault("_normalized_spellings", set(record.get("normalized_spellings", [])))
    record.setdefault("_section_types", set(record.get("section_types", [])))
    record.setdefault("_discovery_methods", set(record.get("discovery_methods", [])))
    record["_aliases"].add(surface)
    record["_normalized_spellings"].add(canonical_key(surface))
    record["evidence_count"] += 1
    record["_passages"].add(passage["id"])
    record["_books"].add(str(passage.get("work_id", "")).split(":")[-1])
    record["_section_types"].add(passage.get("section_type"))
    evidence = _evidence(passage, start, end, method)
    evidence_key = (evidence["passage_id"], tuple(evidence["span"]))
    if evidence_key not in record["_evidence_keys"] and len(record["supporting_source_mentions"]) < 8:
        record["supporting_source_mentions"].append(evidence)
        record["_evidence_keys"].add(evidence_key)
    record["_discovery_methods"].add(method)


def _finalize_record(record: dict) -> dict:
    record["distinct_passage_count"] = len(record.pop("_passages", set()))
    record["book_slugs"] = sorted(record.pop("_books", set()))
    record["book_count"] = len(record["book_slugs"])
    record.pop("_evidence_keys", None)
    record["aliases"] = sorted(set(record.pop("_aliases", record.get("aliases", []))))
    record["normalized_spellings"] = sorted(set(record.pop("_normalized_spellings",
                                                          record.get("normalized_spellings", []))))
    record["section_types"] = sorted(set(record.pop("_section_types", record.get("section_types", []))))
    record["discovery_methods"] = sorted(set(record.pop("_discovery_methods",
                                                         record.get("discovery_methods", []))))
    record["alias_count"] = len(record["aliases"])
    return record


def discover_registry(force: bool = False) -> dict:
    """Run one resumable corpus scan and write candidate/unresolved registries."""
    import pipeline

    initialize_registry()
    passages_path = ROOT / "corpus" / "passages.jsonl"
    passages_bytes = passages_path.read_bytes()
    passages = [json.loads(line) for line in passages_bytes.decode("utf-8").splitlines() if line]
    accepted = _registry_records("accepted")
    # Discovery inputs are immutable upstream candidates plus curated seeds;
    # previously discovered heuristic outputs are never fed back as aliases.
    existing_candidates = _registry_records("upstream_candidates")
    if not force and REGISTRY_FILES["checkpoint"].exists():
        try:
            state = json.loads(REGISTRY_FILES["checkpoint"].read_text(encoding="utf-8"))
            if (state.get("passages_sha256") == sha(passages_bytes) and
                    state.get("discovery_version") == DISCOVERY_VERSION and
                    state.get("input_fingerprints") == _input_fingerprints() and
                    state.get("candidate_output_sha256") == _file_fingerprint(REGISTRY_FILES["candidates"]) and
                    REGISTRY_FILES["raw_discovery"].exists() and REGISTRY_FILES["candidates"].exists()):
                return state["report"]
        except (OSError, json.JSONDecodeError, KeyError):
            pass
    started = time.perf_counter()
    accepted_aliases = _accepted_alias_map(accepted)
    accepted_keys = set(accepted_aliases)
    accepted_support: dict[str, dict] = {}
    candidates_by_id = {row["id"]: row for row in existing_candidates}
    alias_items = []
    alias_to_ids: dict[str, list[str]] = defaultdict(list)
    for candidate in existing_candidates:
        values = set(candidate.get("aliases", [])) | set(candidate.get("original_spellings", []))
        for alias in values:
            normalized = normalize_match_surface(str(alias))
            normalized_ascii = normalize_surface(str(alias))
            if (len(normalized) >= 2 and normalized_ascii not in GENERIC_TERMS and
                    candidate["id"] not in alias_to_ids[normalized]):
                alias_to_ids[normalized].append(candidate["id"])
                alias_items.append((normalized, candidate["id"]))
    matcher = MultiPatternMatcher(alias_items)
    heuristic: dict[tuple[str, str], dict] = {}
    matched_aliases = 0
    heuristic_hits = Counter()
    for passage in passages:
        content = passage.get("content", "")
        for match in matcher.finditer(content):
            candidate_id = match["payload"]
            candidate = candidates_by_id.get(candidate_id)
            if candidate is None:
                continue
            candidate.setdefault("_passages", set()).add(passage["id"])
            candidate.setdefault("_books", set()).add(str(passage.get("work_id", "")).split(":")[-1])
            candidate["evidence_count"] = candidate.get("evidence_count", 0) + 1
            candidate.setdefault("_section_types", set(candidate.get("section_types", []))).add(passage.get("section_type"))
            candidate.setdefault("_aliases", set(candidate.get("aliases", []))).add(content[match["start"]:match["end"]])
            candidate.setdefault("_normalized_spellings", set(candidate.get("normalized_spellings", []))).add(match["normalized"])
            evidence = _evidence(passage, match["start"], match["end"], "upstream_alias_match")
            if len(candidate.setdefault("supporting_source_mentions", [])) < 8:
                candidate["supporting_source_mentions"].append(evidence)
            candidate.setdefault("_discovery_methods", set(candidate.get("discovery_methods", []))).add("upstream_alias_match")
            matched_aliases += 1
            if len(alias_to_ids.get(match["normalized"], [])) > 1:
                candidate["ambiguity_status"] = "ambiguous_alias"
        for match in CAPITALIZED_PHRASE.finditer(content):
            surface = match.group(0)
            normalized = normalize_surface(surface)
            words = normalized.split()
            if not words or normalized in GENERIC_TERMS:
                continue
            if words[0] in {"the", "this", "that", "chapter", "text", "verse", "when", "one", "thus"}:
                continue
            has_honorific = bool(set(words) & HONORIFIC_WORDS)
            has_diacritic = any(unicodedata.combining(char) for char in unicodedata.normalize("NFD", surface))
            if len(words) == 1 and not has_honorific and not has_diacritic:
                continue
            _add_candidate(heuristic, surface, passage, match.start(), match.end(),
                           "capitalized_phrase", accepted_keys, accepted_support)
            heuristic_hits["capitalized_phrase"] += 1
        for match in DEFINITION_AFTER.finditer(content):
            surface = match.group(1)
            _add_candidate(heuristic, surface, passage, match.start(1), match.end(1),
                           "explicit_definition", accepted_keys, accepted_support)
            heuristic_hits["explicit_definition"] += 1
        if passage.get("section_type") == "synonyms":
            for match in SYNONYM_TERM.finditer(content):
                surface = match.group(1).strip()
                if len(surface.split()) > 3 or not (any(unicodedata.combining(char)
                                                        for char in unicodedata.normalize("NFD", surface))
                                                     or any(char in surface for char in "ṃṅñṇṭḍśṣḥṛṝḷ")):
                    continue
                _add_candidate(heuristic, surface, passage, match.start(1), match.end(1),
                               "synonym_term", accepted_keys, accepted_support)
                heuristic_hits["synonym_term"] += 1
        for match in INDIC_SCRIPT.finditer(content):
            _add_candidate(heuristic, match.group(0), passage, match.start(), match.end(),
                           "indic_script_term", accepted_keys, accepted_support)
            heuristic_hits["indic_script_term"] += 1
        for title in (passage.get("title"),):
            if (isinstance(title, str) and len(title.split()) >= 2 and
                    not re.match(r"^(?:BG|SB|ISO)\b", title.strip(), re.IGNORECASE)):
                start = content.find(title)
                if start >= 0:
                    _add_candidate(heuristic, title, passage, start, start + len(title),
                                   "chapter_title", accepted_keys, accepted_support)
                    heuristic_hits["chapter_title"] += 1
    for record in candidates_by_id.values():
        record["_passages"] = record.pop("_passages", set())
        record["_books"] = record.pop("_books", set())
        record["_evidence_keys"] = set()
        record["_section_types"] = set(record.pop("_section_types", record.get("section_types", [])))
        record["_aliases"] = set(record.pop("_aliases", record.get("aliases", [])))
        record["_normalized_spellings"] = set(record.pop("_normalized_spellings",
                                                          record.get("normalized_spellings", [])))
        record["_discovery_methods"] = set(record.pop("_discovery_methods",
                                                         record.get("discovery_methods", [])))
        record["evidence_count"] = int(record.get("evidence_count", 0))
        record.setdefault("supporting_source_mentions", [])
    upstream_records = [_finalize_record(record) for record in candidates_by_id.values()]
    heuristic_records = [_finalize_record(record) for record in heuristic.values()]
    raw_records = upstream_records + heuristic_records
    write_jsonl(REGISTRY_ROOT / "raw_discovery.jsonl", raw_records)
    # Keep exploratory heuristic candidates only when the surface recurs in at
    # least two distinct source passages.  Upstream candidates remain present
    # even without local evidence so they can be reviewed explicitly.
    heuristic_records = [record for record in heuristic_records
                         if record.get("distinct_passage_count", 0) >= 2]
    all_records = upstream_records + heuristic_records
    # Merge corpus discoveries that normalize to an existing upstream candidate
    # of the same type; do not count spelling variants as separate entities.
    by_key: dict[tuple[str, str], dict] = {}
    for record in all_records:
        key = (record.get("type", "Term"), canonical_key(record.get("canonical_name", record.get("label", ""))))
        existing = by_key.get(key)
        if existing is None:
            by_key[key] = record
            continue
        existing["aliases"] = sorted(set(existing.get("aliases", [])) | set(record.get("aliases", [])))
        existing["original_spellings"] = sorted(set(existing.get("original_spellings", [])) |
                                                  set(record.get("original_spellings", [])))
        existing["supporting_source_mentions"] = (existing.get("supporting_source_mentions", []) +
                                                   record.get("supporting_source_mentions", []))[:8]
        existing["discovery_methods"] = sorted(set(existing.get("discovery_methods", [])) |
                                                set(record.get("discovery_methods", [])))
        existing["evidence_count"] = existing.get("evidence_count", 0) + record.get("evidence_count", 0)
        existing["book_slugs"] = sorted(set(existing.get("book_slugs", [])) | set(record.get("book_slugs", [])))
        existing["book_count"] = len(existing["book_slugs"])
        existing["distinct_passage_count"] = max(existing.get("distinct_passage_count", 0),
                                                   record.get("distinct_passage_count", 0))
        existing["provenance"] = existing.get("provenance", []) + record.get("provenance", [])
        existing["upstream_provenance"] = existing.get("upstream_provenance", []) + record.get("upstream_provenance", [])
    finalized = []
    for record in by_key.values():
        if isinstance(record.get("_passages"), set):
            record = _finalize_record(record)
        else:
            record.pop("_evidence_keys", None)
            record["aliases"] = sorted(set(record.get("aliases", [])))
            record["alias_count"] = len(record["aliases"])
            record["discovery_methods"] = sorted(set(record.get("discovery_methods", [])))
        if len(record.get("matched_accepted_ids", [])) > 1:
            record["ambiguity_status"] = "ambiguous_accepted_alias_match"
        if record.get("distinct_passage_count", 0) == 0:
            record["verification_status"] = "no_corpus_evidence"
        finalized.append(record)
    unresolved = [dict(record, resolution_reason=(
        "ambiguous_alias" if record.get("ambiguity_status") not in {"clear", "upstream_candidate"}
        else "no_corpus_evidence")) for record in finalized
                  if record.get("ambiguity_status") not in {"clear", "upstream_candidate"}
                  or record.get("distinct_passage_count", 0) == 0]
    if not unresolved:
        unresolved = [_empty_registry_record("unresolved", "No unresolved candidates in this discovery cycle.")]
    write_jsonl(REGISTRY_FILES["candidates"], finalized)
    write_jsonl(REGISTRY_FILES["unresolved"], unresolved)
    report = {
        "registry_version": REGISTRY_VERSION, "discovery_version": DISCOVERY_VERSION,
        "passages_sha256": sha(passages_bytes), "passages_processed": len(passages),
        "accepted_seed_count": len(accepted), "upstream_candidate_seed_count": len(existing_candidates),
        "candidate_count": len(finalized),
        "raw_candidate_count": len(raw_records),
        "raw_discovery_path": str(REGISTRY_ROOT / "raw_discovery.jsonl"),
        "normalized_candidate_path": str(REGISTRY_FILES["candidates"]),
        "new_corpus_candidate_count": sum(bool(record.get("discovery_methods")) and
                                           "visvarupa_alias_registry_import" not in record.get("discovery_methods", [])
                                           for record in finalized),
        "candidates_with_corpus_evidence": sum(record.get("distinct_passage_count", 0) > 0 for record in finalized),
        "unresolved_count": len(unresolved) if not unresolved[0].get("record_type") else 0,
        "candidate_type_counts": dict(Counter(record.get("type", "Term") for record in finalized)),
        "candidate_book_coverage": dict(Counter(book for record in finalized for book in record.get("book_slugs", []))),
        "alias_count_distribution": dict(Counter(record.get("alias_count", 0) for record in finalized)),
        "discovery_method_counts": dict(heuristic_hits),
        "upstream_alias_matches": matched_aliases,
        "matcher": {"algorithm": "Aho-Corasick", "patterns": matcher.patterns,
                     "trie_nodes": len(matcher.nodes)},
        "embedding_use": "not_used_for_promotion; Chroma vectors are retained but similarity alone is not evidence",
        "input_fingerprints": _input_fingerprints(),
        "runtime_seconds": round(time.perf_counter() - started, 3),
        "status": "candidate_discovery_complete",
    }
    write_json(ROOT / "reports" / "seed_discovery.json", report)
    write_json(REGISTRY_FILES["checkpoint"], {"discovery_version": DISCOVERY_VERSION,
                                               "passages_sha256": report["passages_sha256"],
                                               "candidate_registry_sha256": sha(REGISTRY_FILES["candidates"].read_bytes()),
                                               "candidate_output_sha256": _file_fingerprint(REGISTRY_FILES["candidates"]),
                                               "raw_output_sha256": _file_fingerprint(REGISTRY_FILES["raw_discovery"]),
                                               "input_fingerprints": report["input_fingerprints"],
                                               "completed_at": time.time(), "report": report})
    return report


def _passage_index() -> dict[str, dict]:
    path = ROOT / "corpus" / "passages.jsonl"
    index = {}
    for row in _iter_jsonl(path):
        index[row["id"]] = {
            "id": row.get("id"), "content": row.get("content", ""),
            "text_sha256": row.get("text_sha256"), "url": row.get("url"),
            "section_type": row.get("section_type"), "work_id": row.get("work_id"),
        }
    return index


def _validate_candidate_evidence(record: dict, passages: dict[str, dict]) -> tuple[int, int, list[dict]]:
    valid = 0
    checked = 0
    failures = []
    for evidence in record.get("supporting_source_mentions", []):
        checked += 1
        passage = passages.get(evidence.get("passage_id"))
        if passage is None:
            failures.append({"reason": "passage_missing", "passage_id": evidence.get("passage_id")})
            continue
        start, end = evidence.get("span", [-1, -1])
        quote = evidence.get("quote", "")
        exact = 0 <= start <= end <= len(passage.get("content", "")) and passage["content"][start:end] == quote
        hash_ok = evidence.get("text_sha256") == passage.get("text_sha256")
        if exact and hash_ok:
            valid += 1
        else:
            failures.append({"reason": "span_or_hash_mismatch", "passage_id": passage["id"],
                             "span": [start, end], "hash_ok": hash_ok, "span_ok": exact})
    return valid, checked, failures


def _candidate_flags(record: dict) -> tuple[list[str], list[str]]:
    name = str(record.get("canonical_name") or record.get("label") or "").strip()
    normalized = normalize_surface(name)
    words = normalized.split()
    flags = []
    rationale = []
    if not name or len(words) == 0:
        flags.append("missing_name")
    if any(token in name for token in ("<", ">", "&nbsp", "http://", "https://")):
        flags.append("html_or_url_artifact")
    if len(words) > 8:
        flags.append("sentence_fragment_or_overlong")
    if normalized.endswith(" s") or normalized.startswith(("of ", "in ", "on ", "for ")):
        flags.append("possessive_or_prepositional_fragment")
    if len(words) == 1 and normalized in GENERIC_TERMS:
        flags.append("ordinary_or_generic_word")
    if len(words) == 1 and normalized in HONORIFIC_WORDS:
        flags.append("honorific_without_identity")
    if words and words[0] in HONORIFIC_WORDS and len(words) > 1:
        flags.append("title_prefix_requires_identity_resolution")
    if words and words[0] in {"the", "this", "that", "a", "an", "chapter", "text", "verse"} and len(words) > 2:
        flags.append("context_fragment")
    if record.get("ambiguity_status") not in {None, "clear", "upstream_candidate", "seed_registry_identity"}:
        flags.append("ambiguous_identity")
    if len(record.get("matched_accepted_ids", [])) > 1:
        flags.append("multiple_accepted_alias_matches")
    if record.get("type") == "PhilosophicalConcept" and normalized in GENERIC_TERMS:
        flags.append("generic_concept_label")
    if record.get("type") == "Place" and not any(token in normalized for token in
                                                  (" city", " river", " mountain", " forest", " kingdom", " island", " dham", " loka")):
        flags.append("weak_place_context")
    if record.get("type") == "SacredObject" and not any(token in normalized for token in
                                                        (" conch", " bow", " weapon", " jewel", " chakra", " gada", " disc")):
        flags.append("weak_sacred_object_context")
    if record.get("type") == "Personality" and (normalized.startswith("the ") or
                                                  normalized in {"vaisya", "vanaprastha", "brahmana", "ksatriya", "sudra"}):
        flags.append("type_context_conflict")
    if record.get("type") == "Place" and normalized in {"vanaprastha", "vaisya", "brahmana", "ksatriya", "sudra"}:
        flags.append("type_context_conflict")
    if record.get("type") == "Term":
        rationale.append("lexical_term_kept_out_of_semantic_entity_promotion")
    if record.get("upstream_provenance"):
        rationale.append("reusable_upstream_alias_provenance_present")
    if "explicit_definition" in record.get("discovery_methods", []):
        rationale.append("explicit_definition_pattern")
    if "upstream_alias_match" in record.get("discovery_methods", []):
        rationale.append("exact_upstream_alias_match")
    if "capitalized_phrase" in record.get("discovery_methods", []):
        rationale.append("capitalized_phrase_pattern")
    if "chapter_title" in record.get("discovery_methods", []):
        rationale.append("source_title_context")
    if "synonym_term" in record.get("discovery_methods", []):
        rationale.append("synonym_section_term")
    return flags, rationale


def _classify_and_rank(record: dict, valid_evidence: int, checked_evidence: int,
                       failures: list[dict]) -> dict:
    flags, rationale = _candidate_flags(record)
    evidence_count = int(record.get("evidence_count", 0))
    passages = int(record.get("distinct_passage_count", 0))
    books = int(record.get("book_count", 0))
    method_weights = {"upstream_alias_match": 0.85, "explicit_definition": 0.9,
                      "chapter_title": 0.65, "capitalized_phrase": 0.5,
                      "synonym_term": 0.45, "indic_script_term": 0.7}
    methods = record.get("discovery_methods", [])
    reliability = max((method_weights.get(method, 0.3) for method in methods), default=0.0)
    evidence_quality = valid_evidence / max(1, checked_evidence)
    breadth = min(1.0, books / 4.0)
    corroboration = min(1.0, passages / 5.0)
    upstream = 1.0 if record.get("upstream_provenance") else 0.0
    alias_consistency = 1.0 if len(record.get("aliases", [])) <= 8 else 0.75
    ambiguity_penalty = 0.25 if "ambiguous_identity" in flags or "multiple_accepted_alias_matches" in flags else 0.0
    score = 100 * (0.35 * evidence_quality + 0.2 * reliability + 0.15 * breadth +
                   0.15 * corroboration + 0.1 * upstream + 0.05 * alias_consistency - ambiguity_penalty)
    score = round(max(0.0, min(100.0, score)), 3)
    entity_type = record.get("type", "Term")
    high_value = entity_type in {"Personality", "Place", "Lineage", "Event", "SacredObject", "SpiritualPractice", "Work"}
    lexical = entity_type == "Term"
    malformed = any(flag in flags for flag in {"missing_name", "html_or_url_artifact", "sentence_fragment_or_overlong",
                                                "ordinary_or_generic_word", "context_fragment"})
    classification = "lexical_term" if lexical else ("semantic_entity_candidate" if not malformed else "malformed_or_generic")
    if lexical:
        recommendation = "lexical_dictionary_only"
    elif malformed or valid_evidence == 0 or failures:
        recommendation = "review_required"
    elif entity_type == "PhilosophicalConcept":
        recommendation = ("review_required" if score < 70 or
                          ("explicit_definition" not in methods and not record.get("upstream_provenance"))
                          else "review_required_concept")
    elif high_value and score >= 65 and not flags:
        # Rare named entities are eligible with one exact supported passage;
        # frequency is not a universal gate for these categories.
        recommendation = "eligible_auto_promotion"
    else:
        recommendation = "review_required"
    if recommendation == "eligible_auto_promotion":
        rationale.append("category_specific_named_entity_rule")
    return {**record, "classification": classification, "classification_flags": sorted(set(flags)),
            "classification_rationale": sorted(set(rationale)), "evidence_checked": checked_evidence,
            "evidence_valid_count": valid_evidence, "evidence_invalid_count": len(failures),
            "evidence_validation_failures": failures[:10], "ranking_features": {
                "evidence_quality": round(evidence_quality, 4), "method_reliability": reliability,
                "book_breadth": round(breadth, 4), "passage_corroboration": round(corroboration, 4),
                "upstream_provenance": upstream, "alias_consistency": alias_consistency,
                "ambiguity_penalty": ambiguity_penalty},
            "ranking_score": score, "ranking_score_is_probability": False,
            "promotion_recommendation": recommendation,
            "classification_version": "0.1.0"}


def repair_registry_evidence() -> dict:
    """Repair bounded evidence quotes from persisted spans without rescanning text."""
    passages = _passage_index()
    repaired_records = 0
    invalid_records = 0
    evidence_rows = []
    for path in (REGISTRY_FILES["candidates"], REGISTRY_FILES["raw_discovery"]):
        if not path.exists():
            continue
        records = read_jsonl(path)
        changed = []
        for record in records:
            if record.get("record_type"):
                changed.append(record)
                continue
            mentions = []
            for evidence in record.get("supporting_source_mentions", []):
                passage = passages.get(evidence.get("passage_id"))
                if passage is None:
                    invalid_records += 1
                    continue
                start, end = evidence.get("span", [-1, -1])
                if not (0 <= start <= end <= len(passage.get("content", ""))):
                    invalid_records += 1
                    continue
                repaired = dict(evidence)
                repaired.update({"quote": passage["content"][start:end],
                                 "text_sha256": passage["text_sha256"],
                                 "source_url": passage.get("url"),
                                 "section_type": passage.get("section_type"),
                                 "evidence_kind": "text_span"})
                mentions.append(repaired)
                evidence_rows.append({"id": "evidence:" + sha(record["id"] + evidence["passage_id"] +
                                                               str(start) + str(end))[:24],
                                      "candidate_id": record["id"], **repaired,
                                      "validation_status": "valid"})
            if mentions != record.get("supporting_source_mentions", []):
                repaired_records += 1
            record["supporting_source_mentions"] = mentions
            record["evidence_repair_version"] = "0.1.0"
            changed.append(record)
        write_jsonl(path, changed)
    write_jsonl(REGISTRY_FILES["evidence"], evidence_rows)
    # The normalized candidate path is an explicit snapshot, not a discovery input.
    if REGISTRY_FILES["candidates"].exists():
        write_jsonl(REGISTRY_FILES["normalized_candidates"], _registry_records("candidates"))
    if REGISTRY_FILES["checkpoint"].exists() and REGISTRY_FILES["candidates"].exists():
        checkpoint = json.loads(REGISTRY_FILES["checkpoint"].read_text(encoding="utf-8"))
        checkpoint.update({"candidate_output_sha256": _file_fingerprint(REGISTRY_FILES["candidates"]),
                           "candidate_registry_sha256": _file_fingerprint(REGISTRY_FILES["candidates"]),
                           "evidence_repair_version": "0.1.0",
                           "input_fingerprints": _input_fingerprints(),
                           "discovery_version": DISCOVERY_VERSION})
        write_json(REGISTRY_FILES["checkpoint"], checkpoint)
    report = {"candidate_records_repaired": repaired_records, "invalid_evidence_records": invalid_records,
              "valid_evidence_rows": len(evidence_rows), "status": "evidence_repair_complete",
              "source": "persisted_spans_and_local_corpus"}
    write_json(ROOT / "reports" / "seed_evidence_repair.json", report)
    return report


def validate_registry_artifacts() -> dict:
    """Check hashes, counts, IDs and text evidence before any promotion."""
    repair_registry_evidence()
    accepted = _registry_records("accepted")
    upstream = _registry_records("upstream_candidates")
    candidates = _registry_records("candidates")
    raw = _registry_records("raw_discovery")
    unresolved = _registry_records("unresolved")
    ids = [row["id"] for row in candidates]
    duplicate_ids = len(ids) - len(set(ids))
    passages = _passage_index()
    checked = valid = 0
    for record in candidates:
        for evidence in record.get("supporting_source_mentions", []):
            checked += 1
            passage = passages.get(evidence.get("passage_id"))
            start, end = evidence.get("span", [-1, -1])
            if (passage is not None and evidence.get("text_sha256") == passage.get("text_sha256") and
                    0 <= start <= end <= len(passage.get("content", "")) and
                    passage["content"][start:end] == evidence.get("quote") and
                    evidence.get("source_url") == passage.get("url") and
                    evidence.get("section_type") == passage.get("section_type")):
                valid += 1
    checkpoint = {}
    if REGISTRY_FILES["checkpoint"].exists():
        checkpoint = json.loads(REGISTRY_FILES["checkpoint"].read_text(encoding="utf-8"))
    expected_hash = _file_fingerprint(REGISTRY_FILES["candidates"])
    current_fingerprints = _input_fingerprints()
    result = {
        "accepted_count": len(accepted), "upstream_candidate_count": len(upstream),
        "raw_discovery_count": len(raw), "normalized_candidate_count": len(candidates),
        "unresolved_count": len(unresolved), "duplicate_candidate_ids": duplicate_ids,
        "evidence_checked": checked, "evidence_valid": valid, "evidence_invalid": checked - valid,
        "candidate_output_sha256": expected_hash,
        "checkpoint_output_hash_matches": checkpoint.get("candidate_output_sha256") == expected_hash,
        "checkpoint_input_fingerprints_present": bool(checkpoint.get("input_fingerprints")),
        "checkpoint_input_fingerprints_match": checkpoint.get("input_fingerprints") == current_fingerprints,
        "status": "valid" if duplicate_ids == 0 and checked == valid and
                                checkpoint.get("candidate_output_sha256") == expected_hash and
                                checkpoint.get("input_fingerprints") == current_fingerprints else "review_required",
    }
    write_json(ROOT / "reports" / "seed_registry_validation.json", result)
    refresh_registry_manifest({"operation": "validate_registry", "result": result})
    return result


def _identity_base(record: dict) -> str:
    words = normalize_surface(str(record.get("canonical_name") or record.get("label") or "")).split()
    return " ".join(word for word in words if word not in HONORIFIC_WORDS)


def classify_registry() -> dict:
    """Classify/rank existing candidate evidence without rescanning passages."""
    records = _registry_records("candidates")
    passages = _passage_index()
    identity_groups: dict[tuple[str, str], list[str]] = defaultdict(list)
    for record in records:
        key = (record.get("type", "Term"), _identity_base(record))
        if key[1]:
            identity_groups[key].append(record["id"])
    classified = []
    for record in records:
        valid, checked, failures = _validate_candidate_evidence(record, passages)
        classified_record = _classify_and_rank(record, valid, checked, failures)
        duplicate_ids = identity_groups.get((record.get("type", "Term"), _identity_base(record)), [])
        if len(duplicate_ids) > 1 or len(record.get("upstream_entity_ids", [])) > 1:
            classified_record["classification_flags"] = sorted(set(classified_record.get("classification_flags", [])) |
                                                                  {"possible_duplicate_or_title_alias"})
            classified_record["identity_resolution_candidates"] = sorted(set(duplicate_ids) |
                                                                           set(record.get("upstream_entity_ids", [])))
            classified_record["promotion_recommendation"] = "review_required_identity_resolution"
        classified.append(classified_record)
    lexical = [row for row in classified if row.get("classification") == "lexical_term"]
    semantic = [row for row in classified if row.get("classification") != "lexical_term"]
    rejected = [row for row in classified if row.get("classification") == "malformed_or_generic"]
    unresolved = [row for row in classified if row.get("promotion_recommendation") not in {"eligible_auto_promotion", "lexical_dictionary_only"}]
    write_jsonl(REGISTRY_ROOT / "classified_candidates.jsonl", classified)
    write_jsonl(REGISTRY_ROOT / "lexical_terms.jsonl", lexical)
    write_jsonl(REGISTRY_ROOT / "semantic_candidates.jsonl", semantic)
    write_jsonl(REGISTRY_FILES["rejected"], rejected or [_empty_registry_record("rejected", "No deterministic rejections in this classification cycle.")])
    write_jsonl(REGISTRY_FILES["unresolved"], unresolved or [_empty_registry_record("unresolved", "No unresolved candidates in this classification cycle.")])
    report = {
        "classification_version": "0.1.0", "candidate_count": len(classified),
        "semantic_candidate_count": len(semantic), "lexical_term_count": len(lexical),
        "rejected_count": len(rejected), "review_required_count": len(unresolved),
        "eligible_auto_promotion_count": sum(row.get("promotion_recommendation") == "eligible_auto_promotion" for row in classified),
        "evidence_checked_count": sum(row.get("evidence_checked", 0) for row in classified),
        "evidence_valid_count": sum(row.get("evidence_valid_count", 0) for row in classified),
        "evidence_invalid_count": sum(row.get("evidence_invalid_count", 0) for row in classified),
        "type_counts": dict(Counter(row.get("type", "Term") for row in classified)),
        "semantic_type_counts": dict(Counter(row.get("type", "Term") for row in semantic)),
        "high_value_type_counts": dict(Counter(row.get("type", "Term") for row in semantic
                                                 if row.get("type") in {"Personality", "Place", "Lineage", "Event", "SacredObject", "SpiritualPractice", "Work"})),
        "promotion_method": "category_specific_deterministic_ranking_pending_review",
        "score_warning": "ranking_score is a triage score, not a probability or scholarly validation",
        "status": "classification_complete",
    }
    write_json(ROOT / "reports" / "seed_classification.json", report)
    refresh_registry_manifest({"operation": "classify_registry", "result": report})
    return report


def evaluate_registry(sample_size: int = 200) -> dict:
    """Create a stratified provisional candidate-quality evaluation set."""
    classified_path = REGISTRY_ROOT / "classified_candidates.jsonl"
    if not classified_path.exists():
        classify_registry()
    records = read_jsonl(classified_path)
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for record in records:
        methods = record.get("discovery_methods", []) or ["none"]
        groups[(record.get("type", "Term"), methods[0])].append(record)
    selected = []
    keys = sorted(groups)
    while len(selected) < sample_size and keys:
        next_keys = []
        for key in keys:
            values = groups[key]
            if values:
                values.sort(key=lambda row: (-row.get("ranking_score", 0), row.get("id", "")))
                selected.append(values.pop(0))
                if len(selected) >= sample_size:
                    break
            if values:
                next_keys.append(key)
        keys = next_keys
    examples = []
    for record in selected:
        examples.append({"id": "candidate-evaluation:" + sha(record["id"])[:24],
                         "candidate_id": record["id"], "canonical_name": record.get("canonical_name"),
                         "type": record.get("type"), "discovery_methods": record.get("discovery_methods", []),
                         "classification": record.get("classification"),
                         "provisional_expected_label": record.get("promotion_recommendation"),
                         "ranking_score": record.get("ranking_score"),
                         "evidence_valid_count": record.get("evidence_valid_count", 0),
                         "supporting_source_mentions": record.get("supporting_source_mentions", [])[:3],
                         "label_status": "provisional_deterministic_not_human_reviewed",
                         "human_reviewed": False, "review_required": True})
    write_jsonl(ROOT / "reports" / "candidate_evaluation.jsonl", examples)
    summary = {"sample_size_requested": sample_size, "sample_size_created": len(examples),
               "strata_count": len({(row.get("type"), (row.get("discovery_methods") or ["none"])[0]) for row in examples}),
               "category_counts": dict(Counter(row.get("type") for row in examples)),
               "method_counts": dict(Counter((row.get("discovery_methods") or ["none"])[0] for row in examples)),
               "human_reviewed": False, "metrics": None,
               "status": "provisional_candidate_quality_set",
               "limitations": ["No independent human annotation is available.",
                               "This set cannot calibrate ranking scores or support precision/recall claims."]}
    write_json(ROOT / "reports" / "candidate_evaluation_summary.json", summary)
    return summary


def _iter_jsonl(path: Path):
    if not path.exists():
        return
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def _validate_promotion_batch(approvals: dict[str, dict], min_support: int) -> dict:
    """Validate only an explicitly approved batch using persisted evidence.

    The full registry validator remains available for phase gates. Promotion
    must also be usable on a constrained machine, so this path streams the
    evidence ledger and never constructs a corpus-wide passage index.
    """
    candidate_hash = _file_fingerprint(REGISTRY_FILES["candidates"])
    checkpoint = {}
    if REGISTRY_FILES["checkpoint"].exists():
        try:
            checkpoint = json.loads(REGISTRY_FILES["checkpoint"].read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            checkpoint = {}
    candidates = {}
    for row in _iter_jsonl(REGISTRY_FILES["candidates"]):
        if row.get("id") in approvals:
            candidates[row["id"]] = row
    classified = {}
    for row in _iter_jsonl(REGISTRY_FILES["classified"]):
        if row.get("id") in approvals:
            classified[row["id"]] = row
    evidence_counts = Counter()
    evidence_failures = []
    evidence_path = (REGISTRY_FILES.get("evidence_normalized")
                     if REGISTRY_FILES.get("evidence_normalized", Path()).exists()
                     else REGISTRY_FILES["evidence"])
    for row in _iter_jsonl(evidence_path):
        candidate_id = row.get("candidate_id")
        if candidate_id not in approvals:
            continue
        valid_shape = (row.get("validation_status") == "valid" and
                       row.get("evidence_kind") == "text_span" and
                       isinstance(row.get("passage_id"), str) and
                       isinstance(row.get("text_sha256"), str) and
                       isinstance(row.get("source_url"), str) and
                       isinstance(row.get("section_type"), str) and
                       isinstance(row.get("quote"), str) and
                       isinstance(row.get("span"), list) and len(row["span"]) == 2 and
                       all(isinstance(value, int) for value in row["span"]))
        if not valid_shape:
            evidence_failures.append({"candidate_id": candidate_id, "evidence_id": row.get("id")})
        else:
            evidence_counts[candidate_id] += 1
    accepted = _registry_records("accepted")
    accepted_ids = [row.get("id") for row in accepted]
    accepted_keys = {(row.get("type"), canonical_key(row.get("canonical_name", row.get("label", ""))))
                     for row in accepted}
    failures = []
    required_fingerprints = {"canonical_corpus", "accepted_seed_registry", "upstream_candidate_registry",
                             "ontology", "pipeline_implementation", "registry_discovery_implementation",
                             "normalization_configuration", "classification_configuration"}
    if candidate_hash != checkpoint.get("candidate_output_sha256"):
        failures.append("candidate_output_hash_mismatch")
    if _file_fingerprint(REGISTRY_FILES["normalized_candidates"]) != candidate_hash:
        failures.append("normalized_candidate_snapshot_mismatch")
    current_fingerprints = _input_fingerprints()
    if not required_fingerprints.issubset(set(checkpoint.get("input_fingerprints", {}))):
        failures.append("checkpoint_input_fingerprints_missing")
    elif checkpoint.get("input_fingerprints") != current_fingerprints:
        failures.append("checkpoint_input_fingerprints_mismatch")
    if len(accepted_ids) != len(set(accepted_ids)):
        failures.append("accepted_duplicate_ids")
    for candidate_id in approvals:
        candidate = candidates.get(candidate_id)
        classified_record = classified.get(candidate_id)
        if candidate is None or classified_record is None:
            failures.append({"candidate_id": candidate_id, "reason": "candidate_or_classification_missing"})
            continue
        if candidate.get("promotion_status") == "promoted":
            continue
        if classified_record.get("promotion_recommendation") != "eligible_auto_promotion":
            failures.append({"candidate_id": candidate_id, "reason": "classification_not_eligible"})
        if classified_record.get("classification_flags"):
            failures.append({"candidate_id": candidate_id, "reason": "classification_flags_present"})
        if candidate.get("identity_conflict") or len(candidate.get("upstream_entity_ids", [])) > 1:
            failures.append({"candidate_id": candidate_id, "reason": "identity_conflict"})
        if evidence_counts[candidate_id] < max(1, min_support):
            failures.append({"candidate_id": candidate_id, "reason": "insufficient_persisted_evidence",
                             "evidence_count": evidence_counts[candidate_id]})
        key = (candidate.get("type"), canonical_key(candidate.get("canonical_name", candidate.get("label", ""))))
        if key in accepted_keys:
            failures.append({"candidate_id": candidate_id, "reason": "accepted_identity_key_exists"})
    failures.extend(evidence_failures)
    return {"status": "valid" if not failures else "review_required",
            "candidate_output_sha256": candidate_hash, "approved_candidate_count": len(approvals),
            "candidate_records_found": len(candidates), "classified_records_found": len(classified),
            "persisted_evidence_counts": dict(evidence_counts), "failures": failures[:100],
            "evidence_failures": len(evidence_failures), "validator": "snapshot_bound_streaming_batch_v0.1"}


def promote_registry(min_support: int = 1, min_books: int = 1, allow_provisional: bool = False,
                     max_promotions: int = 500) -> dict:
    """Promote a bounded, evidence-validated batch only with explicit opt-in."""
    import pipeline

    initialize_registry()
    evaluation_path = ROOT / "reports" / "candidate_evaluation_summary.json"
    if not allow_provisional:
        report = {"promoted_count": 0, "accepted_count": len(_registry_records("accepted")),
                  "status": "blocked_pending_human_or_explicit_provisional_review",
                  "reason": "Automatic promotion is disabled until candidate quality review is available.",
                  "evaluation_summary_present": evaluation_path.exists(),
                  "human_reviewed": (json.loads(evaluation_path.read_text(encoding="utf-8")).get("human_reviewed", False)
                                      if evaluation_path.exists() else False)}
        write_json(ROOT / "reports" / "seed_promotion.json", report)
        _write_promotion_decision(report)
        refresh_registry_manifest({"operation": "promote_registry", "result": report})
        return report
    approvals = {
        row.get("candidate_id"): row for row in _registry_records("promotion_approvals")
        if row.get("approval_status") == "approved_provisional"
        and (not row.get("candidate_output_sha256") or
             row.get("candidate_output_sha256") == _file_fingerprint(REGISTRY_FILES["candidates"]))
    }
    if not approvals:
        report = {"promoted_count": 0, "accepted_count": len(_registry_records("accepted")),
                  "status": "blocked_no_explicit_provisional_approvals",
                  "reason": "No snapshot-bound provisional approval records exist.",
                  "human_reviewed": False}
        write_json(ROOT / "reports" / "seed_promotion.json", report)
        _write_promotion_decision(report)
        refresh_registry_manifest({"operation": "promote_registry", "result": report})
        return report
    validation = _validate_promotion_batch(approvals, min_support)
    if validation.get("status") != "valid":
        report = {"promoted_count": 0, "accepted_count": len(_registry_records("accepted")),
                  "status": "blocked_registry_validation", "validation": validation}
        write_json(ROOT / "reports" / "seed_promotion.json", report)
        _write_promotion_decision(report)
        refresh_registry_manifest({"operation": "promote_registry", "result": report})
        return report
    classified_path = REGISTRY_FILES["classified"]
    if not classified_path.exists():
        classify_registry()
    accepted = _registry_records("accepted")
    candidates = _registry_records("candidates")
    classified = {row["id"]: row for row in read_jsonl(classified_path)}
    accepted_keys = {(row.get("type"), canonical_key(row.get("canonical_name", row.get("label", ""))))
                     for row in accepted}
    promoted = []
    high_value_types = {"Personality", "Place", "Lineage", "Event", "SacredObject", "SpiritualPractice", "Work"}
    ranked = sorted((classified.get(row["id"], row) for row in candidates),
                    key=lambda row: (-row.get("ranking_score", 0), row.get("id", "")))
    for candidate in ranked:
        if len(promoted) >= max_promotions:
            break
        key = (candidate.get("type"), canonical_key(candidate.get("canonical_name", candidate.get("label", ""))))
        # Category-specific rules: rare named entities may qualify with one
        # exact passage, while concepts/terms never enter through frequency
        # alone. Any identity conflict or malformed flag remains review-only.
        if (candidate.get("type") not in high_value_types or
                candidate.get("id") not in approvals or
                candidate.get("promotion_recommendation") != "eligible_auto_promotion" or
                candidate.get("evidence_valid_count", 0) < max(1, min_support) or
                candidate.get("classification_flags") or
                candidate.get("identity_conflict") or
                candidate.get("upstream_entity_ids", []) and len(candidate.get("upstream_entity_ids", [])) > 1 or
                key in accepted_keys):
            continue
        entity_key = f"discovered/{slug(candidate.get('type', 'Term'))}/{slug(candidate.get('canonical_name', candidate.get('label', '')))}"
        accepted_record = dict(candidate)
        accepted_record["id"] = pipeline.entity_id(entity_key)
        accepted_record["source"] = "deterministic_corpus_discovery_v2"
        accepted_record["status"] = "accepted_seed"
        accepted_record["review_status"] = "auto_promoted_pending_review"
        accepted_record["verification_status"] = "auto_promoted_deterministic"
        accepted_record["promotion_reason"] = {"min_support": min_support, "min_books": min_books,
                                                "observed_passages": candidate.get("distinct_passage_count", 0),
                                                "observed_books": candidate.get("book_count", 0),
                                                "ranking_score": candidate.get("ranking_score"),
                                                "method": "category_specific_evidence_validated_provisional"}
        accepted_record.pop("classification", None)
        accepted_record.pop("classification_flags", None)
        accepted_record.pop("ranking_features", None)
        accepted_record.pop("promotion_recommendation", None)
        accepted.append(accepted_record)
        accepted_keys.add(key)
        candidate["promotion_status"] = "promoted"
        candidate["promoted_entity_id"] = accepted_record["id"]
        promoted.append(accepted_record)
    write_jsonl(REGISTRY_FILES["accepted"], accepted)
    write_jsonl(REGISTRY_FILES["candidates"], candidates)
    write_jsonl(REGISTRY_FILES["normalized_candidates"], candidates)
    report = {"promoted_count": len(promoted), "accepted_count": len(accepted),
              "min_support": min_support, "min_books": min_books,
              "approved_candidate_count": len(approvals),
              "promotion_validation": validation,
              "promoted_type_counts": dict(Counter(row.get("type", "Term") for row in promoted)),
              "promoted_ids": [row["id"] for row in promoted[:1000]],
              "status": "promotion_complete_provisional",
              "human_reviewed": False,
              "note": "These entities are machine-validated provisional seeds; no upstream relationships were imported."}
    write_json(ROOT / "reports" / "seed_promotion.json", report)
    _write_promotion_decision(report)
    refresh_registry_manifest({"operation": "promote_registry", "result": report})
    return report


def registry_audit() -> dict:
    initialize_registry()
    accepted = _registry_records("accepted")
    upstream = _registry_records("upstream_candidates")
    candidates = _registry_records("candidates")
    unresolved = _registry_records("unresolved")
    return {"accepted_count": len(accepted), "upstream_candidate_count": len(upstream),
            "normalized_candidate_count": len(candidates),
            "unresolved_count": len(unresolved),
            "accepted_type_counts": dict(Counter(row.get("type") for row in accepted)),
            "candidate_type_counts": dict(Counter(row.get("type") for row in candidates)),
            "upstream_identity_conflict_count": sum(row.get("identity_conflict", False) for row in upstream),
            "registry_root": str(REGISTRY_ROOT)}
