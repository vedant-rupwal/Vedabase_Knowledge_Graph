# Vedabase graph implementation tracker

## Phase 6 Viśvarūpa-guided contextual semantic extraction (2026-12-22)

| Acceptance criterion | Status | Evidence |
|---|---|---|
| Historical semantic reconciliation at passage level | Complete | `reports/phase6_historical_semantic_reconciliation.json`: 218,450 canonical eligible passages; 18,777 compatible ChatGPT rows; 4,800 valid deterministic rows; 25,014 historical-union passages; 193,436 remaining eligible pending. |
| Production Phase 6 queue initialized | Complete | `cache/semantic_phase5/semantic_phase5.sqlite3`: 218,625 source-indexed task rows (218,450 canonical, 175 exact deduplicated), with 18,777 compatible historical results reused after strict hash/evidence checks. |
| Contextual configuration and local Viśvarūpa reuse | Complete | `phase5b_visvarupa.py`, `PHASE6_CONTEXT_CONFIG`, read-only source adapter, chapter windows, ontology fingerprints, lease fencing and candidate-only result boundary. |
| 100-passage representative pilot packages | Complete | Ten 10-passage packages were read and imported. `reports/phase6_pilot_100_results.json` records 100/100 completed pilot passages and no overlap. |
| Actual contextual readings and exact evidence | Passed structurally | The pilot produced 1,014 exact evidence checks with zero failures, 997 deduplicated evidence links, and no source/task/hash violations. Package 004's unsupported predicates were retained as `unresolved_relationships` and retried, not coerced into accepted graph predicates. |
| Transactional agent-result importer | Complete | `ingest-agent` CLI in `phase5b_visvarupa.py`; claim owner/token fencing, source/hash checks, required arrays, ontology/evidence validation, candidate-only metadata preservation, idempotent retry and failed-result reopening. `tests/test_phase5b_visvarupa.py`: 3 passed. |
| Independent quality adjudication | Pending | Exact grounding and ontology checks pass; no independently labeled theological precision/recall set has yet been adjudicated. No promotion or graph compilation has occurred. |
| 500/1,000 contextual batches | Complete (500/500) | `reports/phase6_batch_500_results.json` independently reconciles all 50 packages: 500/500 unique rows accepted, 7,444 exact evidence checks, zero hash/task/span/candidate-only failures, zero active or invalidated tasks, and a successful idempotent retry. |
| 1,000-passage contextual batch | 480/1,000 imported; processing continues | `reports/phase6_batch_1000_packages.json` records 1,000 new, non-overlapping canonical assignments in 100 ten-passage packages. 480 new passages are accepted with zero rejects; 520 leases remain active. Packages 001-026, 029-051 are reconciled; all outputs remain candidate-only. |
| Contextual vs deterministic comparison | Complete development adjudication | `reports/phase6_semantic_comparison.json` contains 20/20 independently reviewed rows from three reviewers with zero malformed/mismatched labels. Contextual relationship precision among labeled claims is 0.856 versus deterministic 0.344; recall remains null and no promotion is authorized. |

### Phase 6 pilot gate result

The 100-passage pilot is now complete and passed structural acceptance:
`reports/phase6_pilot_100_results.json` records 100/100 distinct package rows,
100/100 completed pilot tasks, no package overlap, no duplicate result task IDs,
1,014 exact evidence-span checks with zero failures, zero source-hash or task
identity failures, and zero candidate-only violations. The pilot produced 697
entity candidates, 137 ontology-compatible relationship candidates, 46 event
candidates, 131 teaching candidates and 3 unresolved ontology-predicate
relationship proposals. Work distribution is 25 Bhagavad-gītā, 25
Śrīmad-Bhāgavatam, 25 Caitanya-caritāmṛta and 25 *Beyond Birth and Death*
prose passages. All 100 remain candidate-only; no graph compilation or
promotion occurred. Import artifacts occupy 2,697,190 bytes. Agent reading
time and semantic precision/recall remain unmeasured until independent
adjudication; structural grounding is not a theological quality claim.

### Phase 6 500-passage expansion checkpoint

Prepared as a separate namespace with
`python phase5b_visvarupa.py prepare-expansion --limit 500 --batch-size 10
--batch-prefix phase6_batch_500`. The report
`reports/phase6_batch_500_packages.json` records exactly 500 selected and
claimed passages in 50 independent packages (125 each from Bhagavad-gītā,
Śrīmad-Bhāgavatam, Caitanya-caritāmṛta and other prose), with no reuse of the
completed pilot task IDs. Packages 001–003 are dispatched to the three
contextual readers. No readings are fabricated and no task is marked complete
until its candidate payload and exact evidence are persisted.

The first 12 expansion packages are now imported (100/500 passages), with
1,980 new evidence links, zero rejects and 380 active leases. Packages 013–015
are the next dispatched reader set; all remaining assignments remain
recoverable claims rather than completed semantic work.

Packages 013–015 are now imported too: 150/500 expansion passages completed,
2,558 additional evidence links and zero rejected imports. Packages 016–018 are
dispatched next, while 350 assignments remain active leases.

Packages 001–030 are now imported: 300/500 expansion passages completed,
4,506 exact evidence checks and zero rejected imports. The independent report
`reports/phase6_batch_500_results.json` records 3,249 entity candidates, 596
relationship candidates, 179 event candidates, 465 teaching candidates and 17
unresolved relationship proposals. Packages 031–033 are dispatched next; 200
assignments remain active leases. All results remain candidate-only and no graph
compilation or promotion has run.

Packages 001–035 are now imported: 350/500 expansion passages completed,
5,388 exact evidence checks and zero rejected imports. The queue has 150 active
leases; packages 036–038 are the next bounded reader round. The independent
report currently records 3,872 entity candidates, 750 relationship candidates,
241 event candidates, 508 teaching candidates and 17 unresolved relationship
proposals. All results remain candidate-only.

All 50 packages are now imported and reconciled. The final
`reports/phase6_batch_500_results.json` audit records 500/500 unique result rows,
7,444 exact evidence checks, zero source-hash/task-identity/span/candidate-only
failures, zero duplicate or unexpected tasks, zero active/invalidated tasks and
13,767,110 bytes of bounded package/result artifacts. Candidate counts are 5,332
entities, 1,033 relationships, 373 events, 675 teachings and 31 unresolved
relationship proposals. Distribution is 125 passages each from Bhagavad-gītā,
Śrīmad-Bhāgavatam, Caitanya-caritāmṛta and Beyond Birth and Death prose. A
re-import of package 049 returned 10 `already_completed` rows without changing
the ledger. All outputs remain candidate-only; semantic adjudication and graph
publication are still pending.

## Phase 5 scalable semantic extraction architecture (2026-12-22)

| Acceptance criterion | Status | Evidence |
|---|---|---|
| Phase 4 evidence gate | Passed | `reports/phase5_phase4_acceptance.json`: restoration, ordered row parity, cache exceptions, semantic artifacts, catalog and ChatGPT 6-43 checks all pass. |
| Direct authoritative source consumption | Complete | Engine indexes `data/source_store/source_store.sqlite3` and verifies the frozen source hash before opening work. |
| Existing semantic reconciliation | Complete | `reports/phase5_semantic_reconciliation.json`: 106,881 external rows, 106,881 valid source links, zero mismatches, zero candidate-only violations. |
| Indexed/resumable task ledger | Complete | `cache/semantic_phase5/semantic_phase5.sqlite3` contains source inputs, leased tasks, results, evidence references and external records with transactional commits. |
| Candidate ontology arrays | Complete | Deterministic extraction persists entities, relationships, events and evidence-backed review-only teaching clauses; existing three-array results remain backward compatible. |
| Duplicate extraction avoidance | Complete | 218,625 tasks indexed; 175 exact-text plus equivalent-context rows are deduplicated while retaining provenance task rows. |
| Evidence deduplication | Complete | Evidence is stored once by passage/hash/span/quote and linked through `result_evidence`; benchmark evidence passed exact local validation. |
| Session-scoped initialization | Passed | Benchmark report records one matcher/provider session for each run and no per-passage initialization. |
| 100/500/1,000 benchmarks | Passed | `reports/phase5_architecture_benchmark.json` records throughput, memory, disk growth, validation time, candidate counts and zero tokens/cost. |
| Recovery and failure tests | Passed | `reports/phase5_engine_self_test.json` covers rollback, expired leases, repeated reuse, invalid-result persistence, schema rejection and evidence checks. |
| Rate limits and retry recovery | Passed | `phase5_semantic_engine.py` exposes `--rate-limit-per-minute` and `retry-failed`; failed-task requeue is bounded and leaves invalidated evidence untouched. |
| Candidate-only boundary | Passed | Existing artifacts and Phase 5 results retain candidate-only status; no graph compilation or promotion occurred. |
| Architecture acceptance gate | Passed | `reports/phase5_architecture_acceptance.json` aggregates all Phase 4, reconciliation, benchmark, recovery, evidence and isolation checks. |
| Full-corpus semantic extraction | Pending quality gate | Architecture is ready; full-corpus processing is intentionally not started until provider/quality acceptance is approved. |

## Phase 5 implementation files

- `phase5_acceptance.py`
- `phase5_semantic_engine.py`
- `docs/phase5-semantic-extraction.md`
- `tests/test_phase5_semantic_engine.py`

## Phase 4 source consolidation and frozen checkpoint (2026-12-22)

| Acceptance criterion | Status | Evidence |
|---|---|---|
| Storage baseline | Complete | `reports/source_storage_audit.json`: 53,350 files, 4,617,278,589 logical bytes, 4,420,013,449 estimated physical bytes; raw HTML count is zero. |
| Operational source authority | Complete | `data/source_store/source_store.sqlite3` is the verified operational store; `data/source_archive/` is the immutable replay layer; `corpus/passages.jsonl` remains the deterministic export. |
| Representation reconciliation | Passed | `reports/source_representation_reconciliation.json` reports exact corpus/SQLite passage-ID parity, 218,625 matching content hashes, matching archive/store page identities, and passed archive/store verification. |
| SQLite stale metadata repair | Complete | `reports/source_store_rebuild.json` records temporary and final verification success and the old/new store hashes. |
| Queue/page denominator reconciliation | Passed | 26,225 queue pages plus one catalog/navigation root page account for all 26,226 archive/store pages. |
| Coverage report | Complete | `reports/source_coverage.json` records 26,226 pages, 218,625 passages, 27 acquired works, hierarchy/reference counts, and section-type coverage. |
| Duplicate preservation | Complete | Full normalized exact-duplicate groups and source locations are persisted in `reports/source_exact_duplicate_groups.jsonl`; duplicates remain separate provenance records. |
| Frozen checkpoint | Complete | `reports/source_freeze_manifest.json` is hash-pinned in `corpus/source_checkpoint.json`. |
| Semantic/graph isolation | Verified | No semantic extraction, model inference, entity resolution, or graph compilation was run during Phase 4. |

## Source-only acquisition completion (2026-12-22)

| Acceptance criterion | Status | Evidence |
|---|---|---|
| Full source queue closure | Complete | `discovery_queue.json` records 26,225 completed pages and zero pending/in-progress items; final loop receipt is `status: exhausted`. |
| Canonical source persistence | Complete | Final receipt and checkpoint record 218,625 canonical passages. |
| Archive integrity | Passed | Independent archive verification checked 26,226 archive/index rows and 160,998 corpus correspondences; zero duplicate payload groups/records and zero failures. |
| SQLite source-store integrity | Passed | Independent store verification reports 26,226 pages, 218,625 passages, zero quarantined records, zero failures, and `status: passed`. |
| Temporary raw HTML cleanup | Complete | Recursive corpus scan found `0` `.html` files after archive/store verification. |
| Source-only isolation | Verified | Final receipt graph snapshot before/after is `build-640f6a02ccd2db79`; no semantic or graph operations were invoked. |
| Worker/lock cleanup | Complete | Acquisition lock is absent and both source-only worker PIDs have exited. |

## Verified source-only recovery batch (2026-12-22, recovered loop batch 2)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Restart-safe resumed 500-page batch | Complete | New loop receipt records 500 succeeded pages; the authoritative queue records 23,787 completed and 2,438 pending pages, with 210,704 canonical passages. |
| Archive/store integrity | Passed | Receipt reports `archive_verification: passed` and `store_verification: passed`, with zero failed/quarantined pages. |
| Source-only isolation | Verified | Graph snapshot before/after remains `build-640f6a02ccd2db79`; no semantic/graph operations were invoked. |
| Full source queue closure | Incomplete | The loop has begun the next source-only batch; continue until pending and in-progress counts reach zero, then perform final reconciliation. |

## Verified source-only recovery batch (2026-12-22, recovered loop batch 1)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Restart-safe resumed 500-page batch | Complete | New loop receipt records 500 succeeded pages; the authoritative queue records 23,287 completed and 2,938 pending pages, with 209,074 canonical passages. |
| Archive/store integrity | Passed | Receipt reports `archive_verification: passed` and `store_verification: passed`, with zero failed/quarantined pages. |
| Source-only isolation | Verified | Graph snapshot before/after remains `build-640f6a02ccd2db79`; no semantic/graph operations were invoked. |
| Full source queue closure | Incomplete | The loop has begun the next source-only batch; continue until pending and in-progress counts reach zero, then perform final reconciliation. |

## Verified source-only recovery batch (2026-12-21, resumed loop batch 6)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Restart-safe resumed 500-page batch | Complete | New loop receipt records 500 succeeded pages; the authoritative queue records 22,451 completed and 3,774 pending pages, with 206,302 canonical passages. |
| Archive/store integrity | Passed | Receipt reports `archive_verification: passed` and `store_verification: passed`, with zero failed/quarantined pages. |
| Source-only isolation | Verified | Graph snapshot before/after remains `build-640f6a02ccd2db79`; no semantic/graph operations were invoked. |
| Full source queue closure | Incomplete | The loop has begun the next source-only batch; continue until pending and in-progress counts reach zero, then perform final reconciliation. |

## Verified source-only recovery batch (2026-12-21, resumed loop batch 5)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Restart-safe resumed 500-page batch | Complete | New loop receipt records 500 succeeded pages; the authoritative queue records 21,951 completed and 4,274 pending pages, with 204,683 canonical passages. |
| Archive/store integrity | Passed | Receipt reports `archive_verification: passed` and `store_verification: passed`, with zero failed/quarantined pages. |
| Source-only isolation | Verified | Graph snapshot before/after remains `build-640f6a02ccd2db79`; no semantic/graph operations were invoked. |
| Full source queue closure | Incomplete | The loop has begun the next source-only batch; continue until pending and in-progress counts reach zero, then perform final reconciliation. |

## Verified source-only recovery batch (2026-12-21, resumed loop batch 4)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Restart-safe resumed 500-page batch | Complete | New loop receipt records 500 succeeded pages; the authoritative queue records 21,451 completed and 4,774 pending pages, with 203,051 canonical passages. |
| Archive/store integrity | Passed | Receipt reports `archive_verification: passed` and `store_verification: passed`, with zero failed/quarantined pages. |
| Source-only isolation | Verified | Graph snapshot before/after remains `build-640f6a02ccd2db79`; no semantic/graph operations were invoked. |
| Full source queue closure | Incomplete | The loop has begun the next source-only batch; continue until pending and in-progress counts reach zero, then perform final reconciliation. |

## Verified source-only recovery batch (2026-12-21, resumed loop batch 3)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Restart-safe resumed 500-page batch | Complete | New loop receipt records 500 succeeded pages; the authoritative queue records 20,951 completed and 5,274 pending pages, with 201,429 canonical passages. |
| Archive/store integrity | Passed | Receipt reports `archive_verification: passed` and `store_verification: passed`, with zero failed/quarantined pages. |
| Source-only isolation | Verified | Graph snapshot before/after remains `build-640f6a02ccd2db79`; no semantic/graph operations were invoked. |
| Full source queue closure | Incomplete | The loop has begun the next source-only batch; continue until pending and in-progress counts reach zero, then perform final reconciliation. |

## Verified source-only recovery batch (2026-12-21, resumed loop batch 2)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Restart-safe resumed 500-page batch | Complete | New loop receipt records 500 succeeded pages; the authoritative queue records 20,451 completed and 5,774 pending pages, with 199,796 canonical passages. |
| Archive/store integrity | Passed | Receipt reports `archive_verification: passed` and `store_verification: passed`, with zero failed/quarantined pages. |
| Source-only isolation | Verified | Graph snapshot before/after remains `build-640f6a02ccd2db79`; no semantic/graph operations were invoked. |
| Full source queue closure | Incomplete | The loop has begun the next source-only batch; continue until pending and in-progress counts reach zero, then perform final reconciliation. |

## Verified source-only recovery batch (2026-12-21, resumed loop batch 1)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Restart-safe 500-page batch | Complete | Durable loop receipt records 500 succeeded pages; the queue records 19,951 completed and 6,274 pending pages, with 198,191 canonical passages. |
| Archive/store integrity | Passed | Receipt reports `archive_verification: passed` and `store_verification: passed`, with zero failed/quarantined pages. |
| Source-only isolation | Verified | Graph snapshot before/after remains `build-640f6a02ccd2db79`; semantic and graph operation lists are empty. |
| Full source queue closure | Incomplete | The loop has begun the next source-only batch; continue until pending and in-progress counts reach zero, then perform final reconciliation. |

## Source-only recovery resumed (2026-12-21)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Recovery after worker exit | Verified | No acquisition process was alive; the stale PID lock and one recoverable `in_progress` queue item were identified, with no temporary files, failures, or quarantines. |
| Single-writer restart | In progress | Exactly one `source_acquisition_loop.py` parent/worker pair is running; the built-in recovery path is processing the outstanding item. |
| Durable integrity baseline | Passed through last receipt | The latest durable receipt records 19,096 completed pages with archive/store verification passed and the graph snapshot unchanged. |
| Full source queue closure | Incomplete | Continue the resumed source-only loop until pending and in-progress counts reach zero, then perform final reconciliation. |

## Verified resumed source-only batch (2026-12-21, cumulative batch 20)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Restart-safe resumed 500-page batch | Complete | New loop receipt records 500 succeeded pages; authoritative queue records 15,096 completed and 11,129 pending pages, with 179,419 canonical passages. |
| Archive/store integrity | Passed | Receipt reports `archive_verification: passed` and `store_verification: passed`, with zero failed/quarantined pages. |
| Source-only isolation | Verified | Graph snapshot before/after remains `build-640f6a02ccd2db79`; no semantic/graph operations were invoked. |
| Full source queue closure | Incomplete | The loop has begun the next source-only batch; continue until pending reaches zero, then perform final reconciliation. |

## Verified resumed source-only batch (2026-12-21, cumulative batch 19)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Restart-safe resumed 500-page batch | Complete | New loop receipt records 500 succeeded pages; authoritative queue records 14,596 completed and 11,629 pending pages, with 177,240 canonical passages. |
| Archive/store integrity | Passed | Receipt reports `archive_verification: passed` and `store_verification: passed`, with zero failed/quarantined pages. |
| Source-only isolation | Verified | Graph snapshot before/after remains `build-640f6a02ccd2db79`; no semantic/graph operations were invoked. |
| Full source queue closure | Incomplete | The loop has begun the next source-only batch; continue until pending reaches zero, then perform final reconciliation. |

## Verified resumed source-only batch (2026-12-21, cumulative batch 18)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Restart-safe resumed 500-page batch | Complete | New loop receipt records 500 succeeded pages; authoritative queue records 14,096 completed and 12,129 pending pages, with 175,029 canonical passages. |
| Archive/store integrity | Passed | Receipt reports `archive_verification: passed` and `store_verification: passed`, with zero failed/quarantined pages. |
| Source-only isolation | Verified | Graph snapshot before/after remains `build-640f6a02ccd2db79`; no semantic/graph operations were invoked. |
| Full source queue closure | Incomplete | The loop has begun the next source-only batch; continue until pending reaches zero, then perform final reconciliation. |

## Verified resumed source-only batch (2026-12-20, cumulative batch 17)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Restart-safe resumed 500-page batch | Complete | New loop receipt records 500 succeeded pages; authoritative queue records 13,596 completed and 12,629 pending pages, with 172,833 canonical passages. |
| Archive/store integrity | Passed | Receipt reports `archive_verification: passed` and `store_verification: passed`, with zero failed/quarantined pages. |
| Source-only isolation | Verified | Graph snapshot before/after remains `build-640f6a02ccd2db79`; no semantic/graph operations were invoked. |
| Full source queue closure | Incomplete | The loop has begun the next source-only batch; continue until pending reaches zero, then perform final reconciliation. |

## Verified resumed source-only batch (2026-12-20, cumulative batch 16)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Restart-safe resumed 500-page batch | Complete | New loop receipt records 500 succeeded pages; authoritative queue records 13,096 completed and 13,129 pending pages, with 170,707 canonical passages. |
| Archive/store integrity | Passed | Receipt reports `archive_verification: passed` and `store_verification: passed`, with zero failed/quarantined pages. |
| Source-only isolation | Verified | Graph snapshot before/after remains `build-640f6a02ccd2db79`; no semantic/graph operations were invoked. |
| Full source queue closure | Incomplete | The loop has begun the next source-only batch; continue until pending reaches zero, then perform final reconciliation. |

## Verified resumed source-only batch (2026-12-20, cumulative batch 15)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Restart-safe resumed 500-page batch | Complete | New loop receipt records 500 succeeded pages; authoritative queue records 12,596 completed and 13,629 pending pages, with 168,458 canonical passages. |
| Archive/store integrity | Passed | Receipt reports `archive_verification: passed` and `store_verification: passed`, with zero failed/quarantined pages. |
| Source-only isolation | Verified | Graph snapshot before/after remains `build-640f6a02ccd2db79`; no semantic/graph operations were invoked. |
| Full source queue closure | Incomplete | The loop has begun the next source-only batch; continue until pending reaches zero, then perform final reconciliation. |

## Verified resumed source-only batch (2026-12-20, cumulative batch 14)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Restart-safe resumed 500-page batch | Complete | New loop receipt records 500 succeeded pages; authoritative queue records 12,096 completed and 14,129 pending pages, with 166,303 canonical passages. |
| Archive/store integrity | Passed | Receipt reports `archive_verification: passed` and `store_verification: passed`, with zero failed/quarantined pages. |
| Source-only isolation | Verified | Graph snapshot before/after remains `build-640f6a02ccd2db79`; no semantic/graph operations were invoked. |
| Full source queue closure | Incomplete | The loop has begun the next source-only batch; continue until pending reaches zero, then perform final reconciliation. |

## Verified resumed source-only batch (2026-12-20, cumulative batch 13)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Restart-safe resumed 500-page batch | Complete | New loop receipt records 500 succeeded pages; authoritative queue records 11,596 completed and 14,629 pending pages. |
| Archive/store integrity | Passed | Receipt reports `archive_verification: passed` and `store_verification: passed`, with zero failed/quarantined pages. |
| Source-only isolation | Verified | Graph snapshot before/after remains `build-640f6a02ccd2db79`; no semantic/graph operations were invoked. |
| Full source queue closure | Incomplete | Continue the resumed source-only loop until pending reaches zero, then perform final reconciliation. |

## Verified source-only batches 7-12 (2026-12-20)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Six resumed 500-page batches | Complete | Receipts for batches 7-12 each record 500 succeeded pages; latest receipt records 10,832 completed and 15,393 pending pages. |
| Archive/store integrity | Passed | Every receipt reports `archive_verification: passed` and `store_verification: passed`, with zero failed/quarantined pages. |
| Source-only isolation | Verified | Graph snapshot before/after remained `build-640f6a02ccd2db79`; semantic/graph operation lists remained empty. |
| Full source queue closure | Incomplete | Batch 13 is active; continue until pending reaches zero, then perform final reconciliation. |

## Verified source-only batch completion (2026-12-20, batch 6)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Resumed 500-page batch | Complete | Latest loop receipt records 7,832 completed pages, 18,393 pending pages, and 500 succeeded pages. |
| Archive/store integrity | Passed | Receipt reports `archive_verification: passed` and `store_verification: passed`, with zero failed/quarantined pages. |
| Source-only isolation | Verified | Graph snapshot before/after is unchanged and semantic/graph operation lists are empty. |
| Full source queue closure | Incomplete | Continue the source-only loop until pending reaches zero, then perform final reconciliation. |

## Verified source-only batch completion (2026-12-20, batch 5)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Resumed 500-page batch | Complete | Latest loop receipt records 7,332 completed pages, 18,893 pending pages, and 500 succeeded pages. |
| Archive/store integrity | Passed | Receipt reports `archive_verification: passed` and `store_verification: passed`, with zero failed/quarantined pages. |
| Source-only isolation | Verified | Graph snapshot before/after is unchanged and semantic/graph operation lists are empty. |
| Full source queue closure | Incomplete | Continue the source-only loop until pending reaches zero, then perform final reconciliation. |

## Verified source-only batch completion (2026-12-20, batch 4)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Resumed 500-page batch | Complete | Latest loop receipt records 6,832 completed pages, 19,393 pending pages, and 500 succeeded pages. |
| Archive/store integrity | Passed | Receipt reports `archive_verification: passed` and `store_verification: passed`, with zero failed/quarantined pages. |
| Source-only isolation | Verified | Graph snapshot before/after is unchanged and semantic/graph operation lists are empty. |
| Full source queue closure | Incomplete | Continue the source-only loop until pending reaches zero, then perform final reconciliation. |

## Verified source-only batch completion (2026-12-20, batch 3)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Resumed 500-page batch | Complete | Latest loop receipt records 6,332 completed pages, 19,893 pending pages, and 500 succeeded pages. |
| Archive/store integrity | Passed | Receipt reports `archive_verification: passed` and `store_verification: passed`, with zero failed/quarantined pages. |
| Source-only isolation | Verified | Graph snapshot before/after is unchanged and semantic/graph operation lists are empty. |
| Full source queue closure | Incomplete | Continue the source-only loop until pending reaches zero, then perform final reconciliation. |

## Verified source-only batch completion (2026-12-20)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Resumed 500-page batch | Complete | Latest loop receipt records 5,832 completed pages, 20,393 pending pages, and 500 succeeded pages. |
| Archive/store integrity | Passed | Receipt reports `archive_verification: passed` and `store_verification: passed`, with zero failed/quarantined pages. |
| Source-only isolation | Verified | Graph snapshot before/after is unchanged and semantic/graph operation lists are empty. |
| Full source queue closure | Incomplete | Continue the source-only loop until pending reaches zero, then perform final reconciliation. |

## Verified source-only batch completion (2026-12-19)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Resumed 500-page batch | Complete | Latest `reports/source_acquisition_loop.jsonl` receipt records 5,332 completed pages, 20,893 pending pages, and 500 succeeded pages. |
| Archive/store integrity | Passed | The receipt reports `archive_verification: passed` and `store_verification: passed`, with zero failed/quarantined pages. |
| Source-only isolation | Verified | Graph snapshot before/after is unchanged and semantic/graph operation lists are empty. |
| Full source queue closure | Incomplete | The next batch is active; continue until pending reaches zero, then run final reconciliation. |

## Live source-only acquisition status (2026-12-19)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Repaired single-writer loop | In progress | The locked worker remains active; queue snapshot: 5,215 completed, 21,009 pending, one in progress, zero failed/quarantined. |
| Source-only isolation | Verified for live run | No semantic extraction, entity resolution, graph compilation or graph validation was invoked. |
| Full source queue closure | Incomplete | Continue the existing worker until pending reaches zero, then run final archive/store verification and reconciliation. |

## Queue-write retry repair (2026-12-19)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Atomic queue persistence under transient Windows locks | Implemented and compiled | `source_acquisition._atomic_replace` now retries `PermissionError` with bounded exponential backoff; JSON writes flush/fsync first. |
| Second queue-save interruption recovery | Complete for this incident | `reports/source_acquisition_queue_save_failure_2.json` preserves the temp queue and records that it contained no additional completed page. |
| Resumed source-only processing | In progress | One loop is active again; the queue records 4,836 completed pages, 21,389 pending/in-progress pages and zero failures/quarantines. |
| Full source queue closure | Incomplete | Continue the repaired loop until pending reaches zero and then run final archive/store verification. |

## Live source-only continuation after queue-save recovery (2026-12-19)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Queue-save recovery | Complete for the interruption | `reports/source_acquisition_queue_recovery.json` records the guarded promotion of the newer parsed temp queue, the pre-recovery backup, preserved item/completed IDs and zero status regressions. |
| Single-writer source loop | In progress | One `source_acquisition_loop.py` process is active under the acquisition lock; the queue records 4,646 completed pages and 21,584 pending/in-progress pages. |
| Source integrity after recovery | Verified for recovered page | `sb/11/28/6-7` is present in the archive, canonical corpus and SQLite source store; no semantic or graph operation was invoked. |
| Full source queue closure | Incomplete | Continue the resumable source-only loop until pending reaches zero, then perform final archive/store verification and completion reconciliation. |

## Current source-only acquisition checkpoint - 2026-12-19

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Independent source acquisition | Implemented and exercised | `source_acquisition.py` completed 130 pages / 612 sections with zero failures or quarantines and explicitly records empty graph/semantic operation lists. |
| Source/graph separation | Verified for current batches | Graph snapshot `build-640f6a02ccd2db79` is identical before and after source-only runs; no graph compilation or validation was invoked. |
| Durable extracted source layer | Complete for current acquired pages | `data/source_archive/` contains 3,728 verified pages and 70,859 sections; raw HTML is temporary and currently absent. |
| Transactional indexed source store | Complete for current corpus | `data/source_store/source_store.sqlite3` contains 128,486 passages, 123,946 unique texts, 755 blocks and 82,746 links; verification passed with zero failures. |
| Provenance-preserving deduplication | Complete for current store | Text is deduplicated by hash while passage IDs remain distinct; direct-page updates preserve Chroma-derived rows sharing a URL. |
| Source checkpoint separation | Complete | `reports/source_acquisition_checkpoint.json` and `corpus/source_checkpoint.json` are newer than the graph snapshot and remain separate from graph publication. |
| Remaining acquisition | Open | 22,498 authorized discovered pages remain pending; continue bounded source-only batches under the existing robots/delay policy. |

The graph definition of done remains separate and is not advanced by this
source-only checkpoint.

## Current verified extracted-source state - 2026-12-19

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Durable extracted source layer | Complete for acquired cache | `data/source_archive/` contains 3,598 content-addressed compressed records with 70,227 canonical sections, URL/raw hash/parser provenance and an index/manifest. |
| Archive verification before removal | Complete | `reports/source_archive_verification.json`: 3,598 files and 70,227 corpus sections checked; zero failures. |
| Raw HTML removal without redownload | Complete for current cache | The 40 newly acquired raw HTML payloads were removed only after archive and graph-integrity gates; current `.html` and `.html.gz` counts are zero. Metadata JSON remains and archive-only replay passes. |
| Automatic archive-before-purge lifecycle | Implemented | Normal `pipeline.py build` now builds/reuses and verifies the extracted archive after validated graph publication, then invokes the existing guarded purge. Failures defer cleanup without invalidating the graph; clean-build comparison opts out. |
| Evidence/reproducibility safeguards | Complete for extracted replay | Canonical content/text hashes, raw-page hashes, source URLs, parser version and section IDs remain. Exact original HTML bytes are not retained; this is an explicit policy boundary. |
| Measured storage impact | Complete for this batch | The publication receipt in `reports/graph_validation.json` records 40 purged payloads and 3,422,462 reclaimed bytes; the current `reports/storage_cleanup.json` receipt confirms no raw payloads remain. `reports/storage_audit.json` records the current post-publication storage state. |
| Persistent dependency catalog | Complete for current index | `cache/storage_catalog.sqlite3` contains 7,958 stable artifacts and 27 dependencies; catalog verification and restoration verification passed with zero missing or changed artifacts. |
| Current graph publication | Complete and validated | Snapshot `build-640f6a02ccd2db79` contains 127,874 passages, 128,044 entities and 260,435 assertions; validation passed with zero failures. |

The overall project remains incomplete because source inventory closure and
qualified semantic adjudication are still open; this tracker does not declare
the goals definition of done.

## Extracted source archive lifecycle - 2026-12-18

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Durable extracted source layer | Complete for acquired cache | `data/source_archive/` contains 3,218 content-addressed compressed records with 68,754 canonical sections, URL/raw hash/parser provenance and an index/manifest. |
| Archive verification before removal | Complete | `reports/source_archive_verification.json`: 3,218 files and 68,754 corpus sections checked; zero failures. |
| Raw HTML removal without redownload | Complete for current cache | All 3,218 `.html`/`.html.gz` payloads were removed only after archive and graph-integrity gates. Metadata JSON remains; `pipeline.Fetcher` replays a parser-compatible representation from the archive. |
| Evidence/reproducibility safeguards | Complete for extracted replay | Canonical content/text hashes, raw-page hashes, source URLs, parser version and section IDs remain. Exact original HTML bytes are not retained; this is documented as an explicit policy boundary. |
| Measured storage impact | Complete for this batch | Current audit is approximately 3.359 GiB logical and 3.176 GiB estimated physical bytes; the scoped hard-link deduplication reclaimed 197,875,470 physical bytes and leaves zero physical reclaimable bytes in its allowlist. The latest guarded raw-source purge reclaimed 3,539,514 additional logical bytes. |
| Persistent dependency catalog | Complete for current index | `cache/storage_catalog.sqlite3` indexes 7,198 stable artifacts and 27 explicit dependencies, including the SQLite passage-validation view, source-aware passage aliases, normalized-store parity inputs, storage-dedup reports and ChatGPT archive. Verification passed with zero changes/missing/hash mismatches and matching source hashes. |
| ChatGPT lifecycle receipts/archive | Complete for reconciled bundles | 38 immutable receipts cover 18,777 rows; deterministic gzip archives under `data/ChatGPT/archive/` pass all 76 source-hash/row-count checks. The 76 redundant working files were cleaned after verification (121,863,294 bytes reclaimed), and receipt reconstruction now works from the archive. |
| Storage budget enforcement | Complete for current policy | `storage_manager.py budget` reports approximately 3.355 GiB active storage, 121.4 GiB free disk and a normal/allowed gate. Crawl, direct ingestion and result import refuse new writes at the 12 GiB critical threshold; the gate has a focused regression test. |

## Storage/lifecycle optimization batch - 2026-12-18

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Repository baseline | Complete for initial audit | `docs/optimization/storage-baseline.md` and `reports/storage_audit.json` record disk usage, Git objects, largest files, duplicate groups, cache, graph snapshots, staging, and current validation state. |
| Exact duplicate file audit | Complete for initial audit | 17 groups / 49 files / 196,802,102 potentially reclaimable bytes; no authoritative record or Git history was removed. |
| Lossless source cache lifecycle | Superseded by extracted archive | The raw cache was compressed and verified, then all 3,008 payloads were removed after archive verification. Metadata and archive-backed replay remain; `pipeline.py` reads `.html.gz` when present and the extracted archive when raw payloads are absent. |
| Snapshot retention | Implemented and verified | `config/storage_policy.json` keeps one rollback snapshot; current `graph/.previous/build-655eaddeeb1c6fed` remains. Publication hook records retention results. |
| Abandoned staging cleanup | Complete for identified directory | The 76-hour, 280,960,105-byte `graph/.staging/build-c7012f4deaaebe73` was removed only after the graph integrity gate passed. |
| Cleanup accounting | Complete for this batch | Before 4,739,573,172 bytes; after 4,184,694,293 bytes; 554,878,879 bytes reclaimed. `reports/storage_cleanup.json` records actions and postconditions. |
| Normalized storage / batch receipts | Pending | Existing JSONL remains authoritative during migration; implement immutable ChatGPT receipts and stable indexed views before removing duplicate artifacts. |

## Canonical passage overlap audit - 2026-12-18

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Exact normalized duplicate audit | Complete with findings | 125,550 passages indexed by normalized SHA-256; 4,164 raw groups found. Provenance separates 2,998 Chroma/direct mirrors and 1,112 repeated scriptural/boilerplate groups from 54 same-source/same-URL duplicate record groups. No records were deleted. |
| Substantial text-overlap audit | Complete with findings | 86,870 indexed candidate pairs and 59,178 raw substantial pairs; 47,665 non-exact pairs are provenance-classified intentional representations or quoted/reused text, leaving zero unclassified near-overlaps. |
| Source-span overlap audit | Not applicable to current schema | No passage has all of `source_id`, `start_offset` and `end_offset`; the report records zero checked overlaps with an explicit missing-field status. |
| Reproducibility and evidence | Complete | `audit_passage_overlap.py` uses a normalized SHA-256 map, capped 12-word rolling-hash postings and provenance review; `reports/passage_overlap_audit.json` records thresholds, counts, examples, runtime and acceptance flags. |
| Cleanup / definition of done | Incomplete | The 54 same-source/same-URL duplicate groups require an explicit source-aware deduplication policy; repeated quotations and Chroma/direct mirrors must remain provenance-visible. |

## ChatGPT batches 6-43 reconciliation and integration - 2026-12-17

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Bundle inventory and identity reconciliation | Complete | 38 batch pairs represented by the archive index in `data/ChatGPT/archive/` were matched to 18,777 unique task IDs/readings; reconstructed batch 6 and the 288/489-row batches 41/43 remain available in compressed form. |
| Source and ontology validation | Complete | 18,777/18,777 rows passed current-passage lookup, source-hash, task identity, schema/prompt and ontology domain/range checks; exact evidence validation passed; zero rejected, duplicate or missing-passage rows. |
| Durable result/task-ledger integration | Complete | `cache/task_exchange/results.jsonl` has 18,777 valid completed rows for these batches (20,989 overall); all 18,777 matching `cache/in_agent_semantic/task_ledger.jsonl` rows are completed. A post-crash repair updated ledger state without re-importing candidates. |
| Candidate materialization and checkpoints | Complete | 28 durable staged chunks account for 13,777 rows; a separately durable 500-row first chunk plus the earlier 4,500 valid rows complete the 14,277-row reconciliation. Candidate files retain 6,387 relationships, 55,030 entities and 5,641 events. `reports/chatgpt_batches_6_43_integration.json` preserves the audit, chunk paths, provenance and candidate-only boundary. |
| Incremental graph integration | Complete for candidate layer | Snapshot `build-655eaddeeb1c6fed` validated 125,550 passages with zero failures and exposes the imported in-agent candidate counts in `graph/manifest.json`; no model output entered accepted assertions. |
| Semantic adjudication / full goals definition of done | Incomplete | All imported rows remain pending review; qualified semantic evaluation, rights scope, strict catalog denominators and remaining source acquisition are still open. |

## SB bounded acquisition and publication - batch 6 (2026-12-16)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Bounded canonical acquisition | Complete for bounded SB batch | 100 source URL records processed, no new navigation items, 457 passages added, zero failed pages and zero malformed/recovery records; checkpoint now has 2,923 completed pages, 23,302 pending and 125,292 passages. |
| Incremental discovery and registry | Complete for new source delta | 457 new passage IDs selected; 602 candidate rows merged; 20 new candidate records; 2,095/2,095 discovery evidence checks valid; 25,879 normalized candidates and 8,878 unresolved/review-required candidates. |
| Contextual identity review | Complete for current registry | Five review groups contain 3,870 validated mentions; no automatic merge or promotion. |
| Incremental graph publication | Complete and validated | Snapshot `build-83039ac1ac70c4e8` contains 125,462 entities, 337,293 mentions, 255,266 accepted assertions and 22,255 candidate assertions; all accepted assertions validate with zero failures. |
| Derived artifacts | Complete | Coverage, graph export, production checkpoint, semantic evaluation intake and goals compliance audit refreshed. |
| Full goals definition of done | Incomplete | 23,302 source URLs remain pending; strict catalog denominators and qualified semantic evaluation remain open. |

## CC bounded acquisition and publication - batch 6 (2026-12-16)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Bounded canonical acquisition | Complete for bounded CC batch | 100 source URL records processed, no new navigation items, 332 passages added, zero failed pages and zero malformed/recovery records; checkpoint now has 2,823 completed pages, 23,402 pending and 124,835 passages. |
| Incremental discovery and registry | Complete for new source delta | 332 new passage IDs selected; 361 candidate rows merged; 16 new candidate records; 1,246/1,246 discovery evidence checks valid; 25,859 normalized candidates and 8,878 unresolved/review-required candidates. |
| Contextual identity review | Complete for current registry | Five review groups contain 3,869 validated mentions; no automatic merge or promotion. |
| Incremental graph publication | Complete and validated | Snapshot `build-40bfc4bc6211fa90` contains 125,005 entities, 336,625 mentions, 254,350 accepted assertions and 22,229 candidate assertions; all accepted assertions validate with zero failures. |
| Derived artifacts | Complete | Coverage, graph export, production checkpoint, semantic evaluation intake and goals compliance audit refreshed. |
| Full goals definition of done | Incomplete | 23,402 source URLs remain pending; strict catalog denominators and qualified semantic evaluation remain open. |

## SB bounded acquisition and publication - batch 5 (2026-12-16)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Bounded canonical acquisition | Complete for bounded SB batch | 100 requested source URL records completed across a restart-safe resume; 467 passages added, one in-progress page recovered, zero failed pages and zero malformed records; checkpoint now has 2,723 completed pages, 23,502 pending and 124,503 passages. |
| Incremental discovery and registry | Complete for new source delta | 467 new passage IDs selected; 565 candidate rows validated and idempotently reconciled; 2,197/2,197 discovery evidence checks valid; 25,843 normalized candidates and 8,878 unresolved/review-required candidates. |
| Contextual identity review | Complete for current registry | Five review groups contain 3,864 validated mentions; no automatic merge or promotion. |
| Incremental graph publication | Complete and validated | Snapshot `build-abd74949fe21e17b` contains 124,673 entities, 336,267 mentions, 253,686 accepted assertions and 22,204 candidate assertions; all accepted assertions validate with zero failures. |
| Derived artifacts | Complete | Coverage, graph export, production checkpoint, semantic evaluation intake and goals compliance audit refreshed. |
| Full goals definition of done | Incomplete | 23,502 source URLs remain pending; strict catalog denominators and qualified semantic evaluation remain open. |

## CC bounded acquisition and publication - batch 5 (2026-12-16)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Bounded canonical acquisition | Complete for bounded CC batch | 100 source URL records processed, no new navigation items, 323 passages added, zero failed pages and zero malformed/recovery records; checkpoint now has 2,619 completed pages, 23,606 pending and 124,036 passages. |
| Incremental discovery and registry | Complete for new source delta | 323 new passage IDs selected; 345 candidate rows merged; 23 new candidate records; 1,276/1,276 discovery evidence checks valid; 25,804 normalized candidates and 8,877 unresolved/review-required candidates. |
| Contextual identity review | Complete for current registry | Five review groups contain 3,863 validated mentions; no automatic merge or promotion. |
| Incremental graph publication | Complete and validated | Snapshot `build-ee4aa893284fb12d` contains 124,206 entities, 335,589 mentions, 252,752 accepted assertions and 22,184 candidate assertions; all accepted assertions validate with zero failures. |
| Derived artifacts | Complete | Coverage, graph export, production checkpoint, semantic evaluation intake and goals compliance audit refreshed. |
| Full goals definition of done | Incomplete | 23,606 source URLs remain pending; strict catalog denominators and qualified semantic evaluation remain open. |

## SB bounded acquisition and publication — batch 4 (2026-12-16)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Bounded canonical acquisition | Complete for bounded SB batch | 100 URL records processed, no new navigation items, 462 passages added, zero failed pages and zero malformed/recovery records; checkpoint now has 2,519 completed pages, 23,706 pending and 123,713 passages. |
| Incremental discovery and registry | Complete for new source delta | 462 new passage IDs selected; 604 candidate rows merged; 29 new candidate identities; 2,374/2,374 discovery evidence checks valid; 25,804 normalized candidates. |
| Contextual identity review | Complete for current registry | Five review groups remain evidence-validated; no automatic merge or promotion. |
| Incremental graph publication | Complete and validated | Snapshot `build-45be2ee131acf2ec` contains 123,883 entities, 335,314 mentions, 252,106 accepted assertions and 22,168 candidate assertions; all accepted assertions validate with zero failures. |
| Derived artifacts | Complete | Coverage, export, production checkpoint, semantic evaluation intake and goals audit refreshed. |
| Full goals definition of done | Incomplete | 23,706 source URLs remain pending; qualified semantic evaluation and strict catalog denominators remain open. |

## CC bounded acquisition and publication — batch 4 (2026-12-16)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Bounded canonical acquisition | Complete for bounded CC batch | 100 pages processed, no new navigation items, 322 passages added, zero failed pages and zero malformed/recovery records; checkpoint now has 2,419 completed pages, 23,806 pending and 123,251 passages. |
| Incremental discovery and registry | Complete for new source delta | 322 new passage IDs selected; 342 candidate rows merged; 33 new candidate identities; 1,184/1,184 discovery evidence checks valid; 25,775 normalized candidates and 8,878 review-required identities. |
| Contextual identity review | Complete for current registry | Five review groups contain 3,849 validated mentions; no automatic merge or promotion. |
| Incremental graph publication | Complete and validated | Snapshot `build-566c2e671e06029b` contains 123,421 entities, 334,456 mentions, 251,182 accepted assertions and 22,136 candidate assertions; all accepted assertions validate with zero failures. |
| Derived artifacts | Complete | Coverage, graph export, production checkpoint and goals compliance audit refreshed against the new snapshot. |
| Full goals definition of done | Incomplete | SB/CC queues, strict catalog denominators, qualified semantic evaluation and rights/edition scope remain open. |

## P0-P1 semantic runner runtime optimization (2026-12-23)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Shared-context request serialization | Complete | `semantic_runtime.py` deduplicates chapter contexts, entity hints, and compatible ontology vocabulary; exact reconstruction is asserted per target. |
| Token-aware adaptive microbatching | Complete | `AdaptiveMicrobatchScheduler` uses provider context windows, conservative token estimates, output reservation, chapter grouping, and safe single-target rejection. |
| Independent failure recovery | Complete | `semantic_runner.py` validates each result independently, retries malformed/invalid rows with corrective errors, falls back to single passages, and leaves exhausted work pending. |
| Structured response and evidence contract | Complete | Task identity, source hash, eight extraction arrays, ontology validation, exact quote/span grounding, and candidate-only status are enforced before persistence. |
| Reproducible model configuration | Complete | `ExtractionConfig` fingerprints provider/model/reasoning/prompt/schema/ontology/context/token settings; `reports/semantic_runner_config.json` records the active configuration. |
| Provider-independent runtime | Complete for adapters | Codex CLI, Groq/OpenAI-compatible, and Ollama/llama.cpp-compatible providers share the same controller and validation lifecycle. |
| Session-scoped source/registry reuse | Complete | `VisvarupaSQLiteAdapter` caches passage rows, chapter rows, entity matcher, and hints without modifying the frozen source database. |
| Runtime benchmark | Complete | Deterministic scheduling records 52.52% input-byte reduction at batch sizes 10/20/40; the repaired Codex contract benchmark validates bounded rows with exact reconstruction and zero structural failures. |
| Model-backed benchmark | Complete for bounded Codex validation | The non-writing Codex sequence records 10/10 and 80/80 validated rows, with zero provider failures/deferred rows and zero writes; `reports/semantic_runner_benchmark.json` records the latest run. Independent semantic precision/recall remains unmeasured. |
| Provider reliability and adaptive scheduling | Implemented and regression-tested | Shared circuit breaker, bounded jittered backoff, retry-after handling, failure-class diagnostics (including elapsed subprocess time), provider-limit pausing, durable deferred-task accounting, and min/max adaptive concurrency are implemented in `semantic_runtime.py`/`semantic_runner.py`; focused reliability tests pass. The sustained 500-passage result is recorded only after the already-running bounded command completes. |
| Production extraction | Not started | Stop at the bounded benchmark gate; run only the documented command after authorization and compatibility review. |

## Viśvarūpa maximum-reuse audit (2026-12-15)

| Acceptance criterion | Status | Evidence / next action |
|---|---|---|
| Read-only upstream repository audit | Complete for local checkout | `reports/visvarupa_source_inventory.json` inventories 9 packs, 3,425 alias entities, 4,758 declared alias values and 173,774 upstream edge records for inventory only. `visvarupa/` was not modified. |
| Reuse matrix with licensing and target changes | Complete | `reports/visvarupa_reuse_matrix.json` and `.md` document 9 component decisions, source functions, dependencies, MIT/CC BY/source-specific licence boundaries and target integration changes. `reports/visvarupa_reuse_checkpoint.json` pins all upstream input and audit-output hashes. |
| Ontology crosswalk | Complete, candidate-only | `reports/visvarupa_ontology_crosswalk.json` and `.md` map 11 kind families and 19 predicate groups. Unmapped mechanics/discourse predicates remain candidate-only; no ontology assertion was added automatically. |
| Upstream entity reconciliation | Complete for current registry snapshot | `registry/upstream_reconciliation.jsonl` and `reports/visvarupa_entity_reconciliation.json` examine all 3,425 upstream alias entities: 1,003 new corroborated candidates, 47 accepted-alias overlaps with local corroboration, 1,895 unsupported in the current Vedabase corpus and 480 ambiguous identities; 1,050 are review-ready for human inspection. |
| Upstream relationship handling | Complete as a safety gate | 173,774 upstream edge rows were counted only to inventory predicate coverage. `upstream_relationships_imported:false` is recorded in every relevant report; no upstream relationship or theological assertion entered the accepted graph. |
| Reusable workflow integration | Implemented locally | `pipeline.py visvarupa-audit` regenerates the four audit artifacts. Alias comparison uses an MIT-attributed port of Viśvarūpa `translit.match_key`; task/extraction principles are crosswalked to `task_exchange.py`, `portable_worker.py` and `groq_semantic.py`. |
| Upstream-aware bounded task exchange | Verified metadata-only batch | `python pipeline.py export-tasks --processing-limit 10` emitted 6 non-duplicate tasks, skipped 4 completed source identities, included `visvarupa-hints-v1` on 1 task (2 candidate hints), and transmitted no source text (`source_text_included:false`). |
| Semantic extraction outcome | Existing baseline preserved | No remote inference or corpus rebuild was triggered by this audit. The accepted graph remains unchanged; upstream-supported items stay in the candidate/review lifecycle. |

## Critical execution repair — candidate preservation and portable worker (2026-12-15)

| Acceptance criterion | Status | Evidence / next action |
|---|---|---|
| Historical v1/v2 candidate preservation | Complete offline | `reports/groq_live_pilot_reconciliation.json` now reports 34 source rows, 13 successful rows, 13 raw relationship proposals and 13 evidence-level candidate rows: 8 recovered from the v1 cache and 5 from v2. The normalized extraction artifact retains 21 failed/blocked/missing rows as incomplete or retryable. No accepted assertion changed. |
| Evidence-level deduplication and provenance | Complete offline | `graph/candidates/groq_semantic_relationships.jsonl` retains source passage IDs, hashes, exact evidence, source provider/prompt versions and reconciliation metadata. Repeated reconciliation is idempotent; current output has 8 `groq_model_v1_reconciled` and 5 `groq_model_v2` candidates. |
| Quota-window accounting | Implemented and regression-tested | `groq_semantic.py` parses compound/fractional durations, tracks request and token windows independently, retains daily counters across short token resets, uses SDK/raw headers and releases failed reservations. |
| Provider error diagnostics | Implemented and regression-tested | Sanitized 400/401/403/422/429/timeout/5xx categories, status, message, retry headers, request ID and model configuration are persisted without credentials; non-retryable 400s are not retried. |
| Portable task worker safeguards | Implemented and regression-tested | `portable_worker.py` and `notebooks/portable_semantic_batch.ipynb` generate synthetic tasks first, require per-task canonical authorization, verify source hashes, require strict JSON Schema, isolate one result per passage, keep failed/incomplete/blocked tasks retryable and bind checkpoints to manifest/model/batch/prompt/schema/ontology/generation config. |
| Verification gate | Passed with environment limitation | `python -m pytest -q tests` passes 94 tests. Root-level collection still requires optional `HF_MODEL` for two legacy connectivity scripts; no remote inference was attempted in this batch. |

## Current bounded batch — Groq activation, task exchange and portable worker (2026-12-15)

| Acceptance criterion | Status | Evidence / next action |
|---|---|---|
| Groq is wired into the actual semantic engine | Implemented, activation blocked | `semantic_engine.py`/`pipeline.py` call the existing `groq_semantic.py`; `run_semantic_batch` now propagates `max_tokens` and `processing_limit`. `groq-status` shows SDK 2.36.0 but no inherited key or authorization gates. |
| Live synthetic benchmark | Blocked by process environment | `reports/groq_benchmark.json` retains the owner-reported 6-case baseline and no new request was made. Run `python pipeline.py groq-benchmark --execute` only from the authenticated zero-cost PowerShell process. |
| Owner-authorized ten-passage Groq pilot | Completed once; reconciled offline | The owner run made 1 request and used 5,658 tokens, returning 8 historical structured rows and 2 missing passage IDs; the later v2 batch supplied 5 additional structured rows. `groq-reconcile` now preserves 13 raw proposals and 13 candidate rows (8 v1 + 5 v2) with zero additional requests; all remain pending review. |
| Portable task export/import | Implemented and tested | `task_exchange.py` emits stable, hash-bound JSONL tasks and validates result task IDs, hashes, schema/prompt versions, exact evidence and ontology types. The current metadata-only export produced 7 new tasks and skipped 3 completed owner-pilot passages; imported outputs remain candidate-only. |
| Kaggle/Colab worker | Implemented, not executed locally | `notebooks/portable_semantic_batch.ipynb` detects hardware, downloads Qwen2.5-3B/7B Q4_K_M only in cloud, uses llama.cpp JSON grammar, batches tasks and checkpoints after every batch. Canonical text remains default-denied. |
| Assertion-level review dependencies | Implemented | `semantic_relationships.py` binds approvals to candidate/evidence/endpoint/ontology/review-policy fingerprints and preserves append-only backfill/rejection behavior. Unrelated-passage regression test passes. |
| Current measurable graph outcome | Baseline preserved | `reports/current_semantic_snapshot.json`: 77,701 passages, 77,871 entities, 157,652 accepted assertions (155,402 structural, 2,087 bibliographic, 128 mention-attribution and 35 provisional substantive semantic), 262 strict, 26 open-world relationship, 20 open-world entity and 142 event candidates remain review-only. |
| Definition of done | Incomplete | Groq credentials/authorization, qualified semantic review, independent quality labels and full source acquisition remain blockers. |

The owner-pilot reconciliation and duplicate-processing guard were verified on
2026-12-15. Historical v1 rows are skipped by passage/source identity unless
the explicit force/include-processed option is used. Two consecutive exports
produced the same task-file hash. The focused local suite now passes 94 tests;
no accepted graph artifact changed in this verification.

## Incremental seed-discovery delta (2026-12-15)

| Acceptance criterion | Status | Evidence / next action |
|---|---|---|
| Safe first-use delta selection | Complete for current corpus | `incremental_seed_discovery.py` selected 19,349 direct-acquisition passages after the historical checkpoint without scanning the 57,058 Chroma-derived rows. `registry/discovery_passage_manifest.jsonl` now records exact passage IDs and content hashes for all 77,701 passages. |
| Efficient multi-pattern matching | Complete for bounded delta | The scan used Aho–Corasick with 8,664 patterns and 52,033 trie nodes; runtime was 75.837 seconds. Exact spans and passage hashes were retained. |
| Candidate discovery output | Complete, candidate-only | 861 upstream-alias records and 2,527 recurring heuristic candidates were emitted; 6,073 below-recurrence records remain pending. All 15,606 persisted evidence rows validated. |
| Registry merge and integrity repair | Complete | 3,388 delta rows merged, adding 788 distinct candidate IDs. A one-time pre-idempotency count defect was corrected for 3,361 records by subtracting the immutable delta; `registry/incremental_merge_count_repair.json` records the repair. Registry validation remains valid with 23,550 candidates and zero invalid evidence rows. |
| Classification and promotion boundary | Candidate-only | 23,550 candidates are classified (15,763 Term, 4,783 PhilosophicalConcept, 2,441 Personality, 237 Place, 141 Lineage, 110 Work, 45 SacredObject, 25 SpiritualPractice, 5 Event); 7,139 require review and 648 are deterministic triage recommendations. Accepted seeds remain 116; no automatic promotion occurred. |
| Stratified candidate evaluation | Provisional | `reports/candidate_evaluation.jsonl` now contains 200 source-linked examples across 37 strata; no independent labels exist, so precision/recall remain null and all examples stay review-only. |
| Resumability and no-change behavior | Complete | `pipeline.py discover-seeds-incremental` is exposed; a repeat run selected zero passages and preserved the last delta metrics. Changed existing IDs are blocked by default and require `--allow-changed`. |

### Authoritative current-state reconciliation

`reports/current_semantic_snapshot.json` supersedes older milestone counts in
the historical phase rows below. The current local state is 77,701 canonical
passages, 77,871 published entities, 157,652 validated accepted assertions,
35 machine-verified provisional substantive semantic assertions, 262 strict
relationship candidates, 26 open-world relationship candidates, 20 open-world
entity candidates, 142 event candidates and 2,498 unresolved mentions. The
accepted seed registry contains 116 entities.
Acquisition has 494 completed navigation pages, 10,898 pending pages, 14
navigation-closed works and zero works with verified full denominators. The
separate seed registry contains 116 accepted seeds, 23,550 candidates and
7,139 unresolved/review-required identities. The owner-authorized Groq pilot
accounts for 1 request and 5,658 tokens; reconciliation preserves 13 raw
relationship proposals (8 v1 + 5 v2) and 13 candidate rows, all candidate-only.

The historical registry discovery checkpoint (`6126b051…`) predates the
current corpus (`de6decca…`) and did not contain a complete per-passage hash
manifest. The bounded incremental track has now processed 19,349
direct-acquisition passages and installed an exact
`registry/discovery_passage_manifest.jsonl` for all 77,701 passage IDs. The
pre-manifest mismatch remains a coverage limitation; repeat runs select zero
unchanged IDs, while changed IDs are blocked unless explicitly reviewed with
`--allow-changed`.

`goals.md` at the workspace root is authoritative. The upstream Viśvarūpa packs are architectural references; their text editions and theological edges are not Vedabase evidence.

| Phase | Acceptance criterion | Status | Evidence / next work |
|---|---|---|---|
| 0 Audit | Map reusable components, baseline, artifact strategy | Partial | `progress.md`; upstream JSONL, pack manifests, ID and gate patterns reusable; upstream web, APIs, MCP excluded. Existing test environment lacks `uv` and several dependencies. |
| 1 Inventory and corpus | Full catalog and hierarchy, verse and prose pilot, resumable ingestion, coverage | Partial | 27 official book roots and 506 immediate child links are recorded. The read-only Chroma adapter imported all 43,372 supplied records into 57,058 normalized sections, preserving 43,372 originals; bounded gap crawling now adds 20,483 direct sections, for 77,541 passages total. The supplied checkpoint reconciles 700/700 BG and 14,090/14,090 SB verse IDs. On 2026-12-15, bounded general, CC, KB, small-book, `bs`, `bbd`, `owk`, `josd`, `poy`, `rv`, `bhakti`, `noi`, `pqpa`, `ssr` and `bg` batches completed with zero failures; 10,930 queue pages remain pending after CC exposed 3,873 additional navigation items and no work is fully processed. Coverage reports fourteen navigation-closed works separately from strict full completion; BG, SB and CC remain open. |
| 2 Ontology and deterministic graph | Versioned types and predicates, citations, mentions, validated baseline | Partial | `ontology.json` v0.2.0 defines typed nodes, domains/ranges, inverses and evidence requirements. The published snapshot is 77,711 nodes, 157,323 accepted assertions, 2,087 explicit work references, 230,968 mentions and 2,480 unresolved mentions. `reports/graph_baseline_current.json` and `reports/graph_validation.json` pass all 77,541 passages and 157,323 assertions; the staged publication contains 15 artifacts. |
| 3 Semantic extraction | Qualified candidates, resolution, review and evaluated pilot | Partial | The accepted registry has 116 seeds and 116 observed semantic entities. The corrected speaker rules now leave 125 accepted named-formula `SPOKEN_BY` assertions; no purport authorship is accepted. The strict relationship engine emits 260 evidence-valid candidates; 29 unique triplets are currently published as machine-verified provisional edges (16 `PARENT_OF`, 8 `DEVOTEE_OF`, 3 `TEACHER_OF`, 2 `DISCIPLE_OF`) after review against the latest snapshot, with 29 current-snapshot triplets supported by 40 decision rows and 231 candidate IDs pending/rejected. The deterministic semantic engine pilot remains candidate-only with 142 event candidates. `semantic_evaluation.py` emits a 100-row source-linked provisional evaluation intake (20 preliminary positives, 20 preliminary negatives, 60 unlabeled holdouts; 100/100 evidence-valid); qualified precision/recall remain null. Local GPT-2 and hybrid runs produced zero structured model outputs and promoted nothing. |
| 3a Groq provider repair | Normalize historical responses, strict schema, cumulative task processing, evidence-safe candidates | Implemented offline; remote activation pending | `groq_semantic.py` now uses `groq-oss-semantic-v2`/`groq-oss-json-schema-v2`, ontology-derived schema vocabulary, raw-response/task ledgers, stable task identities, atomic cumulative merges, standalone entity materialization, evidence ambiguity checks, compound quota windows and sanitized provider diagnostics. `reports/groq_live_pilot_reconciliation.json` records 13 raw proposals/13 candidate rows (8 v1 + 5 v2), 21 incomplete rows and zero new requests. Remote canonical processing remains gated by inherited credentials, zero-cost confirmation and rights authorization. |
| 4 Full corpus | Process every eligible inventory item with outcomes | Partial | `reports/coverage.json` records a per-work outcome for all 27 catalog items. Fourteen works have `queue_exhausted:true` for their discovered navigation (`noi`, `kb`, `ssr`, `bbd`, `bhakti`, `bs`, `cat`, `josd`, `owk`, `poy`, `pqpa`, `rv`, `cabh`, `pop`), while only 17 are represented in Chroma and the direct queue still has 10,930 pending pages after the latest CC expansion. Strict full processing remains zero because the expected passage denominator is unknown; section/edition outcomes remain incomplete. |
| 5 Audit | Integrity gates, held-out quality, traversal, reproducible export | Partial | Ontology-driven bounded-memory validation passed for 77,541 sections and 157,323 accepted assertions with zero failures. `reports/semantic_graph_outcomes.json` separates review/verification statuses and embeds `reports/semantic_evaluation.json`; current-snapshot re-review publishes 29 provisional semantic edges while retaining 231 candidate IDs pending/rejected. `reports/graph_clean_compare.json` reports equivalent artifacts for `build-447aad71c8f3576b`; the coverage closure gate and 42 dependency-free tests pass. Scholarly held-out quality remains pending. |

## Seed-registry expansion milestone (latest corrective batch)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Reconcile immutable inputs and staged outputs | Complete for current snapshot | `registry/manifest.json` separates 116 accepted inputs, 3,122 immutable upstream candidates, 53,822 raw discoveries, 22,762 normalized candidates, lexical/semantic/rejected/unresolved outputs, evidence and promotion decisions. `registry/README.md` documents lifecycle roles. |
| Exact evidence and checkpoint integrity | Complete for current snapshot | The current validation reports 95,197/95,197 valid spans, zero duplicate candidate IDs, matching output hash, and all required input fingerprints. Accepted output is now 116 records with an atomic, snapshot-bound promotion decision. |
| Multilingual matching and offsets | Complete for regression scope | `tests/test_pipeline.py` covers composed/decomposed IAST, common Roman spellings, Devanagari, Bengali, and hyphen/space compounds. The corrected scan uses the new normalization fingerprint. |
| Candidate classification and identity safeguards | Partial | 22,762 candidates are classified: 7,050 semantic, 15,712 lexical, 120 rejected, 6,426 unresolved/review-required, and 624 category-specific provisional recommendations. Duplicate/title/identity conflicts remain review-only. |
| Stratified quality evaluation | Provisional | `reports/candidate_evaluation.jsonl` contains 200 stratified examples; no human labels or precision/recall metrics exist yet. Frequent invalid terms and rare named entities still require adjudication. |
| Promotion boundary | Bounded provisional | Eight snapshot-bound, source-inspected approvals were published atomically as provisional accepted seeds (`accepted.jsonl` now 116). `human_reviewed` remains false; no upstream assertions or unsupported candidates were imported. |
| Genuine accepted semantic increase and graph recompilation | Complete for bounded batch; broader review pending | Streaming candidate-scoped validation passed 95,197 evidence rows for the registry batch. The current graph rebuild publishes 32 machine-verified provisional substantive triplets; no human/scholarly semantic approval is claimed, and the remaining strict relationship candidates stay in review. |

## Alias disambiguation and semantic candidate batch

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Contextual alias resolution | Complete for deterministic integrity gate | Current cache lineage contains 3,052 ambiguous mentions across 2,234 passages and 22 books. 1,301 have a unique contextual winner; 1,751 abstain. Every resolved row has a valid candidate ID, exact source span, quote, context span and passage hash. `graph/review/disambiguation_checkpoint.json` pins source/rule/output fingerprints. |
| Alias conflict preservation | Complete | Four conflicts are retained in `graph/review/alias_conflicts.jsonl`; no global substitutions are performed. The earlier user-supplied 3,255/2,386/17 snapshot is preserved separately in `reports/disambiguation_evaluation.json`. |
| Unknown-entity discovery | Complete for current corpus snapshot; promotion pending | `registry/candidate_entities.jsonl`, `registry/candidate_aliases.jsonl` and `graph/review/unknown_mentions.jsonl` contain 5,941 candidates, 12,972 aliases and 58,177 evidence mentions, all separate from accepted seeds. |
| Substantive relationship extraction | Candidate plus bounded provisional review | The current strict locality/type-gated extractor emits 219 candidates with content-valid evidence. Snapshot-bound review publishes 32 unique provisional triplets (58 candidate IDs); the prior 15,767 broad-co-occurrence run remains preserved as `semantic_relationships_raw_v1.jsonl` for audit only. |
| Incremental cache equivalence | Complete | `reports/incremental_extraction_benchmark.json` records 177.002 s cold, 19.559 s incremental and equivalent clean/cached extraction digests. `reports/graph_clean_compare.json` force-rebuilt and matched 11 semantic/event/review graph artifacts (`equivalent: true`, 501.139 s). |

## Evidence reconciliation and semantic review batch

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Promotion/discovery checkpoint reconciliation | Complete for current snapshot | `reports/registry_reconciliation.json` records 116 current accepted seeds versus the historical 108-seed discovery snapshot, preserves both hashes, and records the repaired raw-discovery hash. All eight approval IDs are present; no discovery reprocessing is required. |
| Evidence ledger deduplication | Complete and idempotent | `reports/evidence_deduplication.json` and `registry/evidence_dedup_checkpoint.json` record 222,446 input rows, 127,272 unique IDs, 95,162 exact duplicate records, 12 method-only variants, zero conflicts and zero distinct-span loss. SQLite primary-key enforcement and a reuse run were verified. |
| Contextual candidate review | Complete for bounded review batch; promotion pending | `registry/contextual_candidate_reviews.jsonl` contains 50 candidates and 392 ledger-validated evidence rows. Ten rows cover the requested Goloka, Vedāṃtas/Vedānta, Parva, Bandhu, Aṣṭaka, Mitra and Lava risk families. All recommendations remain `review_required`; no local model was invoked and no accepted classification changed. |
| Promoted-entity relationship extraction | Candidate plus bounded provisional review | The historical promoted-entity slice contains 9 strict candidates involving the 8 newly promoted entities (7 `PARENT_OF`, 1 `TEACHER_OF`, 1 `DEVOTEE_OF`), with 9/9 content-valid evidence records. The current review boundary is the separate 32-triplet machine-provisional publication; human review remains pending. |

## Actual semantic engine milestone (2026-12-14)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Ontology-driven validation | Complete for the published snapshot | `ontology_engine.py` validates domains, ranges, required evidence, passage hashes, spans/quotes and review gates. The validator uses a persistent SQLite passage index and raises explicit validation errors; it does not rely on Python assertions or a hardcoded predicate allow-list. Provisional review rows are admitted only through the explicit `allow_provisional=True` compilation exception and remain status-distinguished. |
| Speaker attribution correction | Complete for deterministic rules; review boundary retained | `reports/speaker_attribution_audit.json` records 108 accepted named formulas, 247 unresolved divine-title candidates and explicit exclusion of purport authorship, nested quotations and global Supreme Personality→Kṛṣṇa substitution. |
| Incremental/staged compilation | Complete for current snapshot | Passage extraction cache and dependency fingerprints are checkpointed. Graph compilation validates a staging directory before atomic publication and keeps `graph/.previous/` rollback snapshots. Current publication is `build-2bd053663f8a8e4d` (13 artifacts, including the staged checkpoint); `reports/graph_clean_compare.json` compares 11 content artifacts and reports `equivalent: true` (501.139 seconds). |
| Contextual semantic provider | Functional deterministic/local/hybrid comparison | `semantic_engine.py` exposes a vendor-neutral provider interface. The restored 200-passage deterministic run emitted 287 candidates, with 283 ontology/evidence-valid rows; the bounded local and hybrid runs produced zero structured model outputs and no promotions. |
| Event extraction | Functional candidate-only pilot | `graph/events.jsonl` contains 142 evidence-linked Event candidates (genealogy, instruction, battle, pastime, boon, curse and vow triggers). Event sequence is source order only; no inferred chronology or causality is promoted. |
| Meaningful traversal demonstration | Candidate and provisional paths, evidence complete | `reports/semantic_pilot_traversal.json` contains a two-hop candidate path, while `reports/accepted_semantic_traversal.json` contains a published provisional Brahmā → Nārada → Kṛṣṇa path. Every hop carries assertion IDs, canonical passage IDs, exact quotes and review status. |
| Semantic evaluation | Not yet measurable | `reports/semantic_pilot_evaluation.json` and `reports/semantic_pilot_evaluation.jsonl` are structured review sets, but no independently adjudicated labels exist; precision/recall are intentionally null. |

## Open-world audit and endpoint-correction batch (2026-12-14)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Immutable audit reconciliation | Complete for this audit snapshot | `reports/semantic_relationship_excerpt_audit.json` binds all 207 rows to 207 complete local passages. The project and Downloads copies are byte-identical (`DA911652…F56B9D`); the historical candidate hash `f39ad2…` differs from the current strict snapshot `4a875457…`, so 185 IDs match, 22 are absent and 34 current IDs are unaudited. Triage remains 70/88/49 with zero approvals. |
| Open-world endpoint discovery | Complete for bounded deterministic pass | `graph/candidates/open_world_relationships.jsonl` contains 22 pending corrections (16 `PARENT_OF`, 6 `DEVOTEE_OF`) over 19 candidate identities. Exact source spans are retained; no nearest-seed substitution or accepted promotion occurs. |
| Candidate graph integration | Complete for current publication | Published manifest `build-e7065f7a27bb2c23` records 11,986 candidate assertions, 22 open-world relationship candidates and 19 open-world entity candidates. Accepted graph counts remain 58,479 entities and 117,094 assertions. |
| High-value contextual reclassification | Complete for review artifact | `registry/contextual_reclassifications.jsonl` preserves 77 distinct candidate IDs across 12 requested surfaces, proposes 11 Personality and 1 Place groups, validates 416/416 exact mentions and records 41 existing PhilosophicalConcept conflicts. No IDs were merged or promoted. |
| Local model evaluation on audit contexts | Executed, quality-unqualified | `reports/open_world_local_model_pilot.json` records actual offline GPT-2 execution over 100 complete contexts: 567.981 s total, 27.707 s load, 0 structured JSON outputs, 100 unparsed outputs, 0 promotions. |
| Clean/incremental reproducibility | Complete for current candidate artifacts | `reports/graph_clean_compare.json` includes both open-world files and reports `equivalent: true` after a 501.024 s forced comparison; all staged graph validation gates passed. |
| Tests | Complete for implemented batch | 31 dependency-free tests pass, including grammatical parent recovery, missing-parent recovery and nearest-seed devotion correction. |

## Groq provider integration batch (2026-12-14)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| OpenAI-compatible provider | Implemented, not remotely activated | `groq_semantic.py` supports Groq base URL/model/reasoning effort, structured JSON prompts, appositive/nested genealogy instructions, inverse-predicate normalization, unknown-entity candidates and exact evidence checks. `semantic_engine.py` and `pipeline.py` expose the provider without replacing deterministic extraction. |
| Credential/configuration inheritance | Blocked in coding process | `reports/groq_provider_status.json` records `GROQ_API_KEY` absent, SDK available (`openai 2.36.0`), default model/base URL and zero request/token usage. Credentials were not printed or persisted. Canonical calls additionally require `GROQ_REMOTE_PROCESSING_AUTHORIZED=true`, `GROQ_ZERO_COST_CONFIRMED=true` and `GROQ_MAX_AUTHORIZED_USD=0`. |
| Quota-aware caching/checkpoints | Implemented, no remote requests | `cache/groq/checkpoint.json` and the request-ledger design record requests, cache hits, token usage, rate headers, bounded retries and quota exhaustion. The blocked semantic command made zero requests and did not replace candidate files. |
| Synthetic/held-out benchmark | Plan and prior evidence recorded | `reports/groq_benchmark.json` separates four development and two held-out synthetic cases, supports 120B/20B and low/medium configurations, and records the owner-reported 6/6 structured, 5/6 correct, 0 false-positive, 2,189-token benchmark. No new remote benchmark was run while credentials were absent. |
| Graph compilation boundary | Implemented | If a permitted Groq batch produces candidates, `pipeline.py` stages them under `graph/candidates/`, pins hashes/counts in the manifest, and never matches them to the deterministic review ledger. No Groq candidate was accepted in this batch. |
| Tests | Complete for provider mechanics | 35 dependency-free tests pass, including mocked SDK batching/cache behavior, inverse predicate normalization, exact evidence validation and the explicit zero-cost gate. |

## Semantic engine integration correction (2026-12-15)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Common candidate validation | Implemented | Deterministic, Groq and Hugging Face rows call `ontology_engine.validate_candidate_rows()`; structural diagnostics are distinct from semantic review, and invalid/unresolved rows remain audit-only. |
| Defect regressions | Complete | Empty `[0,0]` evidence, inverse endpoint metadata, standalone model entities, invalid parent-child endpoint types and passage-level concept/location checks are covered by the 64-test offline suite. |
| Provider configuration propagation | Implemented, gated | `semantic_engine.run()` and `pipeline.py` pass remote permission, zero-cost confirmation, model, reasoning, batch, token and processing limits. Default deny and provider environment gates remain enforced. |
| Ontology-derived extraction schema | Implemented | Groq schema and predicate normalization derive canonical predicates from `ontology.json`; structural hierarchy predicates remain deterministic. Concept/practice passage subjects and `OCCURRED_AT` type gates are supported. |
| Hybrid provider | Implemented, remote blocked | Hybrid now runs deterministic prioritization plus Groq open-world coverage. Historical GPT-2 reports remain available but are not invoked by hybrid. Current run is blocked by missing credentials/authorization. |
| Passage-level evaluation | Implemented, unqualified | `reports/semantic_passage_evaluation_set.jsonl` stores stable passage IDs and source-linked provisional entity/relationship/event inventories. Qualified labels and precision/recall remain null. |
| Cumulative publication | Verified offline | Historical Groq replay made zero requests and retained 8 proposals; existing merge tests verify successful rows survive failed/empty batches. No model assertion was promoted. |
| Current measurable batch | Complete offline | Deterministic 100-passage pilot: 193 candidates, 189 structurally/evidence-valid, 37 event nodes, 6 unresolved mentions; Groq side blocked, 0 new requests. |

### Post-integration verification (2026-12-14)

The safety-gated provider status, benchmark plan and blocked ten-passage
semantic run were regenerated after adding the explicit zero-cost confirmation
gate. `GROQ_API_KEY` is still absent from the coding process; the
OpenAI-compatible SDK is available (`2.36.0`), and request/token/cost totals
remain zero. A clean build comparison remains equivalent (`true`) for the
published snapshot `build-d2027a3f0e0aedee`; validation checked 58,309 passages
and 117,094 accepted assertions with zero failures. Thirty-five dependency-free
tests pass.

## Batch 1 acceptance

- Official English book catalog is versioned and transcripts/letters are excluded.
- One real verse page and one real prose page are ingested with raw and text hashes, anchors, source order, section types, and local-only rights policy.
- Accepted graph contains only validated structural edges and exact title references with verified source spans.
- Build and validation commands pass on the pilot.

## ChromaDB milestone acceptance

- `reports/googleplugin_audit.json` records the `GooglePlugin.lnk` resolution, source database hash, supporting files inspected, and read-only/no-reindex decisions.
- Read-only SQLite import of all 43,372 records and all 14 collections.
- Original document text and metadata retained in the local-only Chroma record registry.
- Core Verse records split into translation and synonyms; purport context split where the delimiter is reliable and unresolved otherwise.
- Stable canonical references and reconstructed URLs are marked separately from verified direct URLs.
- Duplicate and conflict reports are explicit; current import reports zero duplicate records and zero content conflicts.
- Checkpoint reconciliation reports 700/700 BG and 14,090/14,090 SB individual verse IDs.
- Explicit legacy `source_ref` metadata is retained on normalized passages and compiled into 313 structured cross-book references (324 total explicit work references including direct title references).
- Re-importing the same source database reproduced the record, normalization, conflict, and checkpoint counts before compilation.

## Next batch

Continue bounded queue batches for the incomplete books, obtain qualified review for the provisional registry and semantic pilot queues, add negative and held-out examples, verify reconstructed URLs/editions selectively, and acquire remaining sections only when authorized source access is needed. Do not promote the current 7,139 unresolved/review-required registry candidates, the 15,061 broad graph candidates or the 193 contextual pilot candidates without evidence-based review. Historical counts in this row are retained in the phase ledger above.

## Semantic engine integration milestone (2026-12-14)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Strict relationship compiler integration | Complete for current snapshot | `pipeline.py` invokes `semantic_relationships.run()` during compilation, carries 219 strict candidates into the candidate graph, and publishes 32 unique provisional triplets only when their endpoints are observed. Manifest and checkpoint fingerprints bind corpus, registry, ontology, candidate snapshot and review artifacts. |
| Review lifecycle and stale-decision reconciliation | Complete for current snapshot | `graph/review/relationship_review_decisions.jsonl` has 59 current-snapshot ledger rows. The former `DEVOTEE_OF`→`jnana` nearest-mention approval was superseded by an explicit rejection; `accepted_relationships.jsonl` deduplicates 32 triplets while retaining 26 supporting evidence spans. `human_reviewed` remains false. |
| Synthetic semantic failure regression coverage | Complete | 28 tests pass, including negated parent/devotion, nested friend-of-son, instruction-vs-teacher, reversed qualifier direction and reported-speaker safeguards. |
| Local contextual model execution | Executed, not quality-qualified | GPT-2 ran locally from the cached snapshot over 100 bounded contexts in 263.559 seconds (CPU-only; observed working set ~1,880.6 MB), with zero structured outputs and zero model-supported/provisionally accepted rows. A second hybrid-side run (276.619 seconds) is preserved in `reports/local_model_semantic_pilot_history.json`; no source text was transmitted. |
| Deterministic/local/hybrid comparison | Complete for bounded pilot | `reports/semantic_hybrid_pilot.json` records a 100-context hybrid run: deterministic side 193 candidates, local side zero structured outputs/support, zero hybrid promotions. The canonical 200-context deterministic artifacts were restored afterward. |
| Published semantic traversal | Complete for provisional demonstration | `reports/accepted_semantic_traversal.json` shows Brahmā → Nārada → Kṛṣṇa through two published provisional edges; each hop retains a canonical passage ID, exact quote/span and machine verification status. |
| Clean/incremental equivalence | Complete for current artifacts | `reports/graph_clean_compare.json` compares 18 content artifacts, including the semantic-production candidate files, reports `equivalent: true`, and records 566.842 seconds for the forced pass. Historical passage-cache benchmark remains 177.002 seconds cold vs 19.559 seconds incremental (9.05×). |
| Definition of done | Incomplete | Catalog acquisition, rights/edition verification, qualified semantic adjudication, independently labeled evaluation and event chronology remain open; see `blockers.md`. |

## Recovery reconciliation milestone (2026-12-15)

| Acceptance criterion | Status | Evidence |
|---|---|---|
| Reconcile supplied ChatGPT readings against the authoritative ledger | Complete | `reports/chatgpt_recovery_import.json` records 1,496 matching readings/manifests, 10 prior valid overlaps, 1,486 missing imports, 36 retryable tasks and zero hash/task/passage mismatches. |
| Candidate persistence before task completion | Complete | Recovery adapter publishes through `task_exchange.import_results`, appends raw/validated/proposal artifacts, then closes all five per-passage task rows. The interrupted first attempt was recovered idempotently. |
| Bounded import and restart safety | Complete | Fixed 100–250-row windows under `cache/in_agent_semantic/chatgpt_recovery/`; five post-benchmark batches plus recovered prior artifacts completed all 1,486 missing rows without extraction reruns. |
| Materialization performance | Complete | `SemanticMaterializationContext` loads registries once and bulk-materializes each batch. The 200-row benchmark improved from 294.673s to 13.852s (21.27x); progress is emitted every 25 validations. |
| Cumulative passage completion | Complete for this recovery bundle | 1,712 completed passage groups in the live ledger; 3,664 distinct groups total. The supplied 1,702 expectation used a stale 206 baseline; live baseline was 226. |
| Accepted graph promotion | Preserved | Accepted graph and substantive assertions were not modified; all recovered outputs remain candidate-only with promotion disabled. |

## Ingestion performance and queue expansion (2026-12-15)

| Acceptance criterion | Status | Evidence |
|---|---|---|
| Stop redundant extraction/import work | Complete for imported bundles | Recovery import is task/result/hash indexed; the 1,496-row recovery bundle and the separate 500-row bundle were reconciled without new inference. |
| Benchmark existing readings at 10/100/500 | Complete | `reports/chatgpt_ingestion_benchmark.json` profiles 10, 100 and 500 rows using production validation/materialization and temporary candidate writes; 500 rows complete in 4.207s excluding shared source loading. |
| Import 500 existing readings | Complete | `reports/chatgpt_next500_import.json` records 500/500 valid rows, 14.753s wall time, 1,095 entities, 145 relationships and 78 events, with five task rows closed per passage. |
| Eliminate repeated corpus/registry initialization | Complete | `task_exchange.import_results` accepts shared passage/completed-task indexes and a reusable `SemanticMaterializationContext`; `in_agent_semantic_production.py` indexes chapter context rows once. |
| Prepare non-overlapping ChatGPT work | Complete for next batch | `data/ChatGPT/chatgpt_next_500_manifest_2.jsonl` contains 500 balanced BG/SB/CC tasks and excludes all previously indexed ChatGPT/result task IDs. |
| Avoid unnecessary graph/release work | Complete for this sprint | No full graph compilation, remote inference or full regression suite was run; targeted importer/materializer tests passed 37 tests. |

## Hugging Face CPU inference engine batch (2026-12-14)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Official Space instructions and skill | Complete | `https://huggingface.co/new-space/agents.md` was read; the official `huggingface-spaces` skill is installed centrally at `C:\Users\vedan\.agents\skills\huggingface-spaces`. |
| Account eligibility | Blocked before creation | `reports/hf_space_eligibility.json` records authenticated account `vedantrupwal`, `isPro=false`, an authorized private CPU Basic duplication attempt returning HTTP 403, and no billing action. |
| Isolated llama.cpp Space package | Complete locally | `hf-space/` contains Dockerfile, runtime-configurable Qwen GGUF selection, authenticated `/health`, `/v1/models`, `/v1/chat/completions`, JSON-schema grammar support, one-request concurrency and restart-safe model download. |
| Existing Pandit Space audit | Complete, unchanged | `vedantrupwal/Ask-The-Pandit` remains running on Docker CPU Basic; its source contract was inspected read-only. |
| Knowledge-graph provider adapter | Complete, remote inactive | `hf_space_semantic.py` is integrated through `semantic_engine.py` and `pipeline.py`; it preserves cache, evidence, candidate-only review and deterministic fallback. |
| Synthetic benchmark and connectivity | Blocked by deployment eligibility | `hf_space_benchmark.py` is ready; no remote call or model download was attempted. `reports/hf_space_semantic_batch.json` records zero requests/tokens/cost. |

## Historical semantic restoration and shared compiler (2026-12-15)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Historical 29-edge reconciliation | Complete for current inputs | `python pipeline.py relationship-reconcile` compares the clean-compare rollback snapshot with 262 current strict candidates, current evidence, accepted entity types and the review ledger. All 29 rows classify `supported_eligible`; none has changed evidence, endpoints or ontology. |
| Publication/migration repair | Complete | The pre-repair published snapshot contained 0 of the 29 historical triplets. The normal incremental compiler now publishes 35 machine-verified provisional semantic assertions (29 recovered historical rows plus 6 other retained approvals), with exact evidence and 0 validation failures. |
| Dependency fingerprints | Complete | Candidate content, source hash/span/quote, endpoint identities, ontology and review-policy fingerprints are stored. The review ledger selector now follows explicit supersession chains despite sorted JSONL; the current 35 accepted rows report `approval_dependency_status=match`. |
| Unrelated corpus regression | Complete | The reconciliation report checks all 29 eligible historical candidates against a synthetic unrelated passage addition; 29/29 dependency hashes remain unchanged and no approval is removed. |
| Portable worker compiler boundary | Integrated, no worker rows available | `task_exchange.import_results()` writes validated candidate-only relationship/entity/event artifacts. `pipeline.py build`/`build-incremental` now consumes those artifacts and records counts/hashes without automatic promotion. `reports/portable_worker_compiler_integration.json` accurately records zero imported rows in this snapshot. |
| Current published baseline | Complete and validated | 77,701 passages; 77,871 entities; 157,652 accepted assertions; 35 substantive semantic assertions; 262 strict candidates; 26 open-world relationship candidates; 142 event candidates; 2,498 unresolved mentions; 0 graph validation failures. |
| Regression tests | Complete | `python -m pytest -q tests` passes 98 tests, including ledger supersession, historical reconciliation and portable compiler boundary checks. |

The Groq provider was not called in this coding process: `python pipeline.py groq-status`
reports credentials/gates absent, lifetime ledger 6 requests and 17,936 tokens, and
current-run usage 0. The owner-generated live pilot remains separate and candidate-only.

## Semantic production using Viśvarūpa hypotheses (2026-12-15)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Contextually review 50 corroborated upstream entity candidates | Complete for bounded machine-review batch | `registry/upstream_entity_reviews.jsonl` contains 50 individual decisions grounded in exact local passage spans and excerpts. Results: 23 locally supported candidates, 6 source-supported type corrections, and 21 ambiguous identity cases. `human_reviewed:false`; accepted registry unchanged. |
| Evaluate 50 upstream relationship hypotheses locally | Complete for bounded hypothesis batch | `graph/candidates/upstream_relationship_hypotheses.jsonl` records 50 hypotheses with upstream provenance separated from local evidence. Results: 1 matching local candidate, 38 co-occurrence-only/ambiguous, 6 negated-or-ambiguous and 5 absent. Zero upstream edges imported or promoted. |
| Direct source extraction batches | Complete for BG, SB and CC bounded batches | `graph/candidates/direct_agent_bg.jsonl`, `direct_agent_sb.jsonl` and `direct_agent_cc.jsonl` record 25 passages per book read through the existing deterministic extractor and exact evidence validator. Consolidated candidate view contains 55 evidence occurrences representing 33 unique normalized triplets (53 unique semantic triplets when unioned with the current published semantic set), with all 55 evidence rows validating exactly, plus one genuinely unrepresented `Virāḍrāja` entity surface; all remain pending review. |
| Common candidate lifecycle and checkpointing | Complete candidate-only boundary | `graph/candidates/semantic_production_relationships.jsonl`, `semantic_production_entities.jsonl` and `reports/semantic_production_checkpoint.json` bind passage hashes, method/version and completion state. The final clean comparison published these artifacts in snapshot `build-79afd1e22a9880d0`, recorded 55 relationship/1 entity candidates and promoted none; validation passed with 0 failures. |
| Semantic graph growth | Deliberately not promoted | Existing 35 provisional accepted semantic assertions and 13 Groq candidate rows were preserved. New production rows require qualified review and a subsequent snapshot-bound compiler pass. |

## Actual in-agent semantic extraction (2026-12-15)

| Acceptance criterion | Status | Evidence / next action |
|---|---|---|
| Stop deterministic relabeling | Complete for this milestone | `in_agent_semantic_production.py` contains bounded, manually authored interpretations for 36 exact Vedabase passages. `deterministic_extractor_used:false`, `source_read_directly:true`, and `remote_inference_used:false` are persisted in every raw result. |
| Use Viśvarūpa workqueue guidance | Implemented as a local Vedabase adaptation | Tasks and results reference `visvarupa/workqueue/EXTRACTION_SPEC.md` and record `workflow_spec_version: itihasa-v1-adapted-to-vedabase-english`. Exact local source hashes/spans are used; Sanskrit-only loci are not fabricated. |
| Bounded BG/SB/CC batches | Complete | First run `run:in-agent:5494afbb2862b34a6bb98f40` read 10 BG + 10 SB + 10 CC passages; second run `run:in-agent:68b08c3acca8c99aad379491` read a different 2 + 2 + 2. `reports/in_agent_semantic_runs.jsonl` preserves both run summaries. |
| Task advancement | Complete | `cache/in_agent_semantic/task_ledger.jsonl` contains five task identities per passage (180 completed). The second run selected different pending passages; a subsequent run returned `no_pending_tasks` without reprocessing. |
| Raw-before-validation and deterministic validation | Complete with two audit-only relation flags | `graph/candidates/in_agent_semantic_raw_results.jsonl` contains 36 structured source-reading results; `in_agent_semantic_validated_results.jsonl` records validation; all 36 passed task/source/hash/evidence checks. Relation-level ontology validation accepts 15/17 rows and retains 2 explicitly invalid rows as audit-only. |
| Candidate lifecycle integration | Complete, candidate-only | `graph/candidates/in_agent_semantic_relationships.jsonl` has 17 relation candidates, `in_agent_semantic_entities.jsonl` 84 evidence-bearing candidate/mention rows and `in_agent_semantic_events.jsonl` 27 events. The compiler stages and fingerprints all three; accepted assertions were not changed. |
| Novelty accounting | Complete for bounded runs | Run history compares strict, open-world, historical, Groq and prior-production layers. Across the second run it records 3 genuinely new triplets, 1 newly discovered surface (`Ācāryaratna`) and 2 resolved surfaces; unsupported ontology ideas remain proposals. |
| Direction/evidence/type/ordinal repairs | Complete for reproduced defects | Asymmetric reversal and wrong-passage evidence are rejected; empty/zero-span evidence fails; nearby location words no longer retype personalities; ordinal endpoint `Third` is excluded from open-world entities. 107 regression tests pass. |
| Semantic promotion | Not authorized | 15/17 in-agent relations are structurally valid; 2 remain audit-only because the existing ontology rejects a `SpiritualPractice` causal domain and a `DivineManifestation` parent range. No model/agent row is promoted automatically. |
## Continuous in-agent semantic production (2026-12-15)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Historical interpretations externalized | Complete | `data/in_agent_semantic/historical_results.jsonl` stores the original 36 results; production code no longer contains a hardcoded interpretation list. |
| Dynamic resumable chapter selection | Complete for bounded target | `data/in_agent_semantic/selection_config.json` drives priorities; `cache/in_agent_semantic/task_ledger.jsonl` binds five objective tasks per passage and recovers stale claims. |
| Source-grounded in-agent extraction | Complete for 100 additional passages | 100 unique new passages were read from the local corpus: 40 BG, 30 SB and 30 CC. `reports/in_agent_semantic_runs.jsonl` preserves the 22 run records and retries. |
| Evidence validation and retry lifecycle | Complete for this batch | `graph/candidates/in_agent_semantic_validated_results.jsonl` contains 136 consolidated rows; final repair imported 136/136 valid rows after retrying evidence/type failures. |
| Candidate-only boundary | Complete | Consolidated artifacts contain 37 relationship rows, 433 entity-evidence rows and 130 event rows; accepted assertions were not changed. |
| Novelty and nested-result handling | Complete for bounded run | Nested candidate layers are read; duplicate, additional-evidence and new claims are separated; predicate variants are not treated as contradictions. |
| Incremental compilation and validation | Complete | `pipeline.py build-incremental` published snapshot `build-e93a79dd95b876ca` with `compile_mode: incremental_extraction_cache`; `reports/graph_validation.json` passed 157,652/157,652 assertions with zero failures. Candidate manifest counts are 37 in-agent relationships, 433 entities and 130 events; accepted counts are unchanged. |
| Regression suite after final repair | Complete | `python -X utf8 -m pytest -q tests` passed 108 tests in 40.22 seconds. |
| Definition of done | Incomplete | Qualified semantic adjudication, independent gold evaluation, acquisition/rights verification and event chronology remain open; see `blockers.md`. |

## Continuous semantic production sprint (2026-12-15)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Complete currently claimed readings | Complete for bounded sprint | 90 new distinct local Vedabase passages were read and imported; cumulative raw/validated in-agent results are 226 distinct passages. All remain candidate-only. |
| Source/hash/array validation | Complete for current results | All 226 consolidated results passed current-passage hash validation and required list-valued `entities`, `relationships` and `events` arrays. Sanskrit-only and citation-only rows are explicit no-claim readings. |
| Retry and publication lifecycle | Complete for sprint | 9 failed import attempts were corrected through 9 successful retries; candidate artifacts are published before task completion and writes are atomic/idempotent. No final failed result remains in the consolidated set. |
| Novelty accounting | Complete for sprint | Current-task IDs are excluded from the pre-import comparison. New readings produced 36 distinct relationship triplets, 234 distinct normalized entity surfaces and 69 event candidates; persisted novelty reports classify 35 triplets as genuinely new, 2 as confirmed existing, 2 as additional evidence and 5 as reused interpretations. |
| Candidate materialization | Complete, candidate-only | Repair manifest reports 76 relationship rows, 843 importer-counted entities and 199 events; physical entity artifact has 852 rows including 9 retained historical audit rows. No promotion authorization was granted. |
| Incremental compilation | Complete and validated | `build-incremental` published `build-fff2c6474a6ae2b8`; 77,701 passages, 77,871 entities and 157,652 accepted assertions validate with zero failures. Accepted graph counts are unchanged. |
| Regression verification | Complete | `python -X utf8 -m pytest -q tests` passed 111 tests in 51.56 seconds. |
| 500-passage exploration target | Incomplete | 226 distinct passages are complete; 3,438 claimed passage groups remain queued for bounded future batches. |

## Production assignments and acquisition (2026-12-16)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Five independent ChatGPT manifests | Complete | `data/ChatGPT/chatgpt_production_manifest_001.jsonl`–`_005.jsonl` contain 2,500 unique 500-row assignments; each is 250 BG/250 SB and has task/source/ontology/prompt/context metadata. Remaining synonym/original/transliteration/chapter-summary sections were used only as an explicit lower-priority fallback after the configured prose/purport/translation queue was claimed. |
| Assignment non-overlap ledger | Complete | `data/ChatGPT/chatgpt_assignment_ledger.jsonl` covers the five new assignments plus the pre-ledger next-500 assignment (3,000 unique passages, zero cross-assignment overlap, zero source-hash mismatches). |
| Reconcile historical readings | Complete | `reports/chatgpt_readings_reconciliation.json` finds 2,049 unique valid staged readings, 1,496 duplicate rows, zero eligible missing imports and zero hash mismatches; no semantic extraction was repeated. |
| Independent canonical acquisition | Complete for bounded batch | Existing crawl processed 100 pages, added 2,300 sections, reached 80,001 local passages and left 10,836 pending queue items with zero failures (`corpus/checkpoint.json`). Graph compilation was intentionally deferred. |
| Contextual identity review groups | Complete for review artifact | `registry/contextual_identity_review_groups.jsonl` consolidates 2,504 unresolved mentions into four multi-candidate alias groups over 1,922 passages; all exact spans/hashes validate locally and promotion remains disabled. |
| 5,000-reading milestone | In progress | 2,212 passage groups are completed in the authoritative ledger. The five 500-row assignments are prepared for future ChatGPT readings; import each returned bundle through the optimized validator/materializer before closing tasks. |

## Acquisition and graph publication follow-up (2026-12-16)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Independent canonical acquisition | Complete for this bounded batch | `corpus/checkpoint.json` records 100 processed pages, 765 new navigation items, 2,582 new sections, 794 completed pages, 85,154 passages, 11,401 pending and zero failures; measured runtime 994.45 seconds. |
| Incremental seed discovery | Complete for this batch | `reports/seed_discovery_incremental.json` records 2,582 selected new passages, 1,156 merged candidate rows, 116 new candidate records and 5,158/5,158 valid evidence checks; no existing passage IDs were rescanned. |
| Registry classification and integrity | Complete for current registry | 23,690 normalized candidates, 7,925 semantic candidates, 7,266 unresolved/review-required candidates; `seed_registry_validation.json` reports 100,823 valid evidence checks, zero invalid evidence and zero duplicate candidate IDs. |
| Contextual identity review | Complete for current unresolved index | Four multi-candidate groups, 2,961 validated mentions, zero invalid spans/hashes and `promotion_authorized:false`; no global alias substitution was performed. |
| Incremental graph publication | Complete and validated | Snapshot `build-febabac2edc85ef6` is bound to corpus hash `1e337ff2…`; 85,324 entities, 260,490 mentions, 173,980 accepted assertions, 17,874 candidates and 142 events validate with zero failures. |
| Rights-aware portable export | Complete for current snapshot | `python export_graph.py` produced `reports/graph_export_manifest.json` with 11 artifact hashes; conversion and rights constraints are documented in `docs/graph-export.md`. |
| Goals compliance | Incomplete by design | `reports/goals_compliance_audit.json` reports 6 complete, 1 partial and 3 incomplete gates. Full catalog closure and qualified semantic review remain blockers; no completion claim is made. |

## Historical ChatGPT import and milestone (2026-12-16)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Reconcile staged readings before extraction | Complete | The final read-only audit reports 6,049 unique staged task IDs, 1,496 duplicate rows, zero eligible missing imports and zero current-source-hash mismatches. |
| Recover missing batch manifest | Complete | `reconstruct_chatgpt_manifest.py` rebuilt `data/ChatGPT/chatgpt_batch6_500_manifest_reconstructed.jsonl` from 500 exact authoritative task rows; no IDs were missing or duplicated. |
| Bulk import existing readings | Complete | Eight 500-row bundle reports (`reports/chatgpt_batch{6,7,8,9,10,11,12,14}_import.json`) record 4,000 validated imports, zero rejects, and publication before task closure in bounded 200/200/100 batches. |
| 5,000 distinct validated-reading milestone | Complete | `reports/semantic_production_checkpoint.json` records 6,212 completed passage groups and `remaining_to_target: 0`; assignments are not counted as completion. |
| Candidate-only semantic boundary | Preserved | Imports add review-only artifacts; accepted assertions remain 173,980 and no model/ChatGPT assertion was promoted automatically. |
| Post-import graph consistency | Complete and validated | Snapshot `build-26d7f28f2da6becd` stages 18,467 candidates and validates 173,980 accepted assertions with zero failures. |

## Continued acquisition after milestone (2026-12-16)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Independent canonical acquisition | Complete for this bounded batch | 100 pages, 949 new navigation items, 2,811 new sections, 994.60 seconds, zero failed pages; checkpoint: 894 completed pages, 87,965 passages, 12,250 pending. |
| Incremental discovery and registry | Complete for this batch | 2,811 new IDs scanned; 1,286 candidate rows merged; 5,596/5,596 evidence checks valid; 23,848 normalized candidates; registry validation 101,751/101,751 valid. |
| Incremental graph publication | Complete and validated | Snapshot `build-53cf899d77161dbf` contains 88,135 entities, 266,556 mentions, 179,643 accepted assertions and 18,731 candidates; all 179,643 accepted assertions validate. |
| 5,000-reading milestone | Complete | The live production checkpoint remains 6,212 distinct completed passage groups with `remaining_to_target: 0`; prepared assignments are not counted. |
| Full goals definition of done | Incomplete | Catalog closure, strict denominator reconciliation, rights/edition scope and qualified held-out semantic evaluation remain explicit blockers in `reports/goals_compliance_audit.json`. |

The refreshed compliance audit has 7 complete gates and 3 incomplete gates;
the canonical-corpus gate is complete for the current 87,965-passage snapshot
because the checkpoint count, graph count, corpus hash and hard validation all
agree. This does not imply full catalog completion or semantic adjudication.

## SPL closure and continued acquisition (2026-12-16)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Work-filtered canonical acquisition | Complete for bounded batch | SPL crawl processed 66 pages, added 10,452 passages in 656.00 seconds, and had zero failures. `corpus/checkpoint.json` now records 106,413 passages, 1,137 completed pages and 13,416 pending queue items. |
| Inventory reconciliation | Complete for current checkpoint | `reconcile_inventory.py` reports 24 imported/complete-candidate works and 3 pending; 24 works are navigation-closed. Strict full denominators remain unknown. |
| Incremental seed discovery | Complete for new source delta | 15,350 new passage IDs selected; 2,645 candidate rows merged; 1,123 new candidate identities; 12,452/12,452 evidence checks valid. No unrelated passages were rescanned. |
| Registry integrity and review groups | Complete for current registry | 25,123 normalized candidates; 107,720/107,720 valid evidence checks; zero duplicate IDs; four contextual review groups with 3,207 validated mentions; promotion remains disabled. |
| Incremental graph publication | Complete and validated | Snapshot `build-b1c470823cad2769` contains 106,583 entities, 304,922 mentions, 217,455 accepted assertions and 20,725 candidate assertions. All 217,455 accepted assertions validate with zero failures. |
| 5,000-reading milestone | Complete | `reports/semantic_production_checkpoint.json` records 6,212 distinct completed reading groups and `remaining_to_target: 0`; prepared manifests are excluded from the count. |
| Full goals definition of done | Incomplete | `reports/goals_compliance_audit.json` reports 7 complete and 3 incomplete gates: catalog closure, qualified semantic evaluation, and rights/edition scope. |

## Bhagavad-gītā acquisition follow-up (2026-12-16)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Work-filtered canonical acquisition | Complete for bounded batch | BG crawl processed 100 pages in 985.06 seconds, reported 498 additions and zero failures; checkpoint reconciles to 106,906 passages, 1,237 completed pages and 13,316 pending queue items. |
| Incremental seed discovery | Complete for new source delta | 493 new passage IDs selected; 511 candidate rows merged; 44 new candidate identities; 1,899/1,899 evidence checks valid. |
| Registry integrity and contextual review | Complete for current registry | 25,167 normalized candidates; 107,899/107,899 valid evidence checks; zero duplicate IDs; five contextual groups with 3,415 validated mentions; no promotion. |
| Incremental graph publication | Complete and validated | Snapshot `build-08afcac6e9eb3a67` contains 107,076 entities, 306,451 mentions, 218,445 accepted assertions and 20,833 candidate assertions; all accepted assertions validate with zero failures. |
| Production target | Complete | 6,212 distinct completed reading groups remain in the authoritative checkpoint, above the 5,000 target. |
| Full goals definition of done | Incomplete | Audit remains 7 complete / 3 incomplete: catalog/denominator closure, qualified semantic evaluation and rights/edition scope. |

## Śrīmad-Bhāgavatam acquisition follow-up (2026-12-16)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Work-filtered canonical acquisition | Complete for bounded batch | SB crawl processed 100 pages in 995.50 seconds, discovered 3,817 navigation items, added 4,049 reported passages and had zero failures; checkpoint: 110,955 passages, 1,337 completed pages, 17,033 pending. |
| Incremental seed discovery | Complete for new source delta | 4,049 new passage IDs selected; 1,570 candidate rows merged; 102 new candidate identities; 6,901/6,901 evidence checks valid. |
| Registry integrity and contextual review | Complete for current registry | 25,269 normalized candidates; 108,764/108,764 valid checks; zero duplicate IDs; five contextual groups with 3,432 validated mentions; no promotion. |
| Incremental graph publication | Complete and validated | Snapshot `build-9945e3217841b07e` contains 111,125 entities, 313,951 mentions, 226,550 accepted assertions and 21,061 candidate assertions; all accepted assertions validate with zero failures. |
| Production target | Complete | 6,212 distinct completed reading groups remain in the authoritative checkpoint, above the 5,000 target. |
| Full goals definition of done | Incomplete | Catalog/denominator closure, qualified semantic evaluation and rights/edition scope remain open. |

## ChatGPT batches 6–14 reconciliation (2026-12-16)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Batch-14 importer execution | Complete, idempotent | Normal importer run against the supplied batch-14 readings/manifest returned 500 valid-completed duplicates, 0 eligible missing imports, and did not modify the accepted graph. |
| Batch range reconciliation | Complete with missing source bundle | `reports/chatgpt_batches_6_14_reconciliation.json` accounts for 4,500 manifest passages, 4,000 supplied readings, and 500 missing batch-13 readings. |
| Cumulative completed passage count | 6,212 authoritative | The live result ledger contains 6,212 valid-completed distinct tasks. The requested 6,712 count cannot be reached until batch-13 readings are supplied. |
| Candidate-only boundary | Preserved | All imported ChatGPT rows remain candidate/review artifacts with `promotion_authorized:false`; no semantic assertion was promoted. |

## Bhagavad-gītā queue closure and incremental publication (2026-12-16)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Bounded canonical acquisition | Complete for BG queue | 82 queued pages processed, 403 passages added, zero failed pages, zero malformed/recovered delta records; checkpoint now has 1,719 completed pages, 16,651 pending and 112,838 passages. |
| Incremental discovery and registry | Complete for new source delta | 398 new passage IDs selected; 410 candidate rows merged; 26 new candidate identities; 1,548/1,548 evidence checks valid; 25,395 normalized candidates and 8,692 review-required identities. |
| Contextual identity review | Complete for current registry | Five review groups contain 3,606 validated mentions; no automatic merge or promotion. |
| Incremental graph publication | Complete and validated | Snapshot `build-9cc87f13f8eb04ea` contains 113,008 entities, 319,427 mentions, 230,345 accepted assertions and 21,555 candidate assertions; all accepted assertions validate with zero failures. |
| Derived artifacts | Complete | Coverage, graph export, production checkpoint, acquisition report and goals compliance audit refreshed. |
| Full goals definition of done | Incomplete | SB/CC queues and strict catalog denominators remain open; qualified independent semantic evaluation and rights/edition scope are still required. |

## Post-reconciliation source publication (2026-12-16)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| New BG source delta processed | Complete for bounded delta | 495 newly acquired passages were selected by manifest/hash identity, 523 candidate rows merged, 1,964 evidence checks passed, and no completed passage was rescanned. |
| Incremental graph consistency | Complete and validated | Snapshot `build-af5d310140137df0` matches the 111,450-passage corpus hash; 227,545 accepted assertions validate with zero failures. |
| Derived artifact refresh | Complete | Coverage, graph export, production checkpoint and goals audit now reflect the current source/graph state. |
| Batch-14 semantic import | Complete, no-op on rerun | The supplied 500 readings remain valid-completed and candidate-only; no duplicate candidates or accepted-graph changes were introduced by the reconciliation run. |

## Śrīmad-Bhāgavatam acquisition follow-up (2026-12-16)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Bounded canonical acquisition | Complete for bounded SB batch | 100 pages processed, 3,988 navigation items discovered, 4,340 passages added, zero failed pages and zero malformed/recovery records; checkpoint now has 1,819 completed pages, 20,539 pending and 117,178 passages. |
| Incremental discovery and registry | Complete for new source delta | 4,340 new passage IDs selected; 1,519 candidate rows merged; 115 new candidate identities; 6,760/6,760 evidence checks valid; 25,510 normalized candidates and 8,803 review-required identities. |
| Contextual identity review | Complete for current registry | Five review groups contain 3,616 validated mentions; no automatic merge or promotion. |
| Incremental graph publication | Complete and validated | Snapshot `build-4a036c4ca09dc92b` contains 117,348 entities, 326,435 mentions, 239,029 accepted assertions and 21,757 candidate assertions; all accepted assertions validate with zero failures. |
| Derived artifacts | Complete | Coverage, graph export, production checkpoint, acquisition report and goals compliance audit refreshed. |
| Full goals definition of done | Incomplete | SB remains partial because navigation discovery expanded its queue; CC, strict catalog denominators, qualified semantic evaluation and rights/edition scope remain open. |

## Source acquisition lifecycle checkpoint (2026-12-19)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Source-only acquisition | In progress | The locked watchdog is active; 4,460 pages are completed and 21,765 remain pending/in-progress. No semantic or graph operations are run by this track. |
| Durable extracted source retention | Complete for acquired pages | `data/source_archive` and `data/source_store/source_store.sqlite3` are the replayable stores; the latest archive and store verification reports both pass. |
| Failure quarantine boundary | Clean at checkpoint | 0 failed and 0 quarantined pages. A failed page is not silently marked complete; retry/quarantine state remains in `discovery_queue.json`. |
| Full source queue closure | Incomplete | Continue the existing single-writer acquisition loop until pending reaches zero, then run final archive/store verification and reconcile the completion manifest. |

## ChatGPT batch 13 import (2026-12-16)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Reconcile supplied readings and manifest | Complete | 500 unique readings match 500 manifest task IDs; the optimized importer validated all rows with zero hash, identity or ontology failures. |
| Bulk candidate import | Complete | Three bounded batches (200/200/100) persisted candidates before closing tasks; 500 proposal rows imported, zero rejects, zero unresolved tasks and no automatic promotion. |
| Cumulative completed readings | Complete | `reports/chatgpt_batch13_import.json` and `reports/chatgpt_batches_6_14_reconciliation.json` report 6,712 distinct valid-completed passages; all 4,500 batch-6–14 manifest passages now have readings. |
| Accepted graph boundary | Preserved | No graph compilation or accepted-assertion mutation occurred during import; all batch-13 semantic material remains candidate/review-only. |
| Next publication step | Pending | The CC source delta is already acquired and candidate-merged but not classified/compiled; publish only through the normal incremental pipeline when work resumes. |

## Caitanya-caritāmṛta acquisition and publication (2026-12-16)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Bounded canonical acquisition | Complete for bounded CC batch | 100 pages processed, 2,674 navigation items discovered, 2,978 passages added, zero failed pages and zero malformed/recovery records; checkpoint now has 1,919 completed pages, 23,113 pending and 120,156 passages. |
| Incremental discovery and registry | Complete for new source delta | 2,978 new passage IDs selected; 824 candidate rows merged; 90 new candidate identities; 3,608/3,608 evidence checks valid; 25,600 normalized candidates and 8,867 review-required identities. |
| Contextual identity review | Complete for current registry | Five review groups contain 3,730 validated mentions; no automatic merge or promotion. |
| Incremental graph publication | Complete and validated | Snapshot `build-bcd60f1ba5c6653b` contains 120,326 entities, 330,240 mentions, 244,991 accepted assertions and 22,003 candidate assertions; all accepted assertions validate with zero failures. |
| Derived artifacts | Complete | Coverage, graph export, production checkpoint, acquisition report and goals compliance audit refreshed. |
| Full goals definition of done | Incomplete | SB/CC queues, strict catalog denominators, qualified independent semantic evaluation and rights/edition scope remain open. |

## Phase 5B — Viśvarūpa-guided semantic extraction architecture (2026-12-22)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Audit local Viśvarūpa checkout and attribution | Complete | `reports/phase5b_upstream_audit.json` records clean commit `a0a62dd2657f61f59b6e64c5d39ef5b5ccf6b1fd`, required instructions/contracts/gates, MIT code license and CC BY 4.0 authored-data policy. |
| Reuse/crosswalk boundary | Complete | Existing `reports/visvarupa_reuse_matrix.*`, `reports/visvarupa_ontology_crosswalk.*` and `registry/upstream_reconciliation.jsonl` remain candidate/provenance-only; no upstream edges or passages imported. |
| Read-only source adapter | Complete | `phase5b_visvarupa.py::VisvarupaSQLiteAdapter` opens the frozen source SQLite in `mode=ro`, builds bounded chapter windows in memory and retains canonical IDs/hashes, section types, context/target roles and handles. |
| Configuration-aware transactional workqueue | Complete | `phase5b_configs`, `phase5b_batches`, `phase5b_tasks`, `phase5b_results` and evidence tables share the derived Phase 5 ledger; config fingerprints are part of task identity, leases use owner/token fencing, and candidate persistence precedes completion. |
| Historical reuse and strict evidence | Complete | Three valid Phase 5 results were reused in a production smoke batch only after exact source/config/evidence validation; missing source hashes, unsupported arrays/types/predicates, stale leases and quote/span mismatches are rejected. |
| Legacy correctness repairs | Complete | Phase 5 provider reconciliation now requires exact source hashes; Phase 5 self-tests run in an isolated temporary ledger; three historical invalidated self-test rows are reconciled without mutation in `reports/phase5b_legacy_self_test_reconciliation.json`. |
| Bounded isolated/chapter-aware benchmark | Complete | `reports/phase5b_benchmark.json`: 16 BG/SB/CC/prose passages, 16/16 valid in each mode, 1.0 exact-evidence validity, 67 candidate occurrences, 512.5 vs 521.1 passages/minute, 42.4–43.8 MB memory; no graph compile/transmission. |
| Recovery and lease tests | Complete | `reports/phase5b_self_test.json` passes stale completion rejection, valid completion, expired-lease recovery, missing-hash rejection and production-ledger isolation. |
| Focused regression tests | Complete | 21 tests pass across Phase 5B, Phase 5, source store/archive, task exchange and Viśvarūpa reuse adapters. |
| Semantic quality and full-corpus extraction | Pending by design | Deterministic schema/grounding checks are not theological precision/recall. No full-corpus extraction, remote inference or graph publication was run; independent adjudication and authorization remain required. |

## ChatGPT batches 15–24 assignment preparation (2026-12-16)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Reconcile existing assignment/result state | Complete | The preparer indexed all existing manifests/readings, the assignment ledger, authoritative task ledger and valid result ledger; baseline is 6,712 valid-completed passages. |
| Ten independent manifests | Complete | `data/ChatGPT/chatgpt_batch15_500_manifest.jsonl` through `_24_500_manifest.jsonl` contain exactly 500 rows each and 5,000 distinct passages/tasks overall. |
| Priority source selection | Complete for preference policy | 307 newly acquired SB/CC passages were selected first; the remainder follows section/source preference ordering with 1,741 purports, 920 prose, 102 translations and lower-priority fallback sections represented explicitly. |
| Overlap and source integrity | Complete | Cross-batch, valid-result, active-assignment and reserved-passage overlap are zero; all 5,000 source passages exist and have matching hashes/fingerprints. |
| Assignment ledger reservation | Complete | `data/ChatGPT/chatgpt_assignment_ledger.jsonl` now contains 8,000 unique reserved passages; task-ledger reservations were written for all five task kinds. |
| Reading packages | Prepared, not fabricated | Expected reading paths are recorded in `reports/chatgpt_batches_15_24_expected_outputs.json`; no placeholder readings were created. |
| Future import boundary | Ready | Use the optimized importer in 200/200/100 sub-batches; validate evidence before persistence and close tasks only after candidate publication. |

## Owner-directed removal and CC delta publication (2026-12-16)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Honor manifest removal | Complete | The owner removed batch-15–24 manifest files; restoration was stopped before commit and temporary restoration/linkage scripts were deleted. No replacement manifests or placeholder readings exist. |
| Preserve assignment state | Preserved, package unavailable | The five-thousand reservation rows remain in the assignment ledger; obtain explicit direction before releasing them or preparing replacement manifests. |
| Independent CC source processing | Complete for latest delta | 307 new CC passages were discovered; 239 candidate rows and 29 candidate identities were merged with 907/907 valid evidence checks. |
| Incremental graph publication | Complete and validated | Snapshot `build-039f05806dec696a` covers 120,463 passages, 120,633 entities, 245,605 accepted assertions and 22,005 candidates; validation reports zero failures. |
| Full goals definition of done | Incomplete | SB/CC queues, strict catalog denominators, qualified semantic evaluation and rights/edition scope remain open. |

## SB bounded acquisition and publication — batch 3 (2026-12-16)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Bounded canonical acquisition | Complete for bounded SB batch | 100 pages processed, no new navigation items, 467 passages added, zero failed pages and zero malformed/recovery records; checkpoint now has 2,319 completed pages, 23,906 pending and 122,929 passages. |
| Incremental discovery and registry | Complete for new source delta | 467 new passage IDs selected; 595 candidate rows merged; 44 new candidate identities; 2,309/2,309 discovery evidence checks valid; 25,742 normalized candidates and 8,878 review-required identities. |
| Contextual identity review | Complete for current registry | Five review groups contain 3,839 validated mentions; no automatic merge or promotion. |
| Incremental graph publication | Complete and validated | Snapshot `build-f74205280ddf05c7` contains 123,099 entities, 334,207 mentions, 250,538 accepted assertions and 22,124 candidate assertions; all accepted assertions validate with zero failures. |
| Derived artifacts | Complete | Coverage, graph export, production checkpoint and goals compliance audit refreshed against the new snapshot. |
| Full goals definition of done | Incomplete | SB/CC queues, strict catalog denominators, qualified semantic evaluation and rights/edition scope remain open. |

## CC bounded acquisition and publication — batch 3 (2026-12-16)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Bounded canonical acquisition | Complete for bounded CC batch | 100 pages processed, no new navigation items, 318 passages added, zero failed pages and zero malformed/recovery records; checkpoint now has 2,219 completed pages, 24,006 pending and 122,462 passages. |
| Incremental discovery and registry | Complete for new source delta | 318 new passage IDs selected; 333 candidate rows merged; 34 new candidate identities; 1,156/1,156 discovery evidence checks valid; 25,698 normalized candidates and 8,878 review-required identities. |
| Contextual identity review | Complete for current registry | Five review groups contain 3,835 validated mentions; no automatic merge or promotion. |
| Incremental graph publication | Complete and validated | Snapshot `build-ebeb79d3ccd53e42` contains 122,632 entities, 333,288 mentions, 249,603 accepted assertions and 22,062 candidate assertions; all accepted assertions validate with zero failures. |
| Derived artifacts | Complete | Coverage, graph export, production checkpoint and goals compliance audit refreshed against the new snapshot. |
| Full goals definition of done | Incomplete | SB/CC queues, strict catalog denominators, qualified semantic evaluation and rights/edition scope remain open. |

## SB bounded acquisition and publication — batch 2 (2026-12-16)

| Acceptance criterion | Status | Evidence / next work |
|---|---|---|
| Bounded canonical acquisition | Complete for bounded SB batch | 100 pages processed, 1,193 navigation items discovered, 1,681 passages added, zero failed pages and zero malformed/recovery records; checkpoint now has 2,119 completed pages, 24,106 pending and 122,144 passages. |
| Incremental discovery and registry | Complete for new source delta | 1,681 new passage IDs selected; 970 candidate rows merged; 35 new candidate identities; 4,068/4,068 discovery evidence checks valid; 25,664 normalized candidates and 8,877 review-required identities. |
| Contextual identity review | Complete for current registry | Five review groups contain 3,791 validated mentions; no automatic merge or promotion. |
| Incremental graph publication | Complete and validated | Snapshot `build-62e9d007751e93f9` contains 122,314 entities, 332,983 mentions, 248,967 accepted assertions and 22,051 candidate assertions; all accepted assertions validate with zero failures. |
| Derived artifacts | Complete | Coverage, graph export, production checkpoint and goals compliance audit refreshed against the new snapshot. |
| Full goals definition of done | Incomplete | SB/CC queues, strict catalog denominators, qualified semantic evaluation and rights/edition scope remain open. |
