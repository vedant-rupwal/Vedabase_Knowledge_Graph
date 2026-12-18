"""Persistent passage-level entity extraction cache.

The cache is deliberately independent from graph compilation and from the
contextual alias resolver.  A passage is reused only when its content hash and
all extraction dependencies are unchanged.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from registry_expansion import MultiPatternMatcher, REGISTRY_FILES, _file_fingerprint, _iter_jsonl, sha, write_json, write_jsonl


ROOT = Path(__file__).resolve().parent
CACHE_ROOT = ROOT / "cache" / "extraction"
CACHE_PATH = CACHE_ROOT / "entity_mentions.jsonl"
MANIFEST_PATH = CACHE_ROOT / "manifest.json"
RULE_VERSION = "entity-mention-ac-v3-unicode-registry"
MODEL_ID = "deterministic"
PROMPT_VERSION = None


def _dependencies() -> dict:
    return {
        "ontology_sha256": _file_fingerprint(ROOT / "ontology.json"),
        "entity_registry_sha256": _file_fingerprint(REGISTRY_FILES["accepted"]),
        "extraction_rule_version": RULE_VERSION,
        "extraction_model_id": MODEL_ID,
        "extraction_prompt_version": PROMPT_VERSION,
        "matcher_algorithm": "Aho-Corasick",
        "normalization_version": "registry-match-normalization-v3",
    }


def _passage_cache_key(passage: dict, dependencies: dict) -> str:
    payload = {"passage_id": passage["id"], "content_sha256": passage["text_sha256"],
               "dependencies": dependencies}
    return sha(json.dumps(payload, ensure_ascii=False, sort_keys=True))


def _extract_one(passage: dict, matcher: MultiPatternMatcher, aliases: dict[str, list[dict]], pipeline) -> tuple[list[dict], list[dict]]:
    mentions = []
    unresolved = []
    occupied: list[tuple[int, int]] = []
    for match in matcher.finditer(passage["content"]):
        if any(match["start"] < end and match["end"] > start for start, end in occupied):
            continue
        surface = passage["content"][match["start"]:match["end"]]
        candidates = aliases.get(match["normalized"], [])
        start, end = match["start"], match["end"]
        occupied.append((start, end))
        if len(candidates) == 1:
            target = candidates[0]
            mention = {"id": "mention:" + pipeline.sha(passage["id"] + str(start) + target["id"])[:24],
                       "passage_id": passage["id"], "entity_id": target["id"], "surface": surface,
                       "normalized": pipeline.normalize_surface(surface), "span": [start, end],
                       "resolution": "deterministic_alias", "section_type": passage["section_type"],
                       "status": "resolved"}
            mentions.append(mention)
        else:
            unresolved_record = {"id": "mention:" + pipeline.sha(passage["id"] + str(start) + surface)[:24],
                                 "passage_id": passage["id"], "surface": surface,
                                 "normalized": pipeline.normalize_surface(surface), "span": [start, end],
                                 "candidate_entity_ids": [x["id"] for x in candidates],
                                 "resolution": "ambiguous_alias", "status": "unresolved"}
            unresolved.append(unresolved_record)
            mentions.append(unresolved_record)
    return mentions, unresolved


def _digest(records: list[dict]) -> str:
    return sha("".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
                         for row in sorted(records, key=lambda row: row["passage_id"])))


def load_cached_outputs() -> tuple[list[dict], list[dict], list[dict]]:
    """Load cached mention outputs after ``run`` has verified dependencies."""
    import pipeline

    records = list(_iter_jsonl(CACHE_PATH))
    expected = len(list(_iter_jsonl(ROOT / "corpus" / "passages.jsonl")))
    if len(records) != expected:
        raise RuntimeError(f"Extraction cache incomplete: {len(records)} of {expected} passages")
    entities, _ = pipeline.seed_entities()
    resolved_path = ROOT / "graph" / "review" / "disambiguated_mentions.jsonl"
    remaining_path = ROOT / "graph" / "review" / "remaining_unresolved_mentions.jsonl"
    resolved = {row["id"]: row for row in _iter_jsonl(resolved_path)}
    remaining = {row["id"]: row for row in _iter_jsonl(remaining_path)}
    mentions = []
    unresolved = []
    for record in records:
        for mention in record.get("mentions", []):
            replacement = resolved.get(mention.get("id")) or remaining.get(mention.get("id")) or mention
            mentions.append(replacement)
            if replacement.get("status") != "resolved":
                unresolved.append(replacement)
    return entities, mentions, unresolved


def run(passages: list[dict] | None = None, force: bool = False, clean_compare: bool = False) -> dict:
    import pipeline

    started = time.perf_counter()
    if passages is None:
        passages = list(_iter_jsonl(ROOT / "corpus" / "passages.jsonl"))
    dependencies = _dependencies()
    cached = {row["passage_id"]: row for row in _iter_jsonl(CACHE_PATH)}
    entities, aliases = pipeline.seed_entities()
    matcher = MultiPatternMatcher([(normalized, normalized) for normalized in aliases])
    records = []
    reused = 0
    reprocessed = 0
    for passage in passages:
        key = _passage_cache_key(passage, dependencies)
        previous = cached.get(passage["id"])
        if (not force and previous and previous.get("cache_key") == key and
                previous.get("content_sha256") == passage.get("text_sha256") and
                previous.get("dependencies") == dependencies):
            records.append(previous)
            reused += 1
            continue
        mentions, unresolved = _extract_one(passage, matcher, aliases, pipeline)
        records.append({"id": "extraction:" + sha(passage["id"])[:24], "passage_id": passage["id"],
                        "content_sha256": passage["text_sha256"], "cache_key": key,
                        "dependencies": dependencies, "mentions": mentions, "unresolved": unresolved,
                        "extraction_status": "complete"})
        reprocessed += 1
    write_jsonl(CACHE_PATH, records)
    mentions = [mention for record in records for mention in record.get("mentions", [])]
    unresolved = [mention for record in records for mention in record.get("unresolved", [])]
    manifest = {"cache_version": "passage-extraction-cache-v1", "dependencies": dependencies,
                "passage_count": len(passages), "cache_record_count": len(records),
                "mentions": len(mentions), "unresolved_mentions": len(unresolved),
                "reused_passages": reused, "reprocessed_passages": reprocessed,
                "cache_output_sha256": _file_fingerprint(CACHE_PATH),
                "completed_at": time.time()}
    write_json(MANIFEST_PATH, manifest)
    result = {**manifest, "runtime_seconds": round(time.perf_counter() - started, 3),
              "status": "incremental_extraction_complete"}
    if clean_compare:
        clean_records = []
        for passage in passages:
            mention_rows, unresolved_rows = _extract_one(passage, matcher, aliases, pipeline)
            clean_records.append({"passage_id": passage["id"], "mentions": mention_rows,
                                  "unresolved": unresolved_rows})
        clean_digest = _digest(clean_records)
        cached_digest = _digest([{"passage_id": row["passage_id"], "mentions": row.get("mentions", []),
                                  "unresolved": row.get("unresolved", [])} for row in records])
        result["clean_compare"] = {"clean_digest": clean_digest, "cached_digest": cached_digest,
                                    "equivalent": clean_digest == cached_digest,
                                    "clean_passages": len(clean_records)}
    prior_report_path = ROOT / "reports" / "incremental_extraction.json"
    if prior_report_path.exists():
        try:
            prior_report = json.loads(prior_report_path.read_text(encoding="utf-8"))
            if prior_report.get("benchmark"):
                result["benchmark"] = prior_report["benchmark"]
        except (OSError, json.JSONDecodeError):
            pass
    write_json(prior_report_path, result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--clean-compare", action="store_true")
    args = parser.parse_args()
    print(json.dumps(run(force=args.force, clean_compare=args.clean_compare), ensure_ascii=True))
