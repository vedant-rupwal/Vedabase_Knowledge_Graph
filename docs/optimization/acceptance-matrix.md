# Storage optimization acceptance matrix

## Phase 5 semantic extraction entry gate - 2026-12-22

The current frozen source checkpoint is 218,625 passages in the authoritative
SQLite source store. The following Phase 5 architecture gates have been
verified without rebuilding the graph:

| Requirement | Status | Evidence |
|---|---|---|
| Restoration testing | Passed | `reports/phase5_phase4_acceptance.json` invokes the read-only restoration verifier; source replay, rollback snapshot, ChatGPT archive and catalog all pass. |
| Ordered row reconstruction parity | Passed | Canonical and SQLite projections both contain 218,625 rows with identical ordered digest `b66cece7…`. |
| Cache metadata exceptions | Passed | 21 missing raw-cache payload metadata entries all have archive replay; archive manifest has no missing payloads and raw HTML remains 0 bytes. |
| Semantic artifact integrity | Passed | 34 semantic JSONL artifacts parse without malformed rows or source-hash mismatches; historical outputs remain candidate-only. |
| ChatGPT 6-43 reconciliation | Passed | 38 batches / 18,777 readings, zero duplicate task IDs, missing passages, hash mismatches or candidate-only violations. |
| Indexed task persistence | Complete | `cache/semantic_phase5/semantic_phase5.sqlite3` has transactional source inputs, tasks, results, evidence and external-result tables. |
| Benchmark acceptance | Passed | 100/500/1,000 bounded batches, exact evidence checks, memory/disk/validation telemetry and repeated-task reuse are in `reports/phase5_architecture_benchmark.json`. |
| Architecture gate | Passed | `reports/phase5_architecture_acceptance.json` records all checks, including rate-limit control, retry/recovery, candidate-only isolation and no graph compilation. |
| Full-corpus semantic extraction | Not started | Deliberately blocked on qualified provider-quality/adjudication acceptance; no graph compilation was run. |

## Current verified state - 2026-12-19

The current source/archive lifecycle gate is complete for all acquired pages:
3,598 archive records cover 70,227 sections, archive verification passed, raw
HTML and HTML.GZ counts are zero after a guarded 3,422,462-byte purge, and
archive-only source replay/restoration verification passed. The current
validated graph has 127,874 passages, 128,044 entities and 260,435 assertions
in snapshot `build-640f6a02ccd2db79`; the source queue remains open at 3,597
completed / 22,628 pending / 0 failed pages. Current catalog state is 7,958
artifacts and 27 dependencies with zero changed or missing artifacts.

| Requirement | Status | Evidence |
|---|---|---|
| Baseline disk and Git sizes | Complete for initial audit | `docs/optimization/storage-baseline.md`, `reports/storage_audit.json` |
| Exact duplicate file audit | Complete for current snapshot | `reports/storage_audit.json` finds 17 groups across 44 logical paths; 16 graph/report/registry/derived-cache groups are content-verified hard links, with 0 remaining physical reclaimable bytes. Historical cleanup receipts document the earlier 197,873,021-byte physical reclamation; every logical path remains present. |
| Source-aware passage duplicate policy | Complete for current corpus without destructive merge | `reports/passage_deduplication.json` classifies 4,226 exact-text groups; 16 groups (25 records) meet the full source/locator/hash identity rule and receive deterministic aliases. 4,210 groups remain preserved as cross-source, cross-location or distinct-locator records; corpus and graph are unchanged. |
| Snapshot retention policy | Implemented | `config/storage_policy.json`, publication hook, `storage_manager.py` |
| Dry-run cleanup | Implemented | `python storage_manager.py cleanup` |
| Explicit cleanup execution | Implemented with integrity gate | `python storage_manager.py cleanup --execute` |
| Extracted source archive and raw-page lifecycle | Complete for acquired cache | `data/source_archive/`, `reports/source_archive_verification.json`; 3,598 pages/70,227 sections verified, raw/extracted payload duplicate telemetry is recorded, raw HTML/gzip removed, and archive-only replay tested |
| Automatic archive-before-purge on normal publication | Implemented | `pipeline.py` builds/reuses and verifies the extracted archive after graph validation, then invokes the existing raw-hash/integrity-gated purge; deferred cleanup is recorded without invalidating a published graph. Clean-build comparison is non-mutating. |
| Abandoned staging protection | Implemented as explicit age-gated action | `--remove-staging`, active lock, 24-hour policy |
| Normalized authoritative storage | Evaluated, no cutover | `normalized_store.py` produced and verified exact row-digest parity (0 failures); the 1,048,518,656-byte candidate was released because it increased active storage without a measured benefit; JSONL remains authoritative |
| ChatGPT lifecycle receipts/archive | Complete for reconciled bundles | 38 immutable receipts cover 18,777 rows; 76 deterministic gzip bundles pass source-hash/row-count verification; the 76 redundant working manifest/reading copies were removed only after archive verification (121,863,294 bytes reclaimed) |
| Incremental dependency index | Complete for current index | SQLite catalog indexes 7,958 stable artifacts and 27 explicit dependencies, including normalized-store parity inputs, source-aware passage aliases, passage-validation and ChatGPT archive dependencies; verification reports zero changes |
| Storage budget enforcement | Complete for current policy | `reports/storage_budget.json` measures active bytes/free disk; crawl, direct ingest and result import block at the critical threshold |
| Repository-size prevention check | Implemented read-only | `python storage_manager.py repo-check --write-manifest`; `reports/repository_guard.json` and `reports/repository_migration_manifest.jsonl` cover all tracked paths, generated artifacts, missing working-tree paths and oversized files without deleting or rewriting Git history |
| Backup/restoration verification | Complete for current retained artifacts | `python storage_manager.py restore-verify` passes current graph integrity, one rollback snapshot (23 files), 3,598-page/70,227-section source replay, 76 ChatGPT bundles and the artifact catalog; no network or source mutation required |
| Before/after acceptance measurements | Complete for this batch | The graph publication receipt records 3,422,462 bytes of raw-page reclamation; the current cleanup receipt confirms zero raw payloads remain. Historical storage audit and cleanup reports retain earlier normalized-candidate/overlap-index measurements; focused tests and validator timings pass |
| Clean-build isolation and equivalence | Complete for prior fixed input | `reports/graph_clean_compare.json` reports `equivalent: true` after an 807.897 s comparison on the prior fixed input; the clean result was validated in `graph/.staging/` and removed. A new clean comparison is not claimed for this post-batch corpus. |
| Validation timing, index reuse and memory telemetry | Complete | `reports/graph_validation.json` records the latest 127,874-passage validation (316.35 s assertion validation, 1,891.41 MB validation peak RSS) and the 3,415.91 MB build peak; all 260,435 assertions passed |

The initiative is incomplete until every pending row has measured evidence and
the mandatory safety requirements remain true.
