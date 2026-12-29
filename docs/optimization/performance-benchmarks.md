# Storage and ingestion performance benchmarks

## Current measured production checkpoint - 2026-12-19

| Operation | Result |
|---|---|
| Bounded acquisition | 62 CC passages + 92 SB passages; 0 failed pages |
| Incremental extraction | 154 new passages reprocessed; 127,720 prior records reused; zero failures |
| Graph publication | 127,874 passages / 128,044 entities / 260,435 assertions; zero validation failures |
| Build memory | 3,415.91 MB peak RSS |
| Staged validation memory | 1,891.41 MB peak RSS |
| Raw-source purge | 40 HTML files; 3,422,462 bytes reclaimed |
| Archive verification | 3,598 pages / 70,227 sections; zero failures |
| Catalog/restoration verification | 7,958 artifacts / 27 dependencies; passed, zero changes or missing artifacts |
| Focused storage/archive/pipeline tests | 28 passed in 44.11 s (latest focused run) |

## Existing measured timings

| Operation | Measured result | Source |
|---|---:|---|
| Incremental extraction cold run | 177.002 s | `reports/incremental_extraction_benchmark.json` |
| Incremental extraction unchanged run | 19.559 s | same report |
| Clean/incremental graph comparison | 807.897 s; equivalent; unpublished clean stage removed | `reports/graph_clean_compare.json` |
| 200-reading importer before refactor | 294.673 s | recovery import report |
| 200-reading importer after shared context | 13.852 s | recovery import report |
| 500-reading validation benchmark (excluding source load) | 4.207 s | `reports/chatgpt_ingestion_benchmark.json` |

## Storage baseline

The 2026-12-18 audit measured 7.22 GiB in the working tree, including 2.80
GiB of Git objects. Cache, graph rollback/staging, and repeated JSONL views are
the largest avoidable categories. The new storage manager records before/after
bytes and verification status for each cleanup run; no improvement is claimed
until that report exists.

## Measurement rules

Separate source loading, validation, materialization, persistence, graph
publication, and test timings. Do not use CPU utilization or process liveness
as a throughput metric. A performance change must preserve source hashes,
candidate-only boundaries, and clean/incremental graph equivalence.

## Current source-publication measurements (2026-12-18)

| Operation | Measured result | Source |
|---|---:|---|
| SB batch 1 cached incremental publication | 547.455 s build/validation; 125,569 passages | progress log and graph validation report |
| SB batch 2 cached incremental publication | 203.297 s indexed validation; 125,614 passages | progress log and graph validation report |
| CC batch cached incremental publication | 181.501 s indexed validation; 125,648 passages | progress log and graph validation report |
| Read-only current graph validation | 802.143 s total; 797.489 s assertion checks; 1.268 s reused-index preparation; 0 failures | `reports/graph_validation.json` |
| Graph validation peak RSS | 89.95 MB peak (42.10 MB before, 55.59 MB after; 13.49 MB delta) | `reports/graph_validation.json` resource telemetry |
| Source-aware duplicate classification | 20.212 s; 125,761 passages; 4,226 exact groups classified; 25 aliases emitted | `reports/passage_deduplication.json` |
| Bounded SB acquisition | 205.19 s; 20 pages; 96 passages; 0 failures | crawl output and `corpus/checkpoint.json` |
| Bounded CC acquisition | 197.87 s; 20 pages; 63 passages; 0 failures | crawl output and `corpus/checkpoint.json` |
| Incremental graph publication | 340.271 s staged validation; 126,401 passages; 126,571 entities; 257,485 assertions; 0 failures | `reports/graph_validation.json` |
| Latest graph build peak RSS | 3,315.77 MB build peak; 1,837.35 MB staged-validation peak | `reports/graph_validation.json` resource telemetry |
| Byte-identical publication reuse | 15 graph artifacts reused; 23 rollback files hard-linked | `reports/graph_validation.json` publication block |

The validator telemetry confirms that the persistent passage index was reused
(`cache/validation/passages.sqlite3`, 125,761 rows). The dominant measured
cost is per-assertion evidence validation; no optimization has weakened those
checks.

An attempted 8,192-entry passage LRU was rejected after measurement: its hit
rate was 3.401% and one validation run increased to 206.060 seconds from the
199.642-second baseline. The implementation was removed rather than retained
as a regression; post-revert runs measured 177.682 and 201.926 seconds.

## Current lifecycle measurements (2026-12-19)

| Operation | Measured result | Source |
|---|---:|---|
| ChatGPT archive cleanup | 38 reconciled batches / 76 working files removed; 121,863,294 bytes reclaimed | `reports/chatgpt_archive.json` |
| ChatGPT archive verification | 76 compressed bundles, 0 failures, 0.69 s | `reports/chatgpt_archive_verification.json` |
| Archive-backed receipt rebuild | 38 `RECONCILED` batches / 18,777 rows, 0 duplicate receipts, 8.3 s | `reports/chatgpt_lifecycle_receipts.json` |
| Focused lifecycle/storage regression suite | 35 tests passed in 37.846 s | test runner output |
| Current active storage audit | Approximately 3.359 GiB logical and 3.176 GiB estimated physical bytes; normal budget gate (exact bytes are in the report) | `reports/storage_audit.json` |
| Physical storage after scoped hard-link deduplication | 3.167 GiB estimated physical bytes; 197,873,021 bytes reclaimed | `reports/storage_deduplication.json`, cleanup history and `reports/storage_audit.json` |
