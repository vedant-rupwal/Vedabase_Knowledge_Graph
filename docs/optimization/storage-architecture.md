# Storage architecture

The project uses a layered storage model:

```text
source URL + raw hash
        -> extracted source archive (compressed canonical sections + metadata)
        -> canonical passage registry (one stable passage ID per provenance)
        -> entity/evidence/review ledgers
        -> validated graph generation + one rollback snapshot
```

Canonical content remains provenance-aware: identical text at different source
locations is stored once only at the byte-payload layer, while each passage
identity, URL, anchor, section type, and source reference remains distinct.
Entities and aliases are referenced by stable IDs. Assertions reference
passages/evidence rather than embedding repeated text. Candidate, review, and
accepted layers remain separate.

The overlap audit is provenance-aware. `passage_deduplication.py` writes
`registry/passage_aliases.jsonl` only for exact records whose source kind, URL,
work/edition, locator, section type, source order and text/raw hashes all
match. Incremental extraction can reuse the canonical extraction for those
aliases while remapping mention IDs to the alias passage. Cross-source mirrors,
quoted text and records with different locators remain distinct and are never
silently merged.

SQLite is used for derived indexed validation/deduplication views where it
improves lookup and bounded-memory processing. JSONL remains the portable
interchange layer during migration so existing consumers continue to work.
The migration will not make an opaque database a prerequisite for rebuilding
the accepted graph.

The normalized migration candidate (`normalized_store.py`) was tested against
the live snapshot. It reconstructed every passage, entity, assertion,
provenance and mention row with zero digest or foreign-key failures and
deduplicated 125,761 passages to 121,571 unique text payloads. Its measured
1.048 GiB size and 173-second build / 77-second verification cost outweighed
the current benefit, so the candidate was released after parity verification;
its reports and reproducible builder remain.

The storage manager provides the lifecycle boundary: audit, verify, preview,
archive-backed raw-payload purge, snapshot/staging pruning, and post-operation
verification. It never performs semantic promotion. Raw HTML/gzip payloads may
be removed only after `source_archive.py verify` passes; source metadata and
raw-page hashes remain.

Large rebuildable indexes are not treated as source data. Once their current
report is complete and hash-bound, they may be removed explicitly with
`storage_manager.py cleanup --execute --remove-rebuildable-indexes`; the report
and the command that rebuilds the index remain. The current passage-overlap
index was handled this way, reclaiming 434,593,685 bytes without changing the
corpus or graph.

Graph publication creates the rollback snapshot before replacing the current
files. It now hard-links each existing file into that snapshot when the local
filesystem permits, with a byte-for-byte copy fallback. The subsequent atomic
replacement detaches the new current path, so rollback data remains immutable
without paying for a second physical copy of unchanged artifacts.
When a staged artifact is byte-identical to the currently published artifact,
publication removes only the temporary staged copy and reports the artifact as
reused; it does not rewrite the current file or change its modification time.

Exact generated copies are handled separately by the guarded
`storage_manager.py deduplicate --execute` command. It hard-links only
content-verified duplicates under `graph/` and `reports/`, plus the two
documented byte-equivalent registry compatibility paths, two explicitly
allowlisted immutable recovery/result cache pairs, and the duplicate Batch 13
provenance-report pair. These paths are listed in `storage_manager.py` rather
than enabling broad cache or external-batch deduplication.
Every logical path is preserved and atomic replacement writers safely detach
from a hard link. The command does not modify the corpus, source archive, or
any registry/cache file outside that explicit allowlist; the physical-byte
reclamation and remaining out-of-scope groups are recorded in
`reports/storage_deduplication.json`.
