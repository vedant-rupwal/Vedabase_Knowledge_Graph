# Storage optimization baseline

Baseline captured 2026-12-18 before lifecycle changes. The audit is
read-only; no source, graph, registry, ChatGPT, or cache artifact was removed.

## Repository footprint

The working tree contains 14,119 files and 7,745,514,173 bytes (7.22 GiB).
The `.git` object store contributes 3,009,477,304 bytes (2.80 GiB), leaving
approximately 4.42 GiB of active working-tree artifacts.

| Area | Files | Bytes | Classification |
|---|---:|---:|---|
| `cache/` | 6,222 | 1,788,769,490 | Rebuildable caches and validation indexes |
| `graph/` | 91 | 1,500,792,181 | Current graph plus rollback/staging artifacts |
| `registry/` | 35 | 912,744,811 | Extracted knowledge, evidence, and review inputs |
| `corpus/` | 5 | 286,193,271 | Canonical source and Chroma-derived text |
| `data/` | 184 | 158,080,222 | ChatGPT readings and batch provenance |
| `reports/` | 124 | 58,135,525 | Reports and audit artifacts |

The largest non-Git files are `cache/passage_overlap_audit.sqlite`
(433,954,816 bytes), `cache/in_agent_semantic/task_ledger.jsonl`
(249,786,973), `cache/extraction/entity_mentions.jsonl` (202,251,833),
`corpus/passages.jsonl` (189,298,185), `graph/assertions.jsonl`
(167,038,089), and `registry/evidence.jsonl` (155,399,916).

## Duplication findings

The content-hash audit grouped files by size and SHA-256 before hashing. It
hashed 7,325 same-size candidates and found 17 exact duplicate groups across
39 files, with 196,803,194 bytes theoretically reclaimable if one copy is
retained. The largest intentional duplicates are the current versus rollback
in-agent entity/relationship/event files and
`registry/candidates.jsonl` versus `registry/normalized_candidates.jsonl`.
These are not deleted automatically because downstream consumers and review
lineage still reference both paths.

## Graph and source state

`reports/graph_validation.json` is the authoritative current validation gate:
125,550 passages, 125,720 entities, and 255,782 accepted assertions checked;
zero failures. `graph/publication.json` points to
`build-655eaddeeb1c6fed`. The older
`reports/current_semantic_snapshot.json` still describes a 77,701-passage
milestone and must not be used as the current storage baseline until refreshed.

The source cache contains 3,008 metadata/page pairs. 2,955 page hashes match
direct Vedabase passage records; 53 catalog/index pages have no direct passage
record and remain protected from raw-page purge. Lossless gzip compression is
implemented and can remove only the verified uncompressed copy while retaining
the source hash, URL, timestamp, and compressed bytes.

## Historical and temporary artifacts

There is one rollback snapshot under `graph/.previous/` and one abandoned
staging directory under `graph/.staging/` (approximately 267.9 MiB, older than
the configured 24-hour threshold). Staging cleanup is explicit and process
guarded; the first cleanup run is dry-run only.

Historical ingestion timings retained in the project show a 177.002-second
cold extraction versus 19.559 seconds incremental, 9.05x reuse, and a
566.842-second clean/incremental graph comparison. These are historical
performance evidence, not a substitute for the new storage-manager audit.
