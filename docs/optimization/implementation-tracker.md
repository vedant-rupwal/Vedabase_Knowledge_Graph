# Storage and ingestion optimization tracker

## Current verified checkpoint - 2026-12-19

The latest source/archive lifecycle checkpoint is complete for acquired pages:
3,598 archived pages and 70,227 sections verify cleanly; 40 raw HTML files were
purged after the archive and graph gates, reclaiming 3,422,462 bytes. The
validated graph snapshot `build-640f6a02ccd2db79` contains 127,874 passages,
128,044 entities and 260,435 assertions. The source queue is 3,597 completed /
22,628 pending / 0 failed. The catalog has 7,958 artifacts and 27 dependencies;
restoration verification passes. Source-coverage completion and qualified
semantic adjudication remain open.

Status is evidence-based and intentionally separate from the older semantic
graph tracker.

| Phase | Status | Current evidence | Next bounded batch |
|---|---|---|---|
| 0. Audit and baseline | Complete for current snapshot | `reports/storage_audit.json`, `docs/optimization/storage-baseline.md`; current live graph and source counts recorded | Refresh only after material state changes |
| 1. Snapshot/cache reclamation | Complete for acquired cache | Archive gate, raw-page purge, one rollback snapshot and stale staging cleanup are verified; graph publication now hard-links rollback files when possible and falls back to verified copies | Retain policy; no routine rescans |
| 2. Logical deduplication | Evaluated, compatibility retained; source-aware aliases added | `normalized_store.py` built a relational candidate with exact row-digest parity and 121,571 unique passage texts, but its 1.048 GiB footprint provided no measured storage benefit; it was released through guarded cleanup. The current audit retains 17 content-duplicate groups across 44 logical paths, with 16 groups hard-linked and zero physical reclaimable bytes. `passage_deduplication.py` classifies 4,226 exact groups, creates 25 deterministic aliases in 16 same-source/same-locator groups, and preserves the remaining 4,210 groups as provenance-visible records. | Keep JSONL authoritative; use `registry/passage_aliases.jsonl` to avoid reprocessing proven same-location duplicates without changing corpus IDs |
| 3. Incremental ingestion | Implemented | Passage/extraction hashes, task/result ledgers, indexed importer, dependency catalog and critical storage gate. Incremental extraction now reuses deterministic source-identity aliases while remapping mention IDs/evidence to the alias passage; a focused test proves one canonical extraction can serve an alias without collapsing provenance. | Measure alias-reuse rate during the next normal extraction run; do not force a full rescan solely to populate the new counter |
| 4. ChatGPT lifecycle | Complete for reconciled bundles | Immutable receipts plus 76 verified gzip archive bundles; all 76 redundant working manifest/reading copies were removed after verification, reclaiming 121,863,294 bytes | Keep archive/receipt verification in routine audits |
| 5. Source storage | Complete for acquired cache; automatic lifecycle implemented | Extracted archive covers 3,598 pages/70,227 sections; raw HTML/gzip remains removed; archive-only fetch replay tested. Normal publication archives and verifies newly acquired pages before guarded raw purge. | Keep archive/verification receipts in routine publication audits |
| 6. Graph publication | Retention, reuse and isolated clean comparison verified | Latest incremental publication reused 16 byte-identical artifacts, hard-linked all 23 rollback files and retained one validated snapshot. `reports/graph_clean_compare.json` validates equivalent artifacts in an unpublished staging directory and removes that stage without changing the published snapshot. | Keep reuse and clean-stage removal counters in routine publication reports |
| 7. Validation | Complete for current release gate | Latest graph, source archive, catalog and budget verification pass; graph validates 127,874 passages and 260,435 assertions with 0 failures. | Re-run on publication changes |
| 8. Repository management | Guard and migration manifest implemented; migration remains approval-dependent | `python storage_manager.py repo-check --write-manifest` records all 7,463 tracked paths, including 7,328 generated/local files (2,957,881,881 present bytes), 3,848 missing working-tree paths and 21 oversized tracked files without mutating Git | Owner-approved migration of pre-existing generated Git history is still required; never rewrite history automatically |
| 9. Automated management | Complete initial utility set | Audit, verify, cleanup, guarded rebuildable-index removal, source archive, catalog, budget, append-only receipts and read-only restoration verification are checkpointed | Add only measured lifecycle needs |
| 10. Acceptance testing | Complete for this lifecycle batch | Archive/corpus hashes, catalog equivalence and 28 focused storage/archive/pipeline tests recorded. Latest graph publication measured 3,385.99 MB peak build RSS and 1,893.54 MB staged-validation RSS with zero failures; isolated clean comparison was equivalent in 807.897 s and left the published snapshot unchanged. | Expand semantic acceptance separately |
