# Progress log

### Phase 6 current production checkpoint - 2026-12-22

The authoritative Phase 5B ledger now records 480 newly completed passages in
the 1,000-passage contextual expansion. Packages 001-026, 029-051 have been
read and imported (the package order is intentionally non-sequential to avoid
idle leases). The expansion has added 8,700 exact evidence links relative to
the completed 500-passage checkpoint, with zero source-hash, task-identity,
ontology, or evidence-span failures; 520 tasks remain claimed and none are
invalidated. All results are candidate-only and
have not been graph-compiled or promoted.

### P0-P1 semantic runner optimization - 2026-12-23

Implemented `semantic_runner.py` with shared-context compression, exact target
reconstruction, token-aware chapter microbatching, independent retries and
single-passage fallback, strict candidate-only validation, atomic checkpoints,
and Codex/Groq/OpenAI-compatible/local provider adapters. Ten real pending
windows measured 52.52% serialized input-byte reduction at batch sizes 10/20/40
(189,028 to 89,758 bytes) with exact reconstruction. Compression took
89.062–99.848 ms for the tested grouped plans; resident-memory deltas were not
available because `psutil` is not installed. The frozen source remains
read-only; no model-backed source call, graph compilation, promotion, or
ingestion restart was performed. See
`reports/semantic_runner_runtime_benchmark.json` for the measured gate and
authorization blocker.

### P0-P1 response-contract repair and bounded live validation - 2026-12-23

The optimized Codex adapter now resolves the working npm `codex.cmd` (0.180.0),
passes a strict JSON Schema, supplies the complete extraction instructions,
records shape-only diagnostics, and classifies provider/schema/missing/evidence/
ontology/identity failures separately. Synthetic contract tests pass 12/12.
The non-Hugging-Face regression set passes 159/159; two legacy HF tests remain
environment-gated on `HF_MODEL`.
The non-writing live sequence validated 1/1, 3/3 and 10/10 Codex passages; the
ten-passage run used two requests, completed in 266.061 seconds (2.255 validated
passages/minute), and had zero retries, fallbacks, schema failures, evidence
failures or production writes. Ollama health confirmed `qwen3:4b` at
`127.0.0.1:11434`; its bounded inference call timed out at 120 seconds and
accepted no result. See `reports/semantic_runner_contract_regression.json`.

### P0 provider reliability and sustained-throughput repair - 2026-12-23

The 500-passage failure path was repaired without changing the extraction
contract: Codex nonzero exits now retain bounded exit/status, elapsed-time,
stderr hash/length, sanitized explicit error lines and a classified cause.
Authentication and usage-limit failures are non-recoverable pauses; rate limits,
timeouts, network failures and transient subprocess failures use bounded
exponential backoff with jitter and retry-after support. A shared circuit
breaker, durable deferred-task accounting and adaptive min/max concurrency stop
new scheduling when the provider is unavailable while preserving recoverability.

Synthetic reliability tests now pass, including distinct authentication,
usage-limit, rate-limit, network, timeout and subprocess-failure classes,
circuit recovery and duplicate-safe deferred handling. The live non-writing
10-passage and 80-passage runs completed 10/10 and 80/80 respectively without
provider failures or deferred rows; the 80-passage run achieved 10.209 validated
passages/minute and recovered two initial evidence failures through the existing
single-passage fallback. A 500-passage run is being monitored separately; its
final attempted/validated/failed/deferred/unattempted counts will be recorded
only after the existing process exits. No source, graph or candidate writes are
performed by these benchmarks.

### Phase 6 contextual semantic production checkpoint - 2026-12-22

The first 30 of 50 bounded expansion packages have been read, validated and
imported through the transactional Phase 5B importer. The authoritative ledger
now records 300/500 expansion passages completed, 200 active leases and no
invalidated tasks. Packages 001-030 contain 300 unique result rows and the
independent `reports/phase6_batch_500_results.json` audit records 4,506 exact
evidence-span checks, zero source-hash/task-identity/candidate-only failures,
3,249 entity candidates, 596 relationship candidates, 179 event candidates,
465 teaching candidates and 17 unresolved relationship proposals. Packages
031-033 are dispatched for the next bounded reading round. All outputs remain
candidate-only; no graph compilation, source mutation or semantic promotion has
occurred.

Packages 031–035 were subsequently imported: the authoritative ledger now
records 350/500 expansion passages completed, 150 active leases and zero
invalidated tasks. The independent report records 350 unique result rows, 5,388
exact evidence-span checks, zero source-hash/task-identity/candidate-only
failures, 3,872 entity candidates, 750 relationship candidates, 241 event
candidates and 508 teaching candidates. Packages 036–038 are the next reader
round; all outputs remain candidate-only.

The complete 500-passage contextual expansion is now imported. Packages 001–050
contain 500 unique rows, all accepted after exact source/task/evidence checks;
the authoritative ledger has zero active or invalidated expansion tasks. The
independent `reports/phase6_batch_500_results.json` report records 7,444 exact
evidence-span checks with zero failures, 5,332 entity candidates, 1,033
relationship candidates, 373 event candidates, 675 teaching candidates and 31
unresolved relationship proposals. Work distribution is 125 passages each from
Bhagavad-gītā, Śrīmad-Bhāgavatam, Caitanya-caritāmṛta and *Beyond Birth and
Death* prose. Re-importing package 049 was idempotent (`already_completed: 10`)
with no ledger or evidence changes. All contextual outputs remain candidate-only;
no graph compilation, promotion or source mutation occurred.

### Phase 6 1,000-passage contextual expansion - prepared 2026-12-22

The next independent expansion is prepared from the same frozen source ledger:
`reports/phase6_batch_1000_packages.json` records 1,000 unique canonical tasks in
100 ten-passage packages, with 250 passages each from Bhagavad-gītā,
Śrīmad-Bhāgavatam, Caitanya-caritāmṛta and other prose. All 1,000 tasks are
claimed under the Phase 6 configuration, with zero overlap against the pilot or
completed 500-passage batch. Packages 001–003 are dispatched for contextual
reading; results will remain candidate-only and will be imported transactionally
after exact evidence validation.

Packages 001–011 of the 1,000-passage expansion have now been read and imported:
250/1,000 new passages are complete, 750 remain claimed, and no imports are
rejected or invalidated. The ledger contains 3,969 additional evidence links
relative to the completed 500-passage checkpoint. The 20-row contextual-versus-
deterministic evaluation package is fully reviewed by three independent agents:
20/20 rows, zero malformed labels and zero source mismatches. Among labeled
claims, contextual relationship precision is 0.856 (89/104 supported) versus
deterministic 0.344 (11/32); contextual entity precision is 0.988 versus
deterministic 0.879. Recall remains null without an exhaustive expected-claim
universe, and no semantic promotion is authorized.

### Phase 5 scalable semantic extraction architecture - 2026-12-22

The Phase 4 entry gate passed in `reports/phase5_phase4_acceptance.json`:
restoration replay, ordered reconstruction parity for all 218,625 passages,
cache metadata exception handling, semantic artifact integrity, catalog
verification and ChatGPT batches 6-43 reconciliation all passed. The 18,777
ChatGPT readings have zero current-source hash/task identity failures, and all
106,881 historical external provider records now link to current source IDs
and hashes while remaining candidate-only.

`phase5_semantic_engine.py` now provides a source-SQLite-backed indexed ledger
at `cache/semantic_phase5/semantic_phase5.sqlite3`. It indexed 218,625 source
inputs and 218,625 task rows, including 175 exact-text/context-safe
deduplicated tasks. Results, unique evidence records, leases, external rows
and validation states are transactional and restart-safe; the frozen source
database and published graph were not modified.

The required deterministic architecture benchmarks processed disjoint 100,
500 and 1,000-passage batches at 2,283, 2,244 and 2,256 passages/minute,
measured 41.86-48.18 MB resident memory, 0 model tokens and $0 estimated
cost. Exact evidence validation passed for all benchmark evidence. Repeating a
completed 100-task batch reused all 100 results. Self-tests passed transaction
rollback, lease/interruption recovery, repeated execution, partial failure,
schema-change rejection and evidence integrity. The benchmark is bounded;
full-corpus semantic extraction and graph compilation have not started.

The final machine-readable Phase 5 architecture gate is
`reports/phase5_architecture_acceptance.json` (`status: passed`). The engine
also exposes a configurable per-passage rate limit and a bounded
`retry-failed` recovery command. These controls were added without changing
the frozen source store or starting additional semantic extraction.

### Phase 4 source consolidation and frozen checkpoint - 2026-12-22

The extracted source layers are reconciled and frozen. The operational
authority is now the rebuilt `data/source_store/source_store.sqlite3`, with
`data/source_archive/` retained as the immutable extracted replay/evidence
layer and `corpus/passages.jsonl` retained as the deterministic streaming
export. The SQLite rebuild was performed in a temporary database, passed
verification, and was atomically installed; it contains 26,226 pages and
218,625 passages with zero verification failures. The prior and replacement
store hashes are recorded in `reports/source_store_rebuild.json`.

`reports/source_representation_reconciliation.json` reports passed: corpus
and SQLite passage IDs match exactly, all 218,625 content hashes match, the
archive and SQLite page identities match, archive verification passed, and
source-store verification passed. The 26,226 archive/store pages reconcile to
the 26,225 discovery-queue pages plus one catalog/navigation root page with
zero extracted sections. Archive section counts are intentionally a verified
direct-source subset of the merged SQLite page counts. Exact normalized text
duplicates are preserved with their provenance locations in
`reports/source_exact_duplicate_groups.jsonl`; no source records were
deduplicated or deleted.

The frozen checkpoint is `reports/source_freeze_manifest.json`, and
`corpus/source_checkpoint.json` records its SHA-256 and source authority.
Coverage is recorded in `reports/source_coverage.json`: 26,226 pages,
218,625 passages, 27 works with passages, 40,551 hierarchy nodes, and 40,077
distinct canonical references. Translation, purport, synonyms, original and
transliteration sections are all present. The final storage audit reports
4,617,278,589 logical bytes across 53,350 files and 4,420,013,449 estimated
physical bytes. No semantic extraction, model inference or graph compilation
was run during this phase. No active acquisition lock or worker remains;
historical `.source_acquisition.lock.stale-*` markers are retained as
provenance.

### Source-only acquisition complete - 2026-12-22

The authoritative source queue is exhausted: 26,225 pages are completed, with
zero pending or in-progress items. The final exhausted receipt records 218,625
canonical passages, 438 pages in the final partial batch, zero failed pages and
zero quarantines. Archive and SQLite source-store verification both passed;
the graph snapshot remained `build-640f6a02ccd2db79`, and no semantic or graph
operations were invoked. Independent verification checked 26,226 archive/index
rows and 160,998 corpus correspondences with zero duplicate payload groups or
records. The SQLite store reports 26,226 pages, 218,625 passages, zero
quarantined records and zero failures. Raw HTML cleanup is complete (`0` HTML
files), the acquisition lock is absent, and both source-only workers have
exited.

### Verified source-only recovery batch - 2026-12-22 (recovered loop batch 2)

The recovered source-only loop completed another 500 pages. The durable receipt
records 23,787 completed pages, 2,438 pending pages, and 210,704 canonical
passages. Archive and SQLite source-store verification both passed with zero
failures or quarantines; the graph snapshot remained `build-640f6a02ccd2db79`,
and no semantic or graph operations were invoked. The loop has begun the next
source-only batch.

### Verified source-only recovery batch - 2026-12-22 (recovered loop batch 1)

After recovering an interrupted source-only worker, the resumed loop completed
another 500 pages. The durable receipt records 23,287 completed pages, 2,938
pending pages, and 209,074 canonical passages. Archive and SQLite source-store
verification both passed with zero failures or quarantines; the graph snapshot
remained `build-640f6a02ccd2db79`, and no semantic or graph operations were
invoked. The loop has begun the next source-only batch.

### Verified source-only recovery batch - 2026-12-21 (resumed loop batch 6)

The resumed source-only loop completed another 500 pages. The durable receipt
records 22,451 completed pages, 3,774 pending pages, and 206,302 canonical
passages. Archive and SQLite source-store verification both passed with zero
failures or quarantines; the graph snapshot remained `build-640f6a02ccd2db79`,
and no semantic or graph operations were invoked. The loop has begun the next
source-only batch.

### Verified source-only recovery batch - 2026-12-21 (resumed loop batch 5)

The resumed source-only loop completed another 500 pages. The durable receipt
records 21,951 completed pages, 4,274 pending pages, and 204,683 canonical
passages. Archive and SQLite source-store verification both passed with zero
failures or quarantines; the graph snapshot remained `build-640f6a02ccd2db79`,
and no semantic or graph operations were invoked. The loop has begun the next
source-only batch.

### Verified source-only recovery batch - 2026-12-21 (resumed loop batch 4)

The resumed source-only loop completed another 500 pages. The durable receipt
records 21,451 completed pages, 4,774 pending pages, and 203,051 canonical
passages. Archive and SQLite source-store verification both passed with zero
failures or quarantines; the graph snapshot remained `build-640f6a02ccd2db79`,
and no semantic or graph operations were invoked. The loop has begun the next
source-only batch.

### Verified source-only recovery batch - 2026-12-21 (resumed loop batch 3)

The resumed source-only loop completed another 500 pages. The durable receipt
records 20,951 completed pages, 5,274 pending pages, and 201,429 canonical
passages. Archive and SQLite source-store verification both passed with zero
failures or quarantines; the graph snapshot remained `build-640f6a02ccd2db79`,
and no semantic or graph operations were invoked. The loop has begun the next
source-only batch.

### Verified source-only recovery batch - 2026-12-21 (resumed loop batch 2)

The resumed source-only loop completed another 500 pages. The durable receipt
records 20,451 completed pages, 5,774 pending pages, and 199,796 canonical
passages. Archive and SQLite source-store verification both passed with zero
failures or quarantines; the graph snapshot remained `build-640f6a02ccd2db79`,
and no semantic or graph operations were invoked. The loop has begun the next
source-only batch.

### Verified source-only recovery batch - 2026-12-21 (resumed loop batch 1)

The recovered source-only loop completed 500 pages from the 19,451-page
restart state. The authoritative receipt records 19,951 completed pages,
6,274 pending pages, and 198,191 canonical passages. Archive and SQLite
source-store verification both passed with zero failures or quarantines; the
graph snapshot remained `build-640f6a02ccd2db79`, and no semantic or graph
operations were invoked. The loop has begun the next source-only batch.

### Source-only recovery resumed - 2026-12-21

The prior acquisition worker exited after advancing the authoritative queue to
19,451 completed pages. A stale PID lock and one recoverable `in_progress`
page were found; no temporary archive/store files, failures, or quarantines
were present. Exactly one source-only loop was restarted, and its recovery
path is processing the outstanding page without semantic or graph operations.
The latest durable batch receipt remains 19,096 completed pages with archive
and SQLite store verification passed; the resumed queue is advancing toward
the next 500-page receipt.

### Verified resumed source-only batch - 2026-12-21 (cumulative batch 20)

The resumed source-only loop completed another 500-page batch with 15,096
cumulative completed source pages, 11,129 pending pages, and 179,419 canonical
passages. Archive and SQLite source-store verification both passed with zero
failures or quarantines; the graph snapshot remained unchanged and no
semantic/graph operations were invoked. The loop has begun the next batch.

### Verified resumed source-only batch - 2026-12-21 (cumulative batch 19)

The resumed source-only loop completed another 500-page batch with 14,596
cumulative completed source pages, 11,629 pending pages, and 177,240 canonical
passages. Archive and SQLite source-store verification both passed with zero
failures or quarantines; the graph snapshot remained unchanged and no
semantic/graph operations were invoked. The loop has begun the next batch.

### Verified resumed source-only batch - 2026-12-21 (cumulative batch 18)

The resumed source-only loop completed another 500-page batch with 14,096
cumulative completed source pages, 12,129 pending pages, and 175,029 canonical
passages. Archive and SQLite source-store verification both passed with zero
failures or quarantines; the graph snapshot remained unchanged and no
semantic/graph operations were invoked. The loop has begun the next batch.

### Verified resumed source-only batch - 2026-12-20 (cumulative batch 17)

The resumed source-only loop completed another 500-page batch with 13,596
cumulative completed source pages, 12,629 pending pages, and 172,833 canonical
passages. Archive and SQLite source-store verification both passed with zero
failures or quarantines; the graph snapshot remained unchanged and no
semantic/graph operations were invoked. The loop has begun the next batch.

### Verified resumed source-only batch - 2026-12-20 (cumulative batch 16)

The resumed source-only loop completed another 500-page batch with 13,096
cumulative completed source pages, 13,129 pending pages, and 170,707 canonical
passages. Archive and SQLite source-store verification both passed with zero
failures or quarantines; the graph snapshot remained unchanged and no
semantic/graph operations were invoked. The loop has begun the next batch.

### Verified resumed source-only batch - 2026-12-20 (cumulative batch 15)

The resumed source-only loop completed another 500-page batch with 12,596
cumulative completed source pages, 13,629 pending pages, and 168,458 canonical
passages. Archive and SQLite source-store verification both passed with zero
failures or quarantines; the graph snapshot remained unchanged and no
semantic/graph operations were invoked. The loop has begun the next batch.

### Verified resumed source-only batch - 2026-12-20 (cumulative batch 14)

The resumed source-only loop completed another 500-page batch with 12,096
cumulative completed source pages, 14,129 pending pages, and 166,303 canonical
passages. Archive and SQLite source-store verification both passed with zero
failures or quarantines; the graph snapshot remained unchanged and no
semantic/graph operations were invoked. The loop has begun the next batch.

### Verified resumed source-only batch - 2026-12-20 (cumulative batch 13)

After the prior worker terminated, the stale lock was reconciled and the
source-only loop resumed. Its first receipt in the new loop instance records
500 succeeded pages, 11,596 cumulative completed source pages, 14,629 pending
pages, and 164,066 canonical passages. Archive and SQLite source-store
verification both passed with zero failures/quarantines; the unchanged
`batch_number: 1` is local to the resumed loop instance, not a new source
queue.

### Verified source-only batches 7-12 - 2026-12-20 (live)

The source-only loop completed six additional 500-page batches (7 through 12).
The latest receipt records 10,832 completed source pages, 15,393 pending pages,
160,749 canonical passages, zero failures/quarantines, and passed archive and
SQLite source-store verification for every batch. The graph snapshot remained
unchanged and semantic/graph operation lists remained empty. Batch 13 is now
active; source queue closure is still open.

### Verified source-only batch completion - 2026-12-20 (live, batch 6)

The source-only loop completed a sixth 500-page batch. The latest receipt
records 7,832 completed source pages, 18,393 pending pages, 147,530 canonical
passages, zero failures/quarantines, and passed archive and SQLite source-store
verification. The graph snapshot is unchanged and semantic/graph operation
lists remain empty. Source queue closure is still open.

### Verified source-only batch completion - 2026-12-20 (live, batch 5)

The source-only loop completed a fifth 500-page batch. The latest receipt
records 7,332 completed source pages, 18,893 pending pages, 145,205 canonical
passages, zero failures/quarantines, and passed archive and SQLite source-store
verification. The graph snapshot is unchanged and semantic/graph operation
lists remain empty. Source queue closure is still open.

### Verified source-only batch completion - 2026-12-20 (live, batch 4)

The source-only loop completed a fourth 500-page batch. The latest receipt
records 6,832 completed source pages, 19,393 pending pages, 142,906 canonical
passages, zero failures/quarantines, and passed archive and SQLite source-store
verification. The graph snapshot is unchanged and semantic/graph operation
lists remain empty. Source queue closure is still open.

### Verified source-only batch completion - 2026-12-20 (live, batch 3)

The source-only loop completed a third 500-page batch. The latest receipt
records 6,332 completed source pages, 19,893 pending pages, 140,577 canonical
passages, zero failures/quarantines, and passed archive and SQLite source-store
verification. The graph snapshot is unchanged and semantic/graph operation
lists remain empty. Source queue closure is still open.

### Verified source-only batch completion - 2026-12-20 (live)

The source-only loop completed another 500-page batch. The latest receipt
records 5,832 completed source pages, 20,393 pending pages, 138,272 canonical
passages, zero failures/quarantines, and passed archive and SQLite source-store
verification. The graph snapshot is unchanged and semantic/graph operation
lists remain empty. Source queue closure is still open.

### Verified source-only batch completion - 2026-12-19 (live)

The repaired single-writer loop completed its resumed 500-page batch. Archive
verification and SQLite source-store verification both passed with zero failures
or quarantines. The batch receipt records 5,332 completed source pages, 20,893
pending pages, 135,935 canonical passages, and an unchanged graph snapshot;
semantic and graph operation lists remain empty. The worker has begun the next
batch and the queue is still open.

### Live source-only acquisition status - 2026-12-19 (worker active)

The repaired single-writer loop is still active under `corpus/.source_acquisition.lock`.
The authoritative queue currently records 5,215 completed pages, 21,009 pending
pages, one in-progress page, zero failed pages and zero quarantined pages. The
current batch is at 383/500. No semantic extraction, entity resolution, graph
compilation or graph validation has been run. This is an intermediate live
checkpoint; source-queue closure and final archive/store reconciliation remain
incomplete.

### Queue-write retry repair and resumed acquisition - 2026-12-19 (live)

The source-only loop encountered a second Windows `WinError 5` while promoting
`discovery_queue.json.tmp`. The temp queue contained no newly completed page,
only a pre-fetch in-progress marker, so the authoritative queue was retained
and the temp file was preserved under `reports/`. `_write_json` and
`_write_jsonl_atomic` now flush and fsync before using a shared bounded
`_atomic_replace` helper with exponential retry/backoff for transient sharing
locks. The modules compile successfully, and one loop was restarted to exercise
the repair in production.

The resumed queue records 4,836 completed pages, 21,389 pending/in-progress
pages, zero failed pages and zero quarantined pages. Semantic and graph
operations remain disabled in this source-only track.

### Source-only acquisition continuation and queue-save recovery - 2026-12-19 (live)

The source-only loop recovered a Windows atomic-queue-write interruption without
losing or duplicating a source page. The failed writer left a newer parsed
`discovery_queue.json.tmp`; its additional `sb/11/28/6-7` page was independently
verified in the extracted archive, canonical corpus and SQLite source store.
The pre-recovery queue was backed up, the temp queue passed non-regression
checks, and `reports/source_acquisition_queue_recovery.json` records the
promotion. A single resumable source-only loop is active again under the
acquisition lock.

The live queue after recovery records 4,646 completed pages, 21,584 pending or
in-progress pages, zero failed pages and zero quarantined pages. No semantic,
entity, graph or validation operation was run. The source archive/store remains
the durable replay layer; raw HTML cleanup and provenance checks remain gated by
successful storage verification.

### Independent source-only acquisition and indexed source store - 2026-12-19 (current)

The acquisition workflow is now decoupled from semantic and graph stages.
`source_acquisition.py` completed 20-, 50-, 20-, 20- and 20-page source-only batches:
130 pages and 612 canonical sections were acquired, with zero failures or
quarantines. The queue now records 3,727 completed / 22,498 pending / 0 failed
pages and the source checkpoint contains 128,486
canonical passages. The graph snapshot remains `build-640f6a02ccd2db79` before
and after all five runs; graph and semantic operation lists are empty.

Every acquired page was archive-verified, committed to the transactional source
store, read back and then purged from raw HTML. The archive now contains 3,728
pages and 70,859 sections. Raw `.html`/`.html.gz` counts remain zero. No pages
were quarantined. The source store contains 15,834 indexed page identities,
128,486 passages, 123,946 unique text records, 755 meaningful non-passage
blocks and 82,746 navigation links; full source-store verification passed with
zero failures.

The indexed store preserves Chroma-derived and directly acquired rows by their
original IDs. Direct-page updates replace only previous direct rows and never
discard upstream provenance. This source checkpoint is intentionally newer
than the last published graph checkpoint and does not trigger a graph rebuild.

### Bounded CC/SB acquisition and automatic archive-backed publication - 2026-12-19 (current)

The latest bounded pair acquired 20 CC pages and 20 SB pages, adding 62 and 92
canonical passages respectively, with zero failures. The queue now records
3,597 completed / 22,628 pending / 0 failed pages and the corpus contains
127,874 passages.

Incremental seed discovery selected the 154 new passage IDs and merged 212
candidate rows. All 643/643 evidence checks passed; registry validation reports
116 accepted seeds, 33,043 normalized candidates and 13,687 unresolved
candidates. No new semantic candidate was promoted.

Snapshot `build-640f6a02ccd2db79` published 127,874 passages, 128,044 entities
and 260,435 assertions. All assertions passed validation with zero failures;
15 unchanged graph artifacts were reused and 23 rollback files were hard-linked.
The archive contains 3,598 pages and 70,227 sections. The automatic lifecycle
verified and removed all 40 raw payloads, reclaiming 3,422,462 bytes. Raw
`.html`/`.html.gz` counts are zero.

The storage catalog now indexes 7,958 artifacts and 27 dependencies; catalog
verification and restoration verification pass with zero changes or missing
artifacts. The project remains incomplete only because source inventory closure
and qualified semantic adjudication are still open.

### Bounded CC/SB acquisition and automatic archive-backed publication - 2026-12-19 (latest)

The latest bounded pair acquired 20 CC pages and 20 SB pages, adding 67 and 91
canonical passages respectively, with zero failures. The queue now records
3,557 completed / 22,668 pending / 0 failed pages and the corpus contains
127,720 passages.

Incremental seed discovery selected exactly the 158 new passage IDs and merged
201 candidate rows. All 615/615 evidence checks passed; registry validation
reports 116 accepted seeds, 33,041 normalized candidates and 13,687 unresolved
candidates. No new semantic candidate was promoted.

Snapshot `build-c90e2e2013c69bef` published 127,720 passages, 127,890 entities
and 260,127 assertions. All assertions passed validation with zero failures; 16
unchanged graph artifacts were reused and 23 rollback files were hard-linked.
The archive contains 3,558 pages and 70,073 sections. The automatic lifecycle
verified and removed all 40 raw payloads, reclaiming 3,309,094 bytes. Raw
`.html`/`.html.gz` counts are zero. Storage catalog and restoration verification
pass with 7,878 artifacts and 27 dependencies.

The current clean-build comparison also passed (`equivalent: true`) in 807.897
seconds. Its isolated 23-artifact stage was removed; the published snapshot
remained `build-c90e2e2013c69bef`, with no extra rollback generation. The
incremental checkpoint was restored to 127,695 reused passages, 25 alias reuses
and 0 reprocessed passages.

### Bounded CC/SB acquisition and automatic archive-backed publication - 2026-12-19 (latest)

The latest bounded pair acquired 10 CC pages and 10 SB pages, adding 31 and 45
canonical passages respectively, with zero failures. The queue now records
3,517 completed / 22,708 pending / 0 failed pages and the corpus contains
127,562 passages.

Incremental seed discovery selected 2,012 previously unmanifested passages and
merged 1,750 candidate records. All 6,844/6,844 evidence checks passed;
registry validation now reports 116 accepted seeds, 33,041 normalized
candidates and 13,687 unresolved candidates. No new semantic candidate was
promoted.

Snapshot `build-84a9e7c73b85cd64` published 127,562 passages, 127,732 entities
and 259,809 assertions. All 259,809 assertions passed validation with zero
failures; 16 unchanged graph artifacts were reused and 23 rollback files were
hard-linked. The archive contains 3,518 pages and 69,915 sections. The new
automatic lifecycle archived and verified all 20 new raw payloads, removed
them, and reclaimed 1,707,373 bytes. Raw `.html`/`.html.gz` counts are zero.
Storage catalog and restoration verification pass with 7,798 artifacts and 27
dependencies.

The forced clean-build comparison completed in 738.296 seconds with
`equivalent: true`. Its 23-artifact staging directory was removed after hash
comparison; the published snapshot remained `build-84a9e7c73b85cd64` and the
rollback set remained unchanged.

The clean-compare code now restores the ordinary incremental extraction
checkpoint after its forced pass instead of leaving a cold-run report behind;
the focused test covers that behavior. The latest restored extraction report
reused 127,537 passages, reused 25 source-identity aliases, and reprocessed 0.

### Automatic extracted-source retention lifecycle - 2026-12-19

Normal graph publication now performs the source lifecycle automatically. After
the staged graph passes validation, `pipeline.py` builds/reuses the durable
`data/source_archive/` records, verifies archive-to-corpus correspondence and
only then calls the existing raw-hash/integrity-gated cleanup. Raw `.html` and
`.html.gz` payloads are therefore disposable; metadata JSON, canonical section
text, raw-page hashes, text hashes, parser provenance, links and archive-only
replay remain. If archive verification or cleanup fails, the graph remains
published and the cleanup status is recorded as `deferred` for a safe retry.
`build-clean-compare` explicitly skips this mutation so clean/incremental
equivalence remains a read-only comparison of the same source inputs.

Focused lifecycle tests pass for successful purge and archive-verification
deferral; no existing extracted data was removed by this code change.

### Bounded CC/SB acquisition and archive-backed publication - 2026-12-19 (latest)

The latest bounded pair acquired 20 CC pages and 20 SB pages, adding 65 and
89 canonical passages respectively, with zero failures. The queue now records
3,497 completed / 22,728 pending / 0 failed pages and the corpus contains
127,486 passages.

The extracted archive now contains 3,498 pages and 69,839 sections; archive
verification passed. Incremental extraction reused 127,332 records and
reprocessed only the 154 new passages. Snapshot `build-7194fff88d4aa026`
published 127,486 passages, 127,656 entities and 259,657 assertions; all
assertions passed validation. Staged validation peak RSS was 1,837.30 MB and
build peak RSS was 3,366.61 MB. Fifteen unchanged artifacts were reused and 23
rollback files were hard-linked.

The guarded raw-source purge removed the 40 new HTML payloads and reclaimed
3,407,360 bytes. Raw `.html` and `.html.gz` counts are zero. Archive replay,
restoration verification and catalog verification pass; the catalog now has
7,758 artifacts and 27 dependencies. No semantic candidates were promoted.

### Bounded CC/SB acquisition and archive-backed publication - 2026-12-19 (latest)

The latest bounded pair acquired 20 CC pages and 20 SB pages, adding 64 and
98 canonical passages respectively, with zero failures. The queue now records
3,457 completed / 22,768 pending / 0 failed pages and the corpus contains
127,332 passages.

The extracted archive now contains 3,458 pages and 69,685 sections; archive
verification passed. Incremental extraction reused 127,170 records and
reprocessed only the 162 new passages. Snapshot `build-e045eaa13ec937e7`
published 127,332 passages, 127,502 entities and 259,347 assertions; all
assertions passed validation. Staged validation peak RSS was 1,836.08 MB and
build peak RSS was 3,129.23 MB. Fifteen unchanged artifacts were reused and 23
rollback files were hard-linked.

The guarded raw-source purge removed the 40 new HTML payloads and reclaimed
3,378,401 bytes. Raw `.html` and `.html.gz` counts are zero. Archive replay,
restoration verification and catalog verification pass; the catalog now has
7,678 artifacts and 27 dependencies. No semantic candidates were promoted.

### Bounded CC/SB acquisition and archive-backed publication - 2026-12-19 (latest)

The latest bounded pair acquired 20 CC pages and 20 SB pages, adding 65 and
89 canonical passages respectively, with zero failures. The queue now records
3,417 completed / 22,808 pending / 0 failed pages and the corpus contains
127,170 passages.

The extracted archive now contains 3,418 pages and 69,523 sections; archive
verification passed. Incremental extraction reused 127,016 records and
reprocessed only the 154 new passages. Snapshot `build-4b8d6823bc5a37cd`
published 127,170 passages, 127,340 entities and 259,023 assertions; all
assertions passed validation. Staged validation peak RSS was 1,870.95 MB and
build peak RSS was 3,360.66 MB. Fifteen unchanged artifacts were reused and 23
rollback files were hard-linked.

The guarded raw-source purge removed the 40 new HTML payloads and reclaimed
3,392,863 bytes. Raw `.html` and `.html.gz` counts are zero. Archive replay,
restoration verification and catalog verification pass; the catalog now has
7,598 artifacts and 27 dependencies. No semantic candidates were promoted.

### Bounded CC/SB acquisition and archive-backed publication - 2026-12-19 (latest)

The latest bounded pair acquired 20 CC pages and 20 SB pages, adding 64 and
85 canonical passages respectively, with zero failures. The queue now records
3,377 completed / 22,848 pending / 0 failed pages and the corpus contains
127,016 passages.

The extracted archive now contains 3,378 pages and 69,369 sections; archive
verification passed. Incremental extraction reused 126,867 records and
reprocessed only the 149 new passages. Snapshot `build-745c907c98c4fa8e`
published 127,016 passages, 127,186 entities and 258,715 assertions; all
assertions passed validation. Staged validation peak RSS was 1,887.36 MB and
build peak RSS was 3,325.32 MB. Fifteen unchanged artifacts were reused and 23
rollback files were hard-linked.

The guarded raw-source purge removed the 40 new HTML payloads and reclaimed
3,407,693 bytes. Raw `.html` and `.html.gz` counts are zero. Archive replay,
restoration verification and catalog verification pass; the catalog now has
7,518 artifacts and 27 dependencies. No semantic candidates were promoted.

### Bounded CC/SB acquisition and archive-backed publication - 2026-12-19 (latest)

The latest bounded pair acquired 20 CC pages and 20 SB pages, adding 65 and
88 canonical passages respectively, with zero failures. The queue now records
3,337 completed / 22,888 pending / 0 failed pages and the corpus contains
126,867 passages.

The extracted archive now contains 3,338 pages and 69,220 sections; archive
verification passed. Incremental extraction reused 126,714 records and
reprocessed only the 153 new passages. Snapshot `build-4228f60b409f264f`
published 126,867 passages, 127,037 entities and 258,417 assertions; all
assertions passed validation. Staged validation peak RSS was 1,843.57 MB and
build peak RSS was 3,323.63 MB. Fifteen unchanged artifacts were reused and 23
rollback files were hard-linked.

The guarded raw-source purge removed the 40 new HTML payloads and reclaimed
3,369,053 bytes. Raw `.html` and `.html.gz` counts are zero. Archive replay,
restoration verification and catalog verification pass; the catalog now has
7,438 artifacts and 27 dependencies. No semantic candidates were promoted.

### Bounded CC/SB acquisition and archive-backed publication - 2026-12-19 (latest)

The latest bounded pair acquired 20 CC pages and 20 SB pages, adding 70 and
88 canonical passages respectively, with zero failures. The queue now records
3,297 completed / 22,928 pending / 0 failed pages and the corpus contains
126,714 passages.

The extracted archive now contains 3,298 pages and 69,067 sections; archive
verification passed. Incremental extraction reused 126,556 records and
reprocessed only the 158 new passages. Snapshot `build-1fa14743ce29af0a`
published 126,714 passages, 126,884 entities and 258,111 assertions; all
assertions passed validation. Staged validation peak RSS was 1,862.26 MB and
build peak RSS was 3,218.69 MB. Fifteen unchanged artifacts were reused and 23
rollback files were hard-linked.

The guarded raw-source purge removed the 40 new HTML payloads and reclaimed
3,613,681 bytes. Raw `.html` and `.html.gz` counts are zero. Archive replay,
restoration verification and catalog verification pass; the catalog now has
7,358 artifacts and 27 dependencies. No semantic candidates were promoted.
The focused storage/archive/pipeline regression set passed 25 tests in 40.30s.

### Verified extracted-source lifecycle and bounded CC/SB publication - 2026-12-19 (current)

The current bounded acquisition added 65 CC passages and 90 SB passages with
zero page failures. The authoritative queue now records 3,257 completed,
22,968 pending and 0 failed source pages; the canonical corpus contains
126,556 passages. The extracted source archive contains 3,258 content-addressed
pages and 68,909 sections, and archive verification passed with zero failures.

Incremental extraction reused the existing records and reprocessed only the
155 newly acquired passages across the two deltas. The single validated
publication is snapshot `build-f486107af72bb98d` with 126,556 passages,
126,726 entities and 257,795 assertions; all assertions passed validation.
Build peak RSS was 3,318.03 MB and staged validation peak RSS was 1,869.45 MB.
No semantic candidate was promoted.

After archive and graph gates, the guarded raw-source purge removed the 40
newly acquired HTML payloads and reclaimed 3,443,461 bytes. There are now zero
`.html` and `.html.gz` files. The retained metadata and extracted archive pass
source replay, restoration verification and catalog verification; the catalog
contains 7,278 artifacts and 27 dependencies. Exact original HTML bytes are
not retained; raw-page hashes, URLs, parser provenance, canonical passages and
the archive-backed replay representation remain available for verification
without another download.

### Batched CC/SB acquisition and single graph publication - 2026-12-19 (batch 2)

Two bounded source batches were acquired before graph publication: 20 CC pages
added 62 passages and 20 SB pages added 96 passages, with zero failures in
either batch. The queue is now 3,217 completed / 23,008 pending / 0 failed.
The extracted archive verifies 3,218 pages and 68,754 sections with zero
failures.

Each source delta was archived and passed incremental extraction; 126,305
existing records were reused and only 158 new passages were processed. One
graph publication then produced snapshot `build-38d8105a4ce1d066` with
126,401 passages, 126,571 entities and 257,485 assertions; all assertions
passed validation. Staged validation took 340.271 seconds, with 1,837.35 MB
peak staged RSS and 3,315.77 MB peak build RSS. Publication reused 15
byte-identical artifacts and hard-linked all 23 rollback files.

After publication, the guarded purge removed 40 raw HTML files (3,539,514
bytes reclaimed). No raw HTML/gzip files remain; archive-only replay and
restoration verification still pass.

### Batched CC/SB acquisition and single graph publication - 2026-12-19

Two bounded source batches were acquired before graph publication: 20 CC pages
added 66 passages and 20 SB pages added 95 passages, with zero failures in
either batch. The queue is now 3,177 completed / 23,048 pending / 0 failed.
The extracted archive verifies 3,178 pages and 68,596 sections with zero
failures.

Each source delta was archived and passed incremental extraction; 126,148
existing records were reused and only 161 new passages were processed. One
graph publication then produced snapshot `build-88ab121b47624a2d` with
126,243 passages, 126,413 entities and 257,169 assertions; all assertions
passed validation. Staged validation took 152.107 seconds, with 1,822.46 MB
peak staged RSS and 3,304.30 MB peak build RSS. Publication reused 16
byte-identical artifacts and hard-linked all 23 rollback files.

After publication, the guarded purge removed 40 raw HTML files (3,353,736
bytes reclaimed). No raw HTML/gzip files remain; archive-only replay and
restoration verification still pass.

### Bounded SB acquisition and incremental graph publication - 2026-12-19 (batch 2)

The resumable source queue processed 20 Śrīmad-Bhāgavatam pages with zero
failures and added 98 canonical passages. The queue is now 3,137 completed /
23,088 pending / 0 failed. The extracted source archive verifies 3,138 pages
and 68,435 sections with zero failures.

Incremental extraction reused 125,984 records and processed only the 98 new
passages. The graph compiler published snapshot `build-862843db4142d0dd` with
126,082 passages, 126,252 entities and 256,847 assertions; all assertions
passed validation. Publication reused 15 byte-identical artifacts and
hard-linked all 23 rollback files. Build peak RSS was 3,313.81 MB; staged
validation peak RSS was 1,870.97 MB. No candidate promotion occurred.

The guarded source purge then removed the 20 raw HTML files from this batch
(1,787,929 bytes reclaimed). The archive, metadata, source hashes and graph
remain available for archive-only replay.

### Bounded CC acquisition and incremental graph publication - 2026-12-19 (batch 3)

The resumable source queue processed 20 Caitanya-caritāmṛta pages with zero
failures and added 64 canonical passages. The queue is now 3,117 completed /
23,108 pending / 0 failed. The extracted source archive verifies 3,118 pages
and 68,337 sections with zero failures.

Incremental extraction reused 125,920 records and processed only the 64 new
passages. The graph compiler published snapshot `build-f6f25fa8b844c0ad` with
125,984 passages, 126,154 entities and 256,651 assertions; all assertions
passed validation. Publication reused 15 byte-identical artifacts and
hard-linked all 23 rollback files. Build peak RSS was 3,295.05 MB; staged
validation peak RSS was 1,811.85 MB. No candidate promotion occurred.

The guarded source purge then removed the 20 raw HTML files from this batch
(1,621,303 bytes reclaimed). The archive, metadata, source hashes and graph
remain available for archive-only replay.

### Bounded CC acquisition and incremental graph publication - 2026-12-19

The resumable source queue processed 20 Caitanya-caritāmṛta pages with zero
failures and added 63 canonical passages. The queue is now 3,097 completed /
23,128 pending / 0 failed. The extracted source archive now verifies 3,098
pages and 68,273 sections with zero failures.

Incremental extraction reused all 125,857 existing records and processed only
the 63 new passages. The graph compiler published snapshot
`build-d8ba67937ca336c9` with 125,920 passages, 126,090 entities and 256,523
assertions; all assertions passed validation. Publication reused 16
byte-identical artifacts, hard-linked all 23 rollback files and retained one
validated rollback snapshot. Build peak RSS was 3,253.93 MB; staged validation
peak RSS was 1,806.89 MB. No candidate promotion occurred.

### Bounded SB acquisition and incremental graph publication - 2026-12-19

The resumable source queue processed 20 previously pending Śrīmad-Bhāgavatam
pages with zero failures and added 96 canonical passages. The queue is now
3,077 completed / 23,148 pending / 0 failed. The extracted source archive was
extended and verified at 3,078 pages and 68,210 sections with zero failures.

The extraction cache preserved incremental behavior: after the alias-aware
dependency correction, the final cache contains 125,857 records with all
125,857 reused and 0 reprocessed during graph publication. The graph compiler
published snapshot `build-881dd7830aadb939` with 125,857 passages, 126,027
entities and 256,397 assertions; all assertions passed validation. Publication
reused 15 byte-identical artifacts, hard-linked all 23 rollback files and kept
one rollback snapshot. Build peak RSS was 3,294.04 MB; staged validation peak
RSS was 1,805.07 MB. No candidate was promoted by this acquisition batch.

### Source-aware passage duplicate policy - 2026-12-19

Added `passage_deduplication.py` and the append-only-compatible
`registry/passage_aliases.jsonl` registry. It classifies the current 4,226
exact-text groups using source kind, URL, work/edition, locator, section type,
source order, text hash and raw-page hash. Only 16 groups met every identity
condition, producing 25 deterministic alias records in 20.212 seconds. The
other 4,210 groups remain intact because they are cross-source mirrors,
cross-location reuse, or records with distinct locators. No corpus, graph,
evidence or provenance row was deleted or rewritten. The storage catalog now
tracks the alias registry's corpus and overlap-report dependencies.

`incremental_extraction.py` now consumes the alias registry only when the
canonical extraction record is valid for the current dependency fingerprint.
It clones exact evidence spans to the alias passage with newly derived mention
IDs and records `complete_alias_reuse`, so provenance remains addressable while
the duplicate text is not rescanned. A focused test covers the alias-reuse
counter; the full extraction cache was not needlessly rebuilt.

### Peak-memory validation telemetry - 2026-12-19

The read-only graph validator completed successfully against the published
snapshot: 125,761 passages, 125,931 entities and 256,205 assertions, with zero
failures. The persistent 125,761-row passage index was reused. The measured
runtime was 802.143 seconds (797.489 seconds in assertion/evidence validation);
the process RSS sampler reported 42.10 MB before validation, 89.95 MB peak and
55.59 MB after validation (13.49 MB net delta). This is a real Windows process
memory measurement, not CPU utilization or a liveness proxy. The run was
read-only with respect to semantic data.

The focused source/archive/storage/catalog/pipeline/lifecycle/registry suite
now passes 35 tests. Source archive verification is now at 3,098 pages and
68,273 sections with zero failures, ChatGPT archive verification remains at 76
bundles with zero failures, the artifact catalog verifies 6,958 artifacts with
zero changes, and `storage_manager.py restore-verify` passes all six replay and
integrity checks.

The final guarded source purge removed the last 40 raw HTML files (3,346,342
bytes reclaimed) after archive and graph gates passed. The retained source
layer is now 3,098 metadata records plus 3,098 compressed extracted archive
records; no raw `.html` or `.html.gz` files remain.

### Scoped exact-duplicate hard-link deduplication - 2026-12-19

The content-hash audit identified 18 duplicate groups across 46 logical paths.
The guarded `storage_manager.py deduplicate --execute` operation was limited to
generated graph/report paths, verified every source and destination SHA-256,
and replaced 21 redundant physical copies in 14 groups with hard links. All
logical paths remain present and future replacement-style writers detach safely.
The first graph/report pass reclaimed 121,129,988 physical bytes. A second,
compatibility-scoped pass covered the byte-equivalent
`registry/candidates.jsonl`/`registry/normalized_candidates.jsonl` pair and
reclaimed a further 75,547,820 physical bytes. The combined physical
reclamation was 196,677,808 bytes. A third pass then covered two explicitly
allowlisted immutable derived-cache pairs and reclaimed a further 1,193,978
physical bytes. A fourth pass covered the duplicate Batch 13 provenance report
pair and reclaimed a further 1,235 physical bytes. Combined scoped reclamation
is now 197,873,021 bytes, and the
physical estimate is approximately 3.167 GiB while the conservative logical
budget remains 3.352 GiB. The registry writer restores its compatibility link
after matching atomic writes; all other registry, corpus, source-archive and
cache files remain excluded. Graph validation subsequently passed 125,761 passages, 125,931
entities and 256,205 assertions with zero failures.
The validation runtime was 237.339 seconds with the 125,761-row passage index
reused.

Registry validation after the compatibility relink passed 134,972/134,972
evidence checks, with zero duplicate IDs or invalid rows. The current storage
audit reports 18 duplicate groups across 46 logical paths and 17 hard-linked
groups. The only remaining duplicate group is zero-byte data, so physical
reclaimable bytes are now zero.

### Read-only restoration verification - 2026-12-19

Added `storage_manager.py restore-verify` and regression coverage. The current
report passes all six checks: graph integrity, extracted source archive,
archive-only source replay, retained rollback snapshot, ChatGPT archive and
artifact catalog. It verified 3,058 source pages/68,114 sections, rendered a
local archived page without network access, checked 76 compressed ChatGPT
bundles, and confirmed the 23-file rollback snapshot is readable. The command
is read-only apart from its own report and is now the required pre-migration
restoration gate.

Source-archive verification now also reports content-hash reuse potential. The
current 3,058 acquired pages contain 3,058 unique raw payload hashes and 3,058
unique extracted payload hashes, so no source payload deduplication is being
claimed or forced; distinct URL provenance remains intact.

### Copy-on-write graph publication - 2026-12-19

Graph publication now prefers hard links for rollback files and reuses
byte-identical staged artifacts rather than replacing the current files. A
copy fallback remains for filesystems that reject hard links. Regression tests
cover both the hard-linked rollback path and the unchanged-artifact reuse path;
all publication operations remain atomic and candidate/review boundaries are
unchanged.

### ChatGPT batch archive cleanup - 2026-12-18

All 38 reconciled ChatGPT batches (6-43 and the other reconciled bundles) were
already represented by 18,777 valid-completed readings and immutable lifecycle
receipts. The verified archive contains 76 deterministic gzip bundles and
`chatgpt_lifecycle.py verify-archive` passes all 38 archive rows with zero
failures. The guarded archive cleanup removed only the 76 redundant working
manifest/reading copies; receipts, archive index, compressed bundles,
authoritative task/result ledgers, candidate evidence and review data remain.
`data/ChatGPT/` fell from 169,470,138 to 47,606,844 bytes, reclaiming
121,863,294 bytes without changing semantic results.

The lifecycle receipt builder was then made archive-backed. A clean rebuild
after the working-file removal reconstructed all 38 `RECONCILED` batches and
18,777 valid-completed rows from the compressed bundles, appended no duplicate
receipts, and `verify-archive` passed all 76 bundles. The focused lifecycle
tests now cover both working-file and archive-only receipt reconstruction.

### Final extracted-source lifecycle verification - 2026-12-18

The retained-source workflow is verified end to end. The archive contains
3,058 acquired pages and 68,114 canonical sections; `source_archive.py verify`
reports zero archive, raw-hash, section-text-hash, index-hash or corpus
correspondence failures. The acquisition cache contains 3,058 metadata records,
zero raw `.html` payloads, zero `.html.gz` payloads and 3,058 verified
archive-backed records. `Fetcher(archive_only=True)` replayed an archived page
from `data/source_archive/` with no network request and preserved the original
raw-page hash and extracted-section hash.

`storage_manager.py verify` reports a passed graph-integrity gate and a passed
source-cache/archive gate. The current storage audit is 7,044 files and
3,720,531,478 bytes (3.465 GiB), with a normal ingestion budget. The persistent
catalog contains 6,874 artifacts and 24 dependency edges; catalog verification
reports zero changed artifacts. The focused source-archive, storage, catalog,
normalized-store, pipeline and lifecycle regression suite passes 29 tests.

### Bounded CC acquisition batch 4 and archive-backed publication - 2026-12-18

The bounded Caitanya-caritāmṛta crawl processed 20 pages with zero failures and
added 66 canonical sections. The authoritative queue checkpoint is now 3,057
completed / 23,168 pending pages, with no failed pages; the corpus contains
125,761 canonical passages. The extracted source archive covers 3,058 pages and
68,114 sections, and `source_archive.py verify` passed with zero failures. Raw
HTML and `.html.gz` payload counts remain zero; source metadata and the
content-addressed extracted replay records are retained.

Cached incremental publication `build-fc4065d4d138bfdb` matches the current
corpus hash and validates 125,761 passages, 125,931 entities and 256,205
assertions with zero failures. Indexed validation took 216.775 seconds and one
verified rollback snapshot remains. The storage audit reports 4,151,828,709
bytes (3.867 GiB), normal budget status, and 120.7 GiB free disk. The cleanup
history ledger now contains an append-only receipt for the guarded lifecycle
operation; the focused storage/pipeline/catalog suite remains green (15 tests).

The archive is now the local source-verification and reproducibility layer:
canonical section text, passage IDs, source hashes, URLs, parser metadata,
links and extracted hashes are loaded from `data/source_archive/` without a
network request. `pipeline.py --archive-only` refuses any page not present in
that verified archive, so future replay does not trigger another download.

### Read-only repository-size guard - 2026-12-18

`python storage_manager.py repo-check --write-manifest` now provides a
no-mutation pre-push check and a complete
`reports/repository_migration_manifest.jsonl`. The current Git index contains
7,328 generated/local files (2,957,881,881 present working-tree bytes), 3,848
tracked paths absent from the working tree (including removed raw HTML), and
21 tracked files larger than 50 MiB. The guard and manifest record these facts
and recommend an owner-approved migration; they do not delete files or rewrite
Git history.

The refreshed content-hash storage audit finds 18 exact duplicate file groups
across 46 files, representing 197,873,451 potentially reclaimable bytes. The
largest groups are the current graph versus its one retained rollback snapshot
and the byte-identical `registry/candidates.jsonl` /
`registry/normalized_candidates.jsonl` pair. They remain untouched because
snapshot and provenance equivalence must be proven before any cleanup.

### Guarded rebuildable-index cleanup - 2026-12-18

The current overlap audit was refreshed against all 125,761 passages before
cleanup (`reports/passage_overlap_audit.json`, 4,226 exact groups and 59,302
near-duplicate pairs). Its 434,593,792-byte SQLite index was confirmed
rebuildable from `audit_passage_overlap.py` and removed only through the
explicit `storage_manager.py cleanup --execute --remove-rebuildable-indexes`
transaction. The report, source corpus, graph and provenance remain intact;
the append-only cleanup receipt records 434,593,685 bytes reclaimed. The
post-cleanup audit is 7,037 files / 3,718,100,931 bytes (3.463 GiB), with the
graph and source archive integrity gates still passing.

### Normalized SQLite migration evaluation - 2026-12-18

`normalized_store.py build` created a transactional relational candidate and
`normalized_store.py verify` reconstructed every source row with zero digest,
schema or foreign-key failures. It retained 121,571 unique passage texts for
125,761 provenance-specific passages and materialized 125,931 entities,
256,205 assertions, 130,444 evidence records, 256,205 provenance rows and
337,854 mentions. The 1,048,518,656-byte database took 173.354 seconds to
build and 77.239 seconds to verify. Since it did not improve measured active
storage or runtime, the candidate was removed with the guarded cleanup command;
the parity reports and builder remain as migration evidence.
The current live audit, including those retained reports, migration manifest and
normalized builder/test artifacts, is 7,044 files / 3,720,531,419 bytes (3.465
GiB).

### Bounded SB acquisition batch 3 and publication - 2026-12-18

The next bounded SB crawl processed 10 pages with zero failures and added 47
canonical sections. The queue checkpoint is now 3,037 completed / 23,188
pending items and the corpus contains 125,695 passages. The extracted archive
now covers 3,038 pages and 68,048 sections; verification passed with zero
failures, and 10 raw payloads were removed only after the archive gate
(980,650 bytes reclaimed).

Cached incremental publication `build-07901b5b2c623878` matches the current
corpus hash and validates 125,695 passages, 125,865 entities and 256,073
assertions with zero failures. Indexed validation took 242.598 seconds and
one rollback snapshot remains. Storage is normal at approximately 3.866 GiB.

### Validator timing instrumentation - 2026-12-18

The existing validator now records entity-load, passage-index, assertion-check,
and total timings plus whether the SQLite passage index was reused. A read-only
run over the current published snapshot passed all 255,979 assertions with
zero failures in 201.926 seconds: entity loading 0.685 seconds, reused index
0.332 seconds, and assertion validation 200.909 seconds. (The preceding
post-revert run measured 177.682 seconds; the variation is runtime noise.)
This confirms the
remaining measured bottleneck is per-assertion evidence validation, not source
index construction; no validation behavior or acceptance boundary changed.
The focused pipeline/storage test batch passed 14 tests.

An 8,192-entry LRU experiment was measured and rejected: it achieved only a
3.401% hit rate and increased one run from 199.642 to 206.060 seconds. The
cache was removed; no acceptance or evidence-validation behavior was changed.

The read-only validator also now preserves `passed_published_snapshot` when
the graph's publication record is valid. This keeps the storage integrity gate
consistent after a manual validation run; the refreshed audit reports all
integrity checks passed and cleanup remains safe.

### Bounded CC acquisition batch and publication - 2026-12-18

The next bounded CC crawl processed 10 pages with zero failures and added 34
canonical sections. The queue checkpoint is now 3,027 completed / 23,198
pending items and the corpus contains 125,648 passages. The extracted archive
now covers 3,028 pages and 68,001 sections; verification passed with zero
failures, and nine raw payloads were removed only after the archive gate
(716,513 bytes reclaimed).

Cached incremental publication `build-53d0a36458a93829` matches the current
corpus hash and validates 125,648 passages, 125,818 entities and 255,979
assertions with zero failures. Indexed validation took 181.501 seconds and
one rollback snapshot remains. Storage is normal at approximately 3.866 GiB.

### Bounded SB acquisition batch 2 and publication - 2026-12-18

The next bounded SB crawl processed 10 pages with zero failures and added 45
canonical sections. The queue checkpoint is now 3,017 completed / 23,208
pending items and the corpus contains 125,614 passages. The extracted archive
was extended to 3,019 pages and 67,973 sections, verified with zero failures,
and the 10 raw payloads were removed only after that gate (871,328 bytes
reclaimed).

Cached incremental publication `build-0a5c50934093d475` now matches the corpus
hash and validates 125,614 passages, 125,784 entities and 255,910 assertions
with zero failures. The indexed validation phase took 203.297 seconds; one
rollback snapshot remains. Storage remains normal at approximately 3.865 GiB.

### Bounded SB acquisition and incremental publication - 2026-12-18

The rights-aware crawler processed one pending SB page with the configured
10-second minimum delay: five new canonical sections were acquired, zero
pages failed, and the queue checkpoint advanced to 3,007 completed / 23,218
pending items. Recovery replay also incorporated 18 persisted delta records
(14 passages and 4 hierarchy rows) without malformed records.

The new page was added to the extracted source archive and verified before its
raw payload was purged. The archive now covers 3,009 pages and 67,928
sections, with zero archive/corpus/hash failures and zero raw HTML payloads.
The existing cached incremental compiler then published snapshot
`build-b179a016b56878be`: 125,569 passages, 125,739 entities and 255,820
assertions, validated with zero failures. The build/validation runtime was
547.455 seconds; one rollback snapshot is retained.

### Inventory and source-queue reconciliation - 2026-12-18

`reconcile_inventory.py` was run against the current queue, hierarchy, corpus,
and Chroma import report. The catalog now has explicit live statuses rather
than leaving every work as `pending`: 25 works are `imported` with
`complete_candidate` coverage, two works (`sb` and `cc`) are `pending` with
partial coverage, and two catalog entries (`transcripts` and `letters`) are
explicitly `unavailable` locally. Queue evidence is preserved per work; no
work was falsely marked source-complete. The compliance audit was refreshed
and correctly remains incomplete until the SB/CC queues and missing catalog
sources are resolved.

### ChatGPT lifecycle receipts - 2026-12-18

38 immutable receipts now cover 18,777 manifest/readings rows. All matched
valid-completed result and task-ledger records, remain candidate-only, and are
idempotent on rebuild.

The read-only goals audit was refreshed against the live graph and corpus after
these storage changes: 7 gates are complete and 3 remain incomplete
(catalog/denominator closure, qualified semantic evaluation and overall
definition of done). No graph compilation or semantic extraction was run.

Final storage audit after the receipt/catalog refresh reports 6,939 active
non-Git files and 4,135,082,426 bytes. The source layer has 3,008 metadata
records plus 3,008 verified archive payloads, zero raw HTML/gzip payloads and
zero missing source payloads; the published graph integrity gate remains
125,550 passages / 125,720 entities / 255,782 assertions with zero failures.

Storage thresholds are now enforced at ingestion boundaries. The live budget
report measures 3.851 GiB of project storage, approximately 127.0 GiB free
disk, and a normal gate; the configured 12 GiB critical threshold blocks new
crawl, direct ingestion and result-import writes until cleanup is completed.

The reconciled ChatGPT bundles now have a second durable layer: 38 deterministic
gzip archives (76 manifest/reading files) under `data/ChatGPT/archive/`. The
archive verifier passes every source SHA-256 and row-count check; original
working files remain untouched and candidate/review data is unchanged.

## 2026-12-18 - Extracted source archive and verified raw-page removal

The durable source layer is now separated from the acquisition cache. A
content-addressed `data/source_archive/` was built from the existing cache and
canonical corpus without network access: 3,008 source URLs, 2,955 direct
Vedabase pages, 53 navigation/catalog pages, 67,923 direct canonical sections,
and 640 extracted navigation blocks. `reports/source_archive_verification.json`
reports zero archive-file, raw-source-hash, section-text-hash, index-hash or
corpus-correspondence failures.

After the archive gate and the graph-integrity gate passed, the explicit
`storage_manager.py cleanup --execute --purge-source-html` transaction removed
all 3,008 raw HTML/gzip payloads while retaining all 3,008 metadata files and
the extracted archive. The fetcher was tested against a removed page and
returned a parser-compatible archive representation with the original raw
source hash; deterministic parsing produced the expected three sections.
Active storage fell from 4,204,814,897 to 4,118,663,271 bytes, reclaiming
86,151,626 bytes. This is an extracted replay layer: the original HTML byte
hash is retained, while evidence replay uses canonical passage text and its
text hash. Exact HTML-byte replay remains an optional separate retention
policy.

The persistent `cache/storage_catalog.sqlite3` index was then rebuilt over
6,842 stable artifacts with 18 explicit corpus/source-archive/registry/graph
dependencies, including the existing SQLite passage-validation view and
ChatGPT archive. Catalog
verification passes with zero changed, missing or hash-mismatched artifacts and
the indexed view's source hash matches the authoritative corpus.

## 2026-12-18 - Storage lifecycle baseline and verified reclamation

The optimization objective and the repository's authoritative `goals.md` were
read in full. A read-only audit measured 14,119 files and 7,745,514,173 bytes
(7.22 GiB) including 3,009,477,304 bytes (2.80 GiB) of Git objects. The active
working-tree artifacts were 4,736,126,277 bytes before cleanup. The largest
categories were `cache/` (1.79 GiB), `graph/` (1.50 GiB), `registry/` (0.85
GiB), and `corpus/` (0.27 GiB).

The content-hash audit found 17 exact duplicate groups across 49 files, with
196,802,102 bytes theoretically reclaimable if one copy is retained. No
authoritative duplicate was deleted. The graph validation gate was current and
passed 125,550 passages, 125,720 entities and 255,782 accepted assertions with
zero failures. One 280,960,105-byte staging directory was 76 hours old; one
rollback snapshot was retained.

`storage_manager.py` and `config/storage_policy.json` now provide audit,
verification, dry-run cleanup, explicit cleanup execution, lossless source
compression, snapshot retention and stale-staging controls. `pipeline.py` now
reads `.html.gz` caches transparently and records bounded rollback retention
after validated publication. Three focused storage tests and Python compile
checks passed.

The reviewed cleanup executed only after the graph integrity gate passed. Of
3,008 cached page payloads, 2,955 direct-source pages were compressed losslessly
after raw-hash verification; 53 unmatched catalog/index pages remain as raw
HTML. All 3,008 compressed/raw payloads passed post-cleanup decompression and
hash verification. The stale staging directory was removed, the current
rollback snapshot was retained, and no corpus, registry, accepted graph,
review, evidence or ChatGPT reading was deleted. Measured active storage fell
from 4,739,573,172 to 4,184,694,293 bytes, reclaiming 554,878,879 bytes.
Reports: `reports/storage_audit.json`, `reports/storage_cleanup.json` and
`reports/storage_verification.json`.

## 2026-12-18 - Canonical passage overlap audit

The 125,550-record canonical corpus was audited without all-pairs comparison.
Unicode NFKC/casefold/whitespace-normalized SHA-256 groups found 4,164 raw
exact-text groups. Provenance review classifies 2,998 as Chroma/direct
same-URL mirrors and 1,112 as repeated scriptural or boilerplate text across
URLs. The remaining 54 groups are same-source, same-URL duplicate records
(all with the same raw hash); they remain unchanged pending an explicit
deduplication decision.

The bounded 12-word shingle index generated 86,870 candidate pairs and 59,178
raw substantial-overlap pairs. Of these, 11,513 are exact-text pairs already
counted above; the 47,665 non-exact pairs are all classified by provenance as
cross-source representations, same-work chapter/section representations,
same-URL quote/format variants or cross-work scriptural reuse. Thus zero
near-overlap pairs remain unclassified after review, but the raw pair count is
not zero. The index contains 7,578,209 shingles and 1,351,166 uncommon
12-grams (postings capped at 100).

No passage records were modified. Source-span overlap is not applicable:
none of the 125,550 records exposes `source_id`, `start_offset` and
`end_offset`. Full details, examples and acceptance flags are in
`reports/passage_overlap_audit.json`; the reproducible indexer is
`audit_passage_overlap.py`.

## 2026-12-17 - ChatGPT batches 6-43 reconciliation and graph integration

All ChatGPT reading bundles in `data/ChatGPT` for batches 6–43 were
reconciled against their manifests and the current canonical corpus. The
bundles contain 18,777 distinct task/readings (batches 6–40: 17,500; batch 41:
288; batch 42: 500; batch 43: 489). Every row passed task identity, source-hash,
ontology, schema, execution-status and exact-evidence validation. There were
zero rejected rows, duplicate task IDs or missing source passages.

The existing result ledger now contains 18,777 valid completed rows for these
bundles (20,989 valid completed rows overall), and all 18,777 corresponding
semantic task-ledger rows are `completed`. Candidate publication is durable and
idempotent: 28 staged chunks (13,777 rows: 27 × 500 plus 277) account for all
but the first 500-row chunk of the 14,277 rows that were missing before this
reconciliation; the earlier 4,500 rows were already present. That first chunk
was durable in the candidate/result ledgers before the wrapper crashed and was
reconciled in the task ledger without re-importing candidates.

The incremental graph snapshot `build-655eaddeeb1c6fed` validated 125,550
passages with zero assertion failures and now records 125,720 entities,
337,536 mentions, 255,782 accepted structural/deterministic assertions and
27,187 candidate assertions. The imported ChatGPT layer is visible as
candidate-only artifacts: 6,387 relationship, 55,030 entity and 5,641 event
candidate rows. No model-generated assertion was promoted; semantic review and
rights/coverage gates remain open. Evidence and checkpoint details are in
`reports/chatgpt_batches_6_43_integration.json`.

## 2026-12-16 - SB bounded acquisition and publication (batch 6)

The bounded SB crawl processed 100 source URL records and added 457 canonical
passages. No new navigation items, failed pages, malformed records or recovery
records were reported. The authoritative checkpoint now contains 125,292
passages, 2,923 completed source URL records and 23,302 pending URL records.

Incremental discovery selected 457 new passage IDs and merged 602 candidate
rows, adding 20 candidate records after 2,095/2,095 evidence checks passed.
Registry validation reports 25,879 normalized candidates, 8,878 unresolved or
review-required candidates, zero duplicate IDs and 112,283/112,283 valid
evidence checks. Five contextual identity groups contain 3,870 validated
mentions; promotion remains disabled.

Snapshot `build-83039ac1ac70c4e8` matches corpus hash
`2660fffae7c85536dcae81082206dd2cfcdbff90036d13dc752f023369b5caa8` and
validates 255,266 accepted assertions with zero failures. Current graph totals
are 125,462 entities, 337,293 mentions, 255,266 accepted assertions and 22,255
candidate assertions. The semantic evaluation remains provisional and
unadjudicated; 23,302 source URL records remain pending.

## 2026-12-16 - CC bounded acquisition and publication (batch 6)

The bounded CC crawl processed 100 source URL records and added 332 canonical
passages. No new navigation items, failed pages, malformed records or recovery
records were reported. The authoritative checkpoint now contains 124,835
passages, 2,823 completed source URL records and 23,402 pending URL records.

Incremental discovery selected 332 new passage IDs and merged 361 candidate
rows, adding 16 candidate records after 1,246/1,246 evidence checks passed.
Registry validation reports 25,859 normalized candidates, 8,878 unresolved or
review-required candidates, zero duplicate IDs and 112,198/112,198 valid
evidence checks. Five contextual identity groups contain 3,869 validated
mentions; promotion remains disabled.

Snapshot `build-40bfc4bc6211fa90` matches corpus hash
`3dd786d86ee40350ca367d68c8fcd3aa8d3cb8c60a6aaf749bc89a751d2261e2` and
validates 254,350 accepted assertions with zero failures. Current graph totals
are 125,005 entities, 336,625 mentions, 254,350 accepted assertions and 22,229
candidate assertions. The semantic evaluation remains provisional and
unadjudicated; 23,402 source URL records remain pending.

## 2026-12-16 - SB bounded acquisition and publication (batch 5)

The bounded SB crawl completed 100 requested source URL records in two
restart-safe segments. The first segment persisted 80 pages before a queue-save
interruption; the queue remained valid and the resumed segment completed the
remaining 20 pages and recovered one in-progress page. Across the batch, 467
canonical passages were added, with no failed pages, malformed records or new
navigation items. The checkpoint now contains 124,503 passages, 2,723 completed
source URL records and 23,502 pending URL records.

Incremental discovery selected 467 new passage IDs and validated 565 candidate
rows with 2,197/2,197 evidence checks passing. All 565 rows were idempotent
matches in the existing candidate registry, so no new candidate identity was
created in this delta. Registry validation reports 25,843 normalized
candidates, 8,878 unresolved or review-required candidates, zero duplicate IDs
and 112,095/112,095 valid evidence checks. Five contextual identity groups
contain 3,864 validated mentions; promotion remains disabled.

Snapshot `build-abd74949fe21e17b` matches corpus hash
`9bd8c7c2841fe3bdb4f14e6bab45886724867b9a93a6e34d36763beda23d8407` and
validates 253,686 accepted assertions with zero failures. Current graph totals
are 124,673 entities, 336,267 mentions, 253,686 accepted assertions and 22,204
candidate assertions. The semantic evaluation remains provisional and
unadjudicated; 23,502 source URL records remain pending.

## 2026-12-16 - CC bounded acquisition and publication (batch 5)

The bounded CC crawl processed 100 source URL records and added 323 canonical
passages. No new navigation items, failed pages, malformed records or recovery
records were reported. The authoritative checkpoint now contains 124,036
passages, 2,619 completed source URL records and 23,606 pending URL records.

Incremental discovery selected 323 new passage IDs and merged 345 candidate
rows, adding 23 candidate records after 1,276/1,276 evidence checks passed.
Registry validation reports 25,804 normalized candidates, 8,877 unresolved or
review-required candidates, zero duplicate IDs and 111,856/111,856 valid
evidence checks. Five contextual identity groups contain 3,863 validated
mentions; promotion remains disabled.

Snapshot `build-ee4aa893284fb12d` matches corpus hash
`12779ae33a169dd2120af6519830bd9193815dc02fb40de27c0e700e69fc8999` and
validates 252,752 accepted assertions with zero failures. Current graph totals
are 124,206 entities, 335,589 mentions, 252,752 accepted assertions and 22,184
candidate assertions. The semantic evaluation remains provisional and
unadjudicated; 23,606 source URL records remain pending.

## 2026-12-16 — SB bounded acquisition and publication (batch 4)

The bounded SB crawl processed 100 canonical URL records and added 462 passages;
no new navigation links, failed pages, malformed records or recovery records
were reported. The checkpoint now contains 123,713 passages, 2,519 completed
source pages and 23,706 pending source pages.

Incremental discovery selected 462 new passage IDs, merged 604 candidate rows
and added 29 candidate identities after 2,374/2,374 evidence checks passed.
Registry validation reports 25,804 normalized candidates, zero duplicate IDs and
111,856/111,856 valid evidence checks; promotion remains disabled.

Snapshot `build-45be2ee131acf2ec` matches the current corpus hash and validates
252,106 accepted assertions with zero failures. Current graph totals are
123,883 entities, 335,314 mentions, 252,106 accepted assertions and 22,168
candidate assertions. The provisional semantic evaluation was refreshed but
remains unadjudicated; the removed ChatGPT batch-15–24 package remains absent.

## 2026-12-16 — CC bounded acquisition and publication (batch 4)

The next bounded CC crawl processed 100 pages and added 322 canonical passages;
no new navigation links, failed pages, malformed records or recovery records
were reported. The authoritative checkpoint now contains 123,251 passages,
2,419 completed pages and 23,806 pending queue items.

Incremental discovery selected the 322 new passage IDs, merged 342 candidate
rows and added 33 candidate identities after 1,184/1,184 evidence checks passed.
Classification and registry validation report 25,775 normalized candidates,
8,878 review-required identities, zero duplicate IDs and 111,713/111,713 valid
evidence checks. Five contextual identity groups contain 3,849 validated
mentions; promotion remains disabled.

Snapshot `build-566c2e671e06029b` matches the
`7aefcf09a14e1187537b585b67ddd8dccd729ba6cd366086737d8554155e287a` corpus
hash and validates all 251,182 accepted assertions with zero failures. Current
graph totals are 123,421 entities, 334,456 mentions, 251,182 accepted
assertions, 22,136 candidate assertions, 142 events, 35 accepted provisional
semantic assertions and 367 semantic relationship candidates. Coverage, export,
production checkpoint and goals audit were refreshed; the audit remains 7
complete / 3 incomplete gates.

## 2026-12-15 — Viśvarūpa maximum-reuse audit and provenance-bound reconciliation

The local Viśvarūpa checkout was audited without modifying it. The audit found
9 packs, 3,425 alias entities, 4,758 declared alias values and 173,774 upstream
edge records. Pack manifests were inspected for source-specific licences;
non-redistributable sources remain reference-only. Upstream graph edges were
counted for inventory but were not imported.

`visvarupa_reuse.py` now generates a reusable-component matrix, a local
ontology crosswalk and an individual upstream-entity reconciliation. The
reconciliation uses a dependency-free, MIT-attributed port of Viśvarūpa's
`translit.match_key` for spelling comparison only. It preserves collisions as
ambiguous rather than merging identities. On the current registry snapshot it
examined 3,425 upstream entities: 1,003 new corroborated candidates, 47
accepted-alias overlaps with local corroboration, 1,895 unsupported candidates,
480 ambiguous identities and 1,050 review-ready rows. Every row retains
upstream pack/path/id/licence provenance and a `relationship_imported:false`
boundary.

Artifacts: `reports/visvarupa_source_inventory.json`,
`reports/visvarupa_reuse_matrix.json/.md`,
`reports/visvarupa_ontology_crosswalk.json/.md`,
`reports/visvarupa_entity_reconciliation.json` and
`registry/upstream_reconciliation.jsonl`. Re-run with
`python pipeline.py visvarupa-audit`. No accepted graph output changed.
`reports/visvarupa_reuse_checkpoint.json` pins the nine upstream alias/manifests,
the local registry/ontology inputs and all audit-output hashes; it records
`upstream_modified:false` and `promotion_performed:false`.

The existing task exchange now consumes corroborated upstream candidate
evidence as bounded hints rather than assertions. A metadata-only export of 10
requested items emitted 6 non-duplicate tasks, skipped 4 completed source
identities, attached 2 hints to 1 task, and included no canonical source text.
Each task remains bound to its passage hash, schema/prompt/ontology versions;
unknown hints and known handles are review context only.

## 2026-12-15 — Critical candidate-preservation and free-compute repair

The historical Groq artifact was repaired without another provider request. A
common normalizer now accepts the v1 flat relationship shape, v2 nested rows
and explicit incomplete statuses. Cache recovery plus source-hash/evidence-level
merging produced 13 raw relationship proposals and 13 candidate rows: 8 from
the historical v1 response and 5 from the current v2 response. The normalized
extraction ledger retains 21 blocked, failed or missing rows for retry; the
accepted graph remains unchanged and all model candidates remain pending
review. Repeated offline reconciliation is idempotent.

The repaired provider parses compound reset windows such as `1h12m0s` and
`31.529s`, tracks request and token windows separately, leaves daily counters
untouched when a short token window expires, records sanitized HTTP/provider
diagnostics and releases input/output reservations after failed calls. The
regression suite covers malformed 400s, rate-limit 429s, reservation release
and the v1-to-v2 non-erasure case.

`portable_worker.py` and the notebook were tightened as a fail-closed cloud
batch path: synthetic tasks are generated first, every canonical task requires
explicit authorization and a matching source hash, strict JSON Schema is
mandatory, each passage receives exactly one isolated result, and failed,
incomplete and blocked tasks remain retryable. Checkpoints bind manifest,
model, batch size, generation, prompt, schema and ontology fingerprints.
The focused repository suite passes 94 tests. Root-level collection still
requires the optional `HF_MODEL` variable for two legacy HF connectivity
scripts; no remote inference or canonical-text transmission occurred in this
repair batch.

## 2026-12-15 — Revalidation after free-cloud execution directive

The current coding process was rechecked with `python pipeline.py groq-status`:
the SDK is available (`2.36.0`), but `GROQ_API_KEY`,
`GROQ_REMOTE_PROCESSING_AUTHORIZED` and `GROQ_ZERO_COST_CONFIRMED` are not
inherited. No remote request was attempted. The existing Hugging Face Space
was inspected read-only with `hf spaces info`; it remains `RUNNING` on
`cpu-basic` at revision `2c730f307bd28950c7fadc49134c408925ce4afa`. The
optional `hf-space/` package and adapter remain local and unchanged.

The attached activation directive was reconciled against the authoritative
snapshot. Current counts are now repeated explicitly in the tracker and
blocker register while older milestone rows remain historical. No forced clean
comparison, corpus rebuild or remote inference was run during this check.

The registry discovery checkpoint has corpus fingerprint
`6126b05109fae10893d4e0ec50038dfab74ea3cb1e9cde9f4aa03f0a3b354bff`, while the
current corpus is `de6decca1a306732f3a0dbc9820d32630626e9099721c5bfa91214dbb2f6e6d0`.
Because the older checkpoint has no complete per-passage hash inventory, no
full discovery scan or guessed incremental delta was run; this is recorded as
blocker B35.

## 2026-12-15 — Groq activation and portable batch exchange

The attached execution directive was reconciled with `goals.md`. The existing
Groq provider is integrated into `semantic_engine.py` and `pipeline.py`; no
second provider was created. A safe status check (`python pipeline.py
groq-status`) found the OpenAI-compatible SDK (`2.36.0`) but no inherited
`GROQ_API_KEY`, no remote-processing authorization flag and no zero-cost
confirmation. No new remote request or canonical-text transmission was made.

The provider entry point now accepts and records `max_tokens` and an explicit
processing limit, fixing the pipeline-to-provider configuration path. Once the
owner's authenticated PowerShell process supplies the required gates, the
existing commands are:

```powershell
$env:GROQ_REMOTE_PROCESSING_AUTHORIZED='true'
$env:GROQ_ZERO_COST_CONFIRMED='true'
$env:GROQ_MAX_AUTHORIZED_USD='0'
python pipeline.py groq-benchmark --execute
python pipeline.py groq-semantic --processing-limit 10 --batch-size 1 --allow-remote-corpus --zero-cost-confirmed
```

`task_exchange.py` adds bounded export/import with stable task IDs, passage
hashes, schema/prompt/ontology provenance, duplicate suppression across Groq
and portable workers, exact evidence/hash/ontology validation, and candidate-
only output. The initial metadata-only export is recorded in
`reports/task_exchange_export.json` (`3` tasks, `source_text_included:false`),
so no canonical text left the repository.

`notebooks/portable_semantic_batch.ipynb` is a Kaggle/Colab-compatible,
non-server worker. It detects CPU/GPU hardware, downloads Qwen2.5-3B or 7B
Q4_K_M weights only into the cloud runtime, batches structured llama.cpp
requests, flushes JSONL results and checkpoints after each batch, and reports
structured-output, throughput and memory metrics. It refuses canonical tasks
unless `ALLOW_REMOTE_CORPUS=true` is explicitly set.

Review approvals now carry assertion-level dependency fingerprints covering
candidate content, evidence passage/hash/span, endpoint identity fingerprints,
ontology and review policy. Unrelated new passages do not change a dependency;
changed evidence or endpoints produce an explicit append-only rejection. A
regression test demonstrates this isolation. `reports/current_semantic_snapshot.json`
records the current 77,701-passage/77,871-entity/157,617-assertion baseline,
0 accepted substantive semantic assertions, 262 strict candidates, 27
open-world relationships, 21 open-world entities and 142 event candidates.
The later offline reconciliation supersedes the earlier zero-candidate Groq
pilot report with 13 candidate-only relationship rows (8 v1 + 5 v2).

Focused task-exchange and relationship tests pass (16 tests). The subsequent
full-suite gate passes 89 repository tests after the owner pilot reconciliation.

## 2026-12-14 — Batch 1, repository audit and genuine pilot

**Repository:** Viśvarūpa has reusable Python pack schemas, JSONL conventions, graph gates, canonical ID utilities, and a CLI. Existing Bhagavad-gītā and other packs are sourced from other editions and cannot be silently reused as Vedabase evidence. The upstream code is MIT and authored pack data CC BY 4.0; source text keeps its own rights. This project uses a separate `vedabase_kg/` pipeline and local-only canonical corpus/graph while rights scope is unverified. No application layer was modified.

**Source inventory:** `https://vedabase.io/en/library/` displayed 27 English book entries on the Books tab. Transcripts and letters are separate excluded collections. `https://vedabase.io/robots.txt` allowed library paths and specified `Crawl-delay: 10`; the fetcher enforces that minimum and caches by URL. `inventory.json` stores titles, URLs, source order, pending status and an explicit unknown edition.

**Changes:** A separate `vedabase-knowledge-graph/` folder now contains `pipeline.py`, `inventory.json`, `requirements.txt`, `.gitignore`, tracker and documentation. The sibling Viśvarūpa repository has no retained changes from this work. Local ignored artifacts: cached HTML, `corpus/passages.jsonl`, `corpus/checkpoint.json`, `graph/*.jsonl`, and `graph/manifest.json`.

**Commands and observed results:** `python pipeline.py inventory` found 27 works. `python pipeline.py ingest https://vedabase.io/en/library/bg/2/13/ https://vedabase.io/en/library/ssr/introduction/` imported five BG 2.13 sections and six prose paragraphs. `python pipeline.py build` produced 17 nodes and 24 accepted assertions, including two exact title references from the prose introduction to BG and SB. `python pipeline.py validate` checked 11 passages and 24 assertions. Spot inspection confirmed BG original/transliteration/synonyms/translation/purport and the prose reference spans. `python -m pytest -q` failed during upstream collection because `visvarupa` was not importable without the expected environment; with `PYTHONPATH=pipeline`, collection still failed because `rapidfuzz` and `indic_transliteration` were absent. `uv` was unavailable.

**Coverage:** 27 catalog works discovered; two pages from two works imported; 11 canonical sections; 2 explicit work references. No complete work, full hierarchy, semantic extraction, or quality target is claimed.

**Next:** bounded navigation-tree discovery and source coverage reporting; inspect combined verses, chapter prose and title/edition pages; expand ingestion without re-fetching cached URLs.

## 2026-12-14 — Batch 2, separate project and navigation checkpoint

**Changes:** Moved all Vedabase work to sibling `vedabase-knowledge-graph/` and initialized a local Git repository there; kept protected cache, corpus and graph under its `.gitignore`. Restored the Viśvarūpa working tree to clean. Added `discover` to `pipeline.py` and persisted immediate child links in `hierarchy.jsonl`.

**Commands and observed results:** `python pipeline.py validate` checked 11 passages and 24 assertions after the move; `python pipeline.py build` reproduced 17 entities, 24 accepted assertions, and two exact work references. `python pipeline.py discover https://vedabase.io/en/library/bg/ https://vedabase.io/en/library/bg/2/ https://vedabase.io/en/library/ssr/` found 23 immediate BG entries, 71 BG chapter 2 entries, and 12 immediate SSR entries. Spot inspection showed BG prefatory entries, 18 chapters and a second-edition note; the SSR root includes prefatory entries and eight chapters. `git status --short` in Viśvarūpa was clean; `git check-ignore cache corpus graph` confirmed local-only artifact exclusion.

**Next:** reconcile source navigation breadth across all 27 books and derive expected passage counts; inspect representative combined-verse and prose-chapter pages. Do not interpret 71 BG chapter 2 links as 71 individual verses without checking combined references.

## 2026-12-14 — Batch 3, full book-root inventory

**Changes:** `pipeline.py` now writes `hierarchy.jsonl` after each discovered page, allowing an interrupted pass to retain completed work. All 27 book roots were fetched or reused from cache and recorded in `hierarchy.jsonl`.

**Commands and results:** `python -c "... discover(Fetcher(), urls)"` over the 27 URLs in `inventory.json` completed successfully. A separate count over persisted records found 27 root pages and 506 immediate child links; no root was missing or had zero children. `hierarchy.jsonl` also retains BG chapter 2's 71 links from the prior batch, for 28 navigation pages total. These are navigation links, not expected verse or passage totals.

**Next:** inspect children of multi-level works (SB cantos, CC līlās, SPL volumes) and representative combined verse/prose pages; derive reconciled expected counts before claiming source coverage.

## 2026-12-14 — Batch 4, combined verse and prose variant

**Changes:** Added `coverage` command and `reports/coverage.json` with explicit unknown passage denominator. The canonical parser stored BG 2.42–43 as one page with five separate sections, preserving its combined reference label, and stored the SSR “About” page as eight ordered prose units.

**Commands and results:** `python pipeline.py ingest https://vedabase.io/en/library/bg/2/42-43/ https://vedabase.io/en/library/ssr/about/` increased the local corpus to 24 sections across four pages. `python pipeline.py build` produced 30 nodes, 51 accepted structural/reference assertions, and three exact work references. `python pipeline.py validate` checked all 24 passages and 51 assertions. `python pipeline.py coverage` reported 27 catalog works, 27 discovered roots, 506 immediate root children, 28 navigation pages including BG chapter 2, two works with any imported passage, and zero fully processed works. Spot inspection confirmed BG chapter 2 has a `TEXTS 42-43` link and that its page yielded distinct original, transliteration, synonyms, translation and purport sections.

**Next:** descend multi-level navigation and reconcile expected passage counts; implement high-precision mention registry and a candidate/review workflow. The corpus and graph remain local-only pending exact rights terms.

## 2026-12-14 — Batch 5, supplied ChromaDB audit and read-only import

**Resource audit:** `GooglePlugin.lnk` resolves to `C:\Users\vedan\Python\GooglePlugin`. The supplied source database is `C:\Users\vedan\Python\GooglePlugin\chroma_db\chroma.sqlite3`; supporting files inspected read-only were `server\scraped_verses.json`, `server\build_vault.py`, `server\chroma_loader.py`, `server\vedabase_parser.py`, and `server\pandit_server.py`. `reindex.py` was not executed. The SQLite schema exposes 14 collections, 43,372 embedding/document records, typed metadata rows, and document text in `embedding_metadata` under `chroma:document`. The 384-dimensional embedding index was not required for import.

The shortcut resolution, source database SHA-256 and no-write/no-reindex decisions are recorded in `reports/googleplugin_audit.json`.

**Changes:** Added `chroma_adapter.py`, a read-only SQLite importer. It retains every original record and metadata in the local-only `corpus/chroma_records.jsonl`, computes content hashes, normalizes records into the existing `corpus/passages.jsonl`, reconstructs candidate URLs with explicit `url_status`, and writes `reports/chroma_import.json` plus `corpus/chroma_checkpoint.json`. Core Verse records split into translation and synonyms. Purport records split context from purport when the exact delimiter is present; otherwise the record is retained with `unresolved_context_boundary`. Re-import removes only prior derived Chroma rows before merging, so changed canonical mappings do not accumulate stale records.

**Commands and results:** `python pipeline.py import-chroma --db-path C:\Users\vedan\Python\GooglePlugin\chroma_db\chroma.sqlite3` completed successfully. It imported 43,372 raw records from 14 collections and normalized 57,058 sections, merging them with 593 direct Vedabase sections for 57,651 total. The report shows 0 duplicate records, 0 conflicts, and 0 unresolved reconstructed URLs after title and SB chapter normalization. Normalization counts are 13,686 core translations, 13,686 synonym sections, 20,034 separated purports and 9,652 unresolved purport boundaries. The database contains 17 catalog books; missing inventory slugs are `bs`, `cabh`, `cat`, `cc`, `kb`, `lob`, `mbk`, `pop`, `rkd`, and `spl`.

**Checkpoint reconciliation:** The supplied `scraped_verses.json` has 14,989 IDs. The adapter independently reconstructed 700 individual BG IDs and 14,090 individual SB IDs; both have zero missing and zero extra IDs relative to the checkpoint. Combined ranges are retained as canonical references while individual IDs are used only for reconciliation.

**Graph state before corrected final rebuild:** Deterministic extraction over the combined corpus produced 101 observed semantic entities, 220,586 source-linked mentions, 3,610 unresolved mentions, 358 accepted `SPOKEN_BY` assertions, and 11,475 review candidates. A full integrity run checked 57,651 passages and 115,671 accepted assertions. Five orphaned ambiguous speaker assertions were moved into the review queue with provenance; none was silently discarded. A corrected rebuild is still required because the final SB canonical ID normalization changed after the first graph compile.

**Cost/time:** SQLite import took approximately 1 minute per run and used no model calls or regenerated embeddings. The full deterministic graph compile took approximately 5 minutes and used local CPU and memory only; two failed gates were caused by duplicate/ambiguous alias handling and were repaired without changing source content or promoting claims.

**Next:** compile the graph against the final normalized corpus, run coverage and validation, then build a 100-example semantic evaluation set and local traversal/evidence lookup.

## 2026-12-14 — Batch 6, final Chroma-backed compile and local QA tools

**Changes:** Added `source_ref_targets()` and preserved the legacy Chroma `source_ref` field on normalized passages. Explicit Bhagavad-gītā, Śrīmad-Bhāgavatam and Śrī Īśopaniṣad metadata citations are compiled as `REFERS_TO` edges with exact metadata spans; ambiguous or unknown labels remain outside the accepted graph. Added local `neighbors`, bounded typed `traverse`, and `evidence` lookup commands. Evidence lookup checks passage hashes, edition identity, content spans or structured metadata spans, and returns a bounded excerpt. Added `evaluation-seed`, which creates a deterministic 100-example review queue without claiming human labels or quality metrics.

**Commands and results:** A second read-only `python pipeline.py import-chroma` reproduced 43,372 raw records, 57,058 normalized sections, 57,651 merged passages, zero conflicts and zero unresolved reconstructed URLs. The final `python pipeline.py extract` produced 57,789 entities, 220,586 mentions, 102 observed semantic entities, 115,989 accepted assertions (`PART_OF` 57,651; `BELONGS_TO_WORK` 57,651; `SPOKEN_BY` 363; `REFERS_TO` 324), 11,470 pending candidates (`EXPLAINS_CONCEPT` 11,359; `DEVOTEE_OF` 111), and 3,255 unresolved mentions. The full validator checked 57,651 passages and 115,989 assertions successfully. The 100-example seed contains 50 deterministic accepted-rule examples and 50 pending candidates; all 100 deterministic evidence checks passed, but `human_reviewed` is false and metrics are null.

**Spot checks:** `neighbors` returned sourced BG work links; `traverse` returned typed, bounded paths from the Kṛṣṇa entity; `evidence` verified a structured `source_ref` citation (`BG 3.9`) against its source metadata and passage hash. CLI output now escapes non-ASCII characters for Windows console portability.

**Focused tests:** `python -m unittest discover -s tests -v` passed all three source-reference/evidence regression tests.

**Remaining:** Ten catalog books are absent from Chroma, edition identities and reconstructed URLs remain unverified, 9,652 purport boundaries remain unresolved, and no qualified reviewer has adjudicated the semantic sample. The direct recursive acquisition queue remains resumable and is not falsely counted as complete book coverage.

## 2026-12-14 — Batch 7, bounded acquisition for Chroma gaps

**Changes:** Used the existing checkpointed crawler only for the ten catalog slugs absent from Chroma (`bs`, `cc`, `kb`, `cat`, `pop`, `lob`, `cabh`, `spl`, `rkd`, `mbk`). Each received a cached root plus a bounded first-child batch; CC was expanded by five pages because its first child was navigation-only. The crawler preserved robots enforcement, URL/raw hashes, page types and queue state. No source database or upstream Viśvarūpa files were changed.

**Commands and results:** The gap batch processed 20 pages with zero failures and added 149 direct sections; the CC expansion processed five additional navigation/content pages with zero failures and added 509 sections. Coverage now reports 27/27 catalog works with at least one actual passage, 34 direct source pages, 1,251 direct sections, 57,058 Chroma-normalized sections, and 58,309 passages total. The queue has 40 completed pages, 1,217 pending pages and zero failed pages; zero works are marked fully processed because book-level completion has not been established.

**Graph rebuild:** The first expanded compile exposed and documented a deterministic overlapping-title ID collision (`Bhagavad-gītā` inside `Bhagavad-gītā As It Is`). Assertion/reference IDs now include both span endpoints and matched surface text. The corrected compile produced 58,465 entities, 221,340 mentions, 117,317 accepted assertions (`PART_OF` 58,309; `BELONGS_TO_WORK` 58,309; `REFERS_TO` 336; `SPOKEN_BY` 363), 11,498 candidates (`EXPLAINS_CONCEPT` 11,386; `DEVOTEE_OF` 112), and 3,272 unresolved mentions. Validation passed for all 58,309 passages and 117,317 assertions. The regenerated provisional evaluation seed remains 100/100 evidence-valid with no human metrics.

**Remaining:** Chroma still covers 17 books, reconstructed URLs and unknown editions need selective verification, 9,652 context boundaries remain unresolved, the direct queue is incomplete, and qualified semantic review is unavailable. No definition-of-done claim is made.

**Traversal check:** A focused `REFERS_TO,BELONGS_TO_WORK` traversal now returns a two-hop path from a Journey of Self-Discovery passage through its explicit BG 3.9 citation to a Bhagavad-gītā text section. Predicate filters accept comma-separated values so high-degree structural edges do not starve cross-book paths.

`reports/coverage.json` also records 27 per-work outcomes, with no `no_passages` works, 1,217 pending queue pages and zero failed pages.

## 2026-12-14 — Batch 8, registry integrity and multilingual correction

**Artifact reconciliation (historical pre-promotion snapshot):** Audited the
staged registry against the corrective directive. That snapshot had 108 accepted seeds, 3,122
immutable Viśvarūpa-derived candidates, 53,804 raw corpus discoveries, 22,765
normalized candidates, 15,712 lexical terms, 7,053 semantic candidates, 120
deterministic rejections and 6,429 unresolved/review-required records. The
mutable candidates registry is no longer a discovery input; discovery reads
only the accepted and immutable upstream registries. `registry/manifest.json`
now records every artifact path, count, SHA-256, schema version and lifecycle
role. `promotion_decisions.jsonl` records the blocked promotion decision.

**Evidence and checkpoints:** `repair-registry` and `validate-registry` checked
95,215 candidate evidence rows; all are exact source spans with matching
passage hashes, URLs and section types. Candidate output hashes match the
checkpoint, and corpus, accepted, upstream, ontology, implementation,
normalization and classification fingerprints are present. Chapter-title
metadata is not used as an offset-zero fallback. The corrected scan retained
58,309 passages and reduced only metadata-only discoveries (raw 53,831 →
53,804; normalized 22,797 → 22,765).

**Unicode correction:** Reworked match normalization so Latin IAST diacritics
and decomposed marks do not create false spaces, Indic marks remain searchable,
hyphen/space compounds converge, and original offsets remain available. The
matcher now handles composed/decomposed IAST, common `Krishna`/`Krsna` and
`Kṛṣṇa` spellings, Devanagari and Bengali. Seven focused unit tests pass.

**Classification/evaluation:** Category-specific ranking now keeps ordinary
terms in `lexical_terms.jsonl`, flags title-only/ambiguous/type-conflict cases,
and prevents frequency-only promotion. A 200-example stratified provisional
evaluation set was regenerated; `human_reviewed` is false and metrics are
null. The default promotion command remains blocked, leaving the accepted
graph at 108 seeds and avoiding an unreviewed graph rebuild.

**Commands actually run:** `python pipeline.py discover-seeds` (one justified
scan after the normalization change), `repair-registry`, `validate-registry`,
`classify-seeds`, `evaluate-seeds --sample-size 200`, `promote-seeds`,
`python -m py_compile ...`, and `python -m unittest discover -s tests -v`.

**Next:** inspect a small, source-backed high-value candidate batch and obtain
qualified review or an explicitly authorized provisional decision; then promote
only that bounded batch, rebuild affected graph artifacts incrementally, and
compare the result with a clean build. Full corpus completion and semantic
quality targets remain open.

## 2026-12-14 — Batch 9 (historical), source-inspected provisional approvals

**Discovery correction:** The final corrected discovery run uses version 0.2.1
and preserves exact source offsets for Roman, IAST, Devanagari and Bengali
matching. It processed 58,309 passages in 284.734 seconds and produced 53,822
raw records and 22,762 normalized candidates. The 25 Indic-script extraction
hits are retained in the raw ledger; one-occurrence script words remain below
the recurrent normalized-candidate threshold rather than being misrepresented
as semantic entities.

**Source inspection:** Eight candidates were inspected against two persisted
source spans each: Yamunā River, Vedānta-sūtras, Viṣṇu Purāṇa, Jayadratha,
Pārvatī, Abhimanyu, Garuḍa and Pūtanā. Their decisions are recorded in
`registry/promotion_approvals.jsonl` with the candidate-output hash, passage IDs,
operator inspection basis and `human_reviewed: false`. This is a bounded
provisional authorization, not a claim of scholarly approval.

**Historical promotion attempt:** `python pipeline.py promote-seeds --allow-provisional
--max-promotions 8 --min-support 1` entered the full evidence validator but was
interrupted under memory pressure before publication. At that point no success
was claimed; accepted output and hashes still required verification. The later
snapshot-bound streaming validator and atomic JSON/JSONL publication superseded
this attempt and are recorded in Batch 10.

**Status correction:** The interrupted state above was superseded by the
streaming candidate-scoped validator described below. It remains in the log as
historical execution evidence, not as the current project state.

## 2026-12-14 — Batch 10, bounded promotion completed and incremental rebuild

**Promotion:** The streaming candidate-scoped validator published the eight
source-inspected, snapshot-bound approvals atomically as provisional accepted
seeds. `registry/accepted.jsonl` now contains 116 records (108 prior seeds plus
5 personalities, 1 place and 2 works). `reports/seed_promotion.json` records
the successful bounded decision; `human_reviewed` remains false and no upstream
relationships were imported.

**Registry integrity:** The current validation reports 116 accepted records,
22,762 normalized candidates, 53,822 raw discoveries, 7,050 semantic
candidates, 15,712 lexical terms, 120 deterministic rejections, 6,426
unresolved/review-required candidates, and 95,197/95,197 valid evidence spans.
Candidate IDs are unique, the published candidate hash matches the checkpoint,
and the accepted-input change is intentionally visible as a discovery
dependency invalidation.

**Incremental extraction:** The per-passage cache contains 58,309 records and
184,769 resolved mentions before contextual alias integration. The cold run
processed all 58,309 passages in 177.002 seconds; the subsequent unchanged run
reused all 58,309 passages in 19.559 seconds. A clean comparison completed in
24.844 seconds and produced the same digest as the cached output. The current
graph compile is 58,479 entities, 117,317 accepted assertions, 11,498 pending
structural/semantic candidates, 336 explicit work references, 184,769 mentions
and 1,751 remaining ambiguous mentions. `python pipeline.py validate` passes all
58,309 passages and 117,317 assertions.

## 2026-12-14 — Batch 11, contextual disambiguation and unknown discovery

**Alias resolution:** Targeted processing used only the persisted extraction
cache's 3,052 unresolved alias rows and their 2,234 affected passages (22
books). Four conflicts remain explicit in `graph/review/alias_conflicts.jsonl`.
The resolver selected a unique contextual winner for 1,301 mentions (602
Absolute Truth, 358 meditation, 178 renunciation and 163 Kurukṣetra) and
abstained on 1,751. Each resolved record stores the rule, matched patterns,
candidate scores, exact mention span, context span, quote, source URL, section
type and text hash. Automated integrity checks found 0 invalid evidence rows and
0 invalid candidate IDs; semantic correctness remains unreviewed. The earlier
directive's 3,255/2,386/17 snapshot is preserved as a separate comparison in
`reports/disambiguation_evaluation.json` rather than being overwritten.

**Unknown-entity discovery:** The current corpus-backed discovery artifacts now
contain 5,941 candidate entities, 12,972 candidate aliases and 58,177 unknown
mention evidence rows. They remain in candidate/review registries and do not
enter the accepted graph automatically.

**Relationship candidates:** A first broad lexical pass produced 15,767 rows and
was retained as `graph/candidates/semantic_relationships_raw_v1.jsonl` only for
audit. The current v2.2 extractor requires local expression/mention adjacency,
nearest resolved mentions, ontology type gates and exact source spans. It emits
207 pending candidates: 134 `PARENT_OF`, 25 `TEACHER_OF`, 5 `DISCIPLE_OF`, 41
`DEVOTEE_OF` and 2 `PARTICIPATES_IN`. All 207 evidence spans reproduce against
the canonical text; accepted substantive relationship count remains zero.
Second execution reused all 58,309 relationship-cache records, demonstrating
incremental behavior. `reports/semantic_relationship_evaluation.json` leaves
precision and recall null pending review.

**Graph reproducibility:** `python pipeline.py build-clean-compare` forced a cold
passage extraction and graph rebuild using the same registry and disambiguation
inputs. All five graph artifact hashes matched the incremental checkpoint
(`reports/graph_clean_compare.json`, `equivalent: true`, 307.259 seconds).

**Next:** Continue the checkpointed acquisition queue, resolve source/edition
rights and reconstructed URL questions, and obtain an independently adjudicated
semantic evaluation set before promoting additional entities or relationships.

## 2026-12-14 — Batch 12, evidence reconciliation and contextual review

**Promotion/discovery reconciliation:** `python pipeline.py registry-reconcile`
confirmed the current 116-seed accepted registry and preserved the historical
108-seed discovery snapshot as a separate hash lineage. All eight promotion
approval candidate IDs are present in the candidate output and all eight
promoted entity IDs are present in `accepted.jsonl`. The repaired raw-discovery
hash changed only the repaired output metadata; the checkpoint records that no
discovery reprocessing is required.

**Evidence deduplication:** The SQLite-backed pass consumed the unchanged
222,446-row raw ledger in 52.151 seconds, producing 127,272 unique evidence
IDs. It removed 95,162 exact duplicate records, merged 12 duplicate-ID rows
that differed only by extraction method, and found zero conflicting payloads.
The normalized candidate view has 95,185 IDs; the raw-discovery-only audit view
has 32,087 IDs. All distinct spans were preserved. A second invocation reused
the checkpoint in 0.527 seconds. The raw ledger remains available for audit,
while routine validation can use `evidence_normalized.jsonl`.

**Contextual review:** A deterministic, evidence-linked review queue selected
50 high-value semantic candidates without scanning the corpus or modifying the
registry. It includes ten rows covering the Goloka, Vedāṃtas/Vedānta, Parva,
Bandhu, Aṣṭaka, Mitra and Lava classifier-risk families. The queue contains
392 persisted evidence rows, all matched to the normalized ledger; every
recommendation is `review_required`. No local model was invoked, so this is a
reproducible contextual triage method rather than a semantic gold label.

**Promoted-entity relationships:** The strict relationship extractor reused all
58,309 passage-cache records and produced a filtered candidate view of 9 rows
involving the eight promoted entities (7 `PARENT_OF`, 1 `TEACHER_OF`, 1
`DEVOTEE_OF`). All 9 evidence spans reproduce against canonical passage text;
none is accepted automatically. The full strict queue remains 207 candidates.

**Tests:** Fourteen dependency-free unit tests pass, including SQLite-dedup
signature behavior, risk-rule handling and exact evidence-key validation.

**Next:** obtain qualified review for the contextual candidate and relationship
queues, then promote only explicitly adjudicated batches. Continue the separate
acquisition queue and maintain the current no-completion-claim status.

## 2026-12-14 — Batch 13, semantic engine and validated publication

**Ontology and validation:** Replaced the graph validator's hardcoded predicate
allow-list with `ontology_engine.py`. Ontology v0.2.0 now carries typed domains
and ranges, directionality/inverse metadata, contextual qualifiers and required
evidence fields for the semantic predicate family. Validation streams entity
and assertion JSONL and uses a persistent SQLite index of canonical passages;
the published snapshot passed 58,309 passage checks, 58,479 entity checks and
117,062 assertion checks with zero failures (`reports/graph_validation.json`).

**Speaker attribution:** The previous broad speaker rules were narrowed to
explicit leading formulas in translation/synonyms sections. Purport authorship,
nested quotation/reporting prose and global title-to-Kṛṣṇa substitutions are
excluded. The audit records 108 accepted named-formula assertions and 247
ambiguous divine-title candidates in `reports/speaker_attribution_audit.json`.

**Incremental publication:** The graph compiler now writes a staging snapshot,
validates it, then atomically publishes the files and retains a rollback copy in
`graph/.previous/`. The current publication is `build-9a4002aacd078fbb` (11 staged artifacts, including the build checkpoint); its manifest is bound to accepted-registry hash
`514e62fb63b555ab365e2bb045e8dcc0c4f6600c6a202837b8fd3eaaca0282e7` and
ontology hash `df998ab42395bc947d7d12ba87245c641f474113d21c534262bbb08f338b4cd1`.
The published graph has 58,479 entities, 117,062 accepted assertions, 11,745
pending graph candidates, 184,769 mentions, 1,751 unresolved mentions and 142
pending event candidates.

**Contextual semantic pilot:** `semantic_engine.py` provides a vendor-neutral
provider interface and a deterministic, source-local contextual provider. On a
deterministic 200-passage pilot across eight works it produced 291 candidate
relationships, 287 ontology/evidence-valid rows and 4 rows requiring review.
Predicate counts are 273 `EXPLAINS_CONCEPT`, 5 `DESCRIBES_PRACTICE`, 7
`CHILD_OF`, 3 `DISCIPLE_OF`, 1 `PARENT_OF`, 1 `TEACHER_OF` and 1 `CAUSES`.
All remain candidates; accepted substantive semantic edges are still zero.

**Events and traversal:** Trigger-based extraction produced 142 candidate Event
nodes (37 genealogy, 48 instruction, 45 battle, 5 pastime, 4 vow, 2 curse and
1 boon). It records exact passage evidence and source order only; it does not
infer chronology or causality. `reports/semantic_pilot_traversal.json` shows a
real two-hop candidate path assembled from extracted disciple/teacher rows, retaining
assertion IDs, evidence quotes, passage IDs and pending-review status.

**Tests and limitations:** Twenty-two dependency-free tests pass. No authorized
local model is configured, no source text leaves the repository, and the
semantic evaluation set remains unlabeled; precision/recall are therefore null.
The graph is not definition-of-done complete because the acquisition queue and
independent semantic adjudication are still open.

## 2026-12-14 — Batch 14, semantic engine integration and review-bound publication

**Relationship compiler integration:** `pipeline.py` now invokes the strict
contextual relationship extractor as part of every graph compilation. The
current corpus snapshot (58,309 canonical passages; corpus hash
`6126b05109fae10893d4e0ec50038dfab74ea3cb1e9cde9f4aa03f0a3b354bff`) yields
219 strict relationship candidates: 133 `PARENT_OF`, 38 `DEVOTEE_OF`, 34
`INSTRUCTS`, 7 `TEACHER_OF`, 5 `DISCIPLE_OF` and 2 `PARTICIPATES_IN`. All 219
candidate evidence records reproduce against canonical source text. The
candidate snapshot hash is
`4a8754571768c62635e33e2e6bbf96dc47b21c4b4d3e8501ec41730e44ce9f57`.

**Review lifecycle and correction:** The append-only relationship ledger now
records 59 current-snapshot decisions. One stale nearest-mention approval
(`Vasudeva ... devotee of the Lord in full knowledge` → concept `jnana`) was
explicitly superseded by a rejection after the divine-target rule was added.
The published review view contains 32 unique provisional triplets: 20
`PARENT_OF`, 7 `DEVOTEE_OF`, 3 `TEACHER_OF` and 2 `DISCIPLE_OF`. Twenty-six
supporting duplicate evidence spans are retained in the deduplicated rows.
These are machine-verified provisional decisions, not scholarly verification;
`human_reviewed` remains false.

**Graph publication:** The incremental build published snapshot
`build-4fdf69490e220765` with 58,479 entities, 117,094 accepted assertions,
184,769 mentions, 1,751 unresolved mentions, 11,964 candidate assertions,
142 pending event records, 219 strict relationship candidates and 32 published
provisional semantic assertions. Ontology validation checked 58,309 passages,
58,479 entities and 117,094 assertions with zero failures. Structural,
bibliographic, speaker-attribution and substantive semantic counts are
separated in `reports/semantic_graph_outcomes.json`.

**Local model pilot:** A real offline GPT-2 causal model run processed 100 of
the 219 strict candidate contexts in 263.559 seconds on CPU. The model loaded
from the local Hugging Face snapshot (revision
`c21e8586c1a802db05999e40b50e2292327b6dd744e45107b673f5b9ec38a067`); observed
working set was approximately 1,880.6 MB. It produced zero structured JSON
outputs and zero model-supported or hybrid provisional approvals, so no model
assertion entered the graph. The output and limitation are recorded in
`reports/local_model_semantic_pilot.json`.

**Traversal and reproducibility:** `reports/accepted_semantic_traversal.json`
demonstrates Brahmā → Nārada → Kṛṣṇa using two published provisional edges,
with exact quotes, spans and passage IDs on both hops. The forced clean build
comparison covered semantic, event and review artifacts and matched all hashes
(`equivalent: true`, 501.139 seconds). The persistent passage-cache benchmark
remains 177.002 seconds cold versus 19.559 seconds incremental (9.05×).

**Provider comparison:** The hybrid command was executed over 100 bounded
contexts and wrote `reports/semantic_hybrid_pilot.json`. Its deterministic side
produced 193 candidate assertions; the local side produced zero structured
outputs, zero supported candidates and zero hybrid promotions. The canonical
200-context deterministic pilot was then rerun to restore the reproducible
287-candidate/283-evidence-valid and 142-event artifacts used by the published
graph reports. Both local timings are preserved in
`reports/local_model_semantic_pilot_history.json`.

**Tests and remaining work:** Twenty-eight dependency-free regression tests
pass, including the requested synthetic negation, nested-clause, direction,
instruction/teacher and reported-speaker failures. No independent semantic
gold set exists; the acquisition queue still has 1,217 pending pages and ten
catalog books are absent from Chroma. Event records remain candidate-only and
source-order-only. The project is not definition-of-done complete.

The post-restoration validator pass completed in 200.600 seconds with
58,309 passages, 58,479 entities and 117,094 assertions checked; all 117,094
assertions were valid and the published snapshot remained
`build-2bd053663f8a8e4d`.

## 2026-12-14 — Open-world audit and endpoint correction

The user-supplied `semantic_relationship_excerpt_audit.jsonl` was reconciled
without treating its triage as authorization. The project copy and the
Downloads copy are byte-identical (207 rows, SHA-256
`da911652c2ee85e881b5ce27c4edc37f7e8d4977de4babd892444b4c22f56b9d`). The
audit's historical candidate snapshot (`f39ad2…`) differs from the current
strict snapshot (`4a875457…`): 185 candidate IDs match, 22 are absent and 34
current candidates have no audit row. All 207 complete source passages were
retrieved locally; 185 matched candidate evidence spans/hashes exactly. The
triage totals remain 70 `excerpt_supports_candidate`, 88
`needs_context_or_revision` and 49 `reject_as_written`; zero rows were
promoted.

The deterministic open-world correction pass found 22 explicit grammatical
endpoint corrections (16 `PARENT_OF`, 6 `DEVOTEE_OF`) and 19 stable candidate
identities. The rows preserve original candidate IDs, exact evidence, source
hashes, correction rules, ambiguity and `pending_review` status. They are
published only in `graph/candidates/open_world_*.jsonl` and the candidate
assertion layer; accepted entities and assertions were not changed.

The contextual reclassification artifact preserves 77 distinct candidate IDs
for Parīkṣit, Devahūti, Devakī, Balarāma, Rādhārāṇī, Prajāpati Dakṣa, Sāndīpani
Muni, Gadādhara Paṇḍita, Satyabhāmā, Śrutadeva, Muṣṭika and Daṇḍakāraṇya. It
validates 416/416 exact mentions, proposes 11 Personality and 1 Place groups,
and records 41 existing type conflicts without merging identities.

An actual offline GPT-2 run evaluated 100 complete audit contexts in
567.981 seconds (27.707-second model load). It produced zero structured JSON
outputs; all 100 rows remain pending and no model output entered the graph.
The staged incremental build then published `build-e7065f7a27bb2c23` with
58,479 entities, 117,094 accepted assertions and 11,986 candidate assertions.
Validation checked all 58,309 passages and 117,094 assertions with zero
failures. `reports/graph_clean_compare.json` reports clean/incremental
equivalence (`true`) across the new open-world artifacts after a 501.024-second
forced comparison. Thirty-one dependency-free tests pass.

## 2026-12-14 — Groq provider integration

The existing semantic engine now has a Groq/OpenAI-compatible provider in
`groq_semantic.py`; it is not a disconnected pipeline. The provider supports
`openai/gpt-oss-120b` by default, configurable GPT-OSS-20B comparisons, low or
medium reasoning effort, multi-passage requests, structured JSON parsing,
appositive and nested genealogy instructions, inverse predicate normalization,
unknown-entity candidates, exact source-span validation, local response
caching, persistent token/request accounting, rate-limit headers, bounded
retries and resumable checkpoints. Groq candidates are isolated in their own
candidate files and cannot match the deterministic review ledger.

The coding process does not inherit the owner’s Groq variables: the status
check found `GROQ_API_KEY` absent (without printing any credential), while the
OpenAI SDK is available locally as version 2.36.0. Therefore no remote request
or canonical-text transmission was attempted. `reports/groq_provider_status.json`
records zero requests/tokens and the explicit canonical-text plus zero-cost
permission gates. Canonical calls require `--allow-remote-corpus`,
`GROQ_REMOTE_PROCESSING_AUTHORIZED=true`, `GROQ_ZERO_COST_CONFIRMED=true` and
`GROQ_MAX_AUTHORIZED_USD=0`.
`reports/groq_benchmark.json` records the owner-reported six-case benchmark
(6/6 structured, 5/6 correct, 3/3 emitted relationships correct, 3/4 expected
relationships discovered, zero false positives, 2,189 tokens) and a separate
120B/20B low/medium/batched benchmark plan; no additional remote benchmark was
fabricated or run.

`python pipeline.py groq-semantic --sample-size 10` was first exercised safely;
the existing semantic-engine route was then exercised with a bounded 100-passage
sample. Both paths made zero requests because the authorization gate and
credentials were absent, preserved the existing candidate layer and reported
`blocked_remote_processing_not_authorized`. Thirty-five tests pass,
including mocked SDK cache/batch behavior, inverse-direction normalization and
exact evidence validation.

The post-gate verification added an explicit `$0` safety check: remote calls
require `GROQ_ZERO_COST_CONFIRMED=true` and `GROQ_MAX_AUTHORIZED_USD=0` in
addition to the canonical-text permission gate. The status, benchmark and
blocked batch reports were regenerated with zero requests, zero tokens and zero
cost. The published snapshot remains `build-d2027a3f0e0aedee`; clean/incremental
comparison is equivalent and all 58,309 passages/117,094 assertions validate.
Thirty-five dependency-free tests pass.

## 2026-12-14 — Hugging Face CPU inference engine

The official Hugging Face Space instructions were read and the official
`huggingface-spaces` skill was installed centrally. `hf auth whoami` confirms
the `vedantrupwal` account, but the account reports `isPro=false`. Current
Hugging Face documentation says new Docker/Gradio Spaces running on compute
require a paid plan, so creation of `vedantrupwal/vedabase-kg-inference` was
stopped before any billing or hardware action. The existing
`vedantrupwal/Ask-The-Pandit` Space was inspected read-only and remains running.
An authorized duplication attempt to `vedantrupwal/vedabase-kg-inference` with
private CPU Basic returned HTTP 403 before any subscription or payment action;
the original Space was not modified.

The isolated local package `hf-space/` now contains the llama.cpp Docker runtime
with Qwen2.5-3B-Instruct-GGUF Q4_K_M defaults, configurable model variables,
authenticated OpenAI-compatible endpoints, JSON-schema constrained generation,
Unicode-safe messages, one-request concurrency and model download inside the
Space container. No model weights or canonical scripture text were downloaded
to this Windows workspace.

`hf_space_semantic.py` is wired into the existing provider abstraction and graph
candidate boundary. A blocked 100-passage integration run made zero requests,
and `hf_space_benchmark.py` is ready for synthetic evaluation after deployment.
Thirty-seven dependency-free tests pass.

## 2026-12-15 — Bounded corpus acquisition batch

The existing resumable acquisition queue processed 25 previously pending
Vedabase pages. It added 207 canonical passages and discovered 273 additional
navigation items, with zero fetch or parse failures. Completed queue items were
not refetched; each page and passage was checkpointed through the existing
atomic queue/corpus writers. The pending queue therefore grew from 1,217 to
1,481 as newly discovered children were made explicit. Graph recompilation is
intentionally deferred until queue reconciliation and source-hash validation
complete; no external model received canonical text in this batch.

## 2026-12-15 — Caitanya-caritāmṛta breadth batch

To improve book breadth, the same queue was run with `--work cc --max-pages
25`. It completed 25 previously pending pages with zero failures, added 4,468
direct canonical passages, and discovered 4,307 additional navigation items.
Coverage now records 62,984 passages (57,058 Chroma-derived and 5,926 direct)
across all 27 catalog roots; the CC work has 4,977 direct passages and 4,850
pending pages. The incremental compiler published snapshot
`build-596966b7521c56d3`, validated all 62,984 passages and 126,505 accepted
assertions with zero failures, and the forced clean comparison published
`build-1a036d365e760458` with equivalent artifact hashes. The corpus change
invalidated prior snapshot-bound provisional semantic approvals; 220 strict
semantic candidates remain pending, and no stale edge was promoted.

The current-snapshot relationship review then selected 20 of 60 eligible
strict candidates using `deterministic_source_inspection_v1` (8 `PARENT_OF`,
7 `DEVOTEE_OF`, 3 `TEACHER_OF`, and 2 `DISCIPLE_OF`). The decisions explicitly
remain machine-verified provisional (`human_reviewed:false`). Recompilation
published `build-dfaac8b65c96c82e` with 20 provisional semantic assertions;
the subsequent clean comparison published `build-a222514eeb82d184` and
reported equivalent artifact hashes after validating all 126,525 assertions.

The next breadth batch targeted `kb` with `--max-pages 25`: 25 pages, 526
additional direct passages, zero failures and no new navigation links. Coverage
now records 63,510 passages, and the incremental build published
`build-1a376864e24efff8` with 63,680 entities, 192,943 mentions and 127,663
accepted assertions; all 127,663 assertions validated. The 223-candidate
strict relationship snapshot was re-reviewed with the same 20 bounded
provisional approvals, and the forced clean comparison published
`build-fbe82feed92cba17` with equivalent hashes. The queue has 5,738 pending
pages and no failures.

The semantic evaluation gap now has a deterministic intake command:
`python pipeline.py semantic-evaluation --sample-size 100 --force` writes
`reports/semantic_gold_set.jsonl` and `reports/semantic_evaluation.json`.
The current artifact contains 20 snapshot-bound provisional positives, 20
preliminary excerpt-triage negatives and 60 unlabeled deterministic holdouts;
all 100 evidence locators/hash/quote checks pass. The report intentionally
keeps qualified precision, recall and F1 null because none of these labels is
independently or scholarly adjudicated. `graph_outcomes.py` now embeds this
report, and the focused suite passes 40 tests.

The subsequent small-book acquisition sweep processed `bs`, `cabh`, `cat`,
`pop`, `rkd` and `mbk` in bounded ten-page batches. It added 1,980 direct
passages with zero failures. Coverage now records 65,490 passages (57,058
Chroma-derived and 8,432 direct) across all 27 works. The incremental compiler
published `build-6021cf99889d1153` with 65,660 entities, 199,241 mentions and
131,909 accepted assertions; all 65,490 passages and 131,909 assertions passed
validation. Re-review of the 232 current strict candidates restored 20
snapshot-bound provisional edges, and clean comparison published
`build-b712499380577624` with equivalent hashes. The queue has 5,862 pending
pages and zero failures; several small works still have unresolved navigation
children.

Two final tiny queues (`cabh` and `cat`, three pages each) then added 236
direct passages with zero failures. Coverage now records 65,726 passages
(57,058 Chroma-derived and 8,668 direct), 181 completed queue pages, 5,856
pending pages and no failed pages. The incremental build published
`build-7321bca9594a68bc` with 65,896 entities, 199,909 mentions and 132,423
accepted assertions; all 65,726 passages and 132,423 assertions validated.
Re-review of 233 strict candidates restored 20 provisional edges, and clean
comparison published `build-bdc0055e7982a193` with equivalent hashes.

The full `bs` queue was then drained in one bounded run: 53 pages, 212 direct
passages, zero failures and no newly discovered links. Coverage now records
65,938 passages (57,058 Chroma-derived and 8,880 direct), 234 completed queue
pages, 5,803 pending pages and zero failures. The compiler published
`build-2ba5227e4e5ea012` with 66,108 entities, 200,565 mentions and 132,848
accepted assertions; validation passed for all 65,938 passages and 132,848
assertions. The unchanged 233-candidate relationship snapshot retained its 20
current provisional edges, and clean comparison published
`build-d9b98f935672dc73` with equivalent hashes.

A further bounded `kb` batch processed 25 pages, added 451 direct passages and
had zero failures. Coverage now records 66,389 passages (57,058 Chroma-derived
and 9,331 direct), 259 completed queue pages, 5,778 pending pages and zero
failures. The compiler published `build-fe0e63a29f149d8d` with 66,559 entities,
203,716 mentions and 133,818 accepted assertions; validation passed for every
passage and assertion. The strict snapshot remained 233 candidates with 20
provisional edges, and clean comparison published `build-900daaa3243a5e2d`
with equivalent hashes.

The coverage reporter was hardened so queue closure is no longer conflated with
full-catalog completion. `reports/coverage.json` now exposes
`works_navigation_closed` and per-work `queue_exhausted`/`coverage_basis`
fields; four works (`bs`, `cat`, `pop`, `cabh`) have exhausted all discovered
pages, while `works_fully_processed` remains zero because the expected passage
denominator is still unknown. The new coverage regression gate passes and the
suite now contains 41 tests.

## 2026-12-15 — KB completion batch, semantic rebind and reproducibility gate

The next bounded `kb` crawl processed 25 pages with zero failures and added 521
direct canonical passages. After the incremental compile, the published graph
contained 66,910 passages, 67,080 entities, 134,879 accepted assertions,
13,213 candidate assertions, 2,080 unresolved mentions, 950 explicit work
references, 142 event candidates, 239 strict relationship candidates and 24
open-world relationship candidates. Ontology validation passed all 66,910
passages and 134,879 assertions. The old snapshot-bound relationship approvals
were intentionally invalidated by the corpus hash; a fresh explicit review
selected 20 of 71 eligible candidates as machine-verified provisional edges.
Recompilation published 20 provisional semantic assertions, and the forced
clean comparison reported identical artifact hashes (`equivalent:true`).

A final KB follow-up processed the remaining 19 actionable pages, added 592
direct passages and had zero failures. The resulting published snapshot
(`build-60c21533a1d1c42c`, after clean comparison) contains 67,502 passages,
67,672 entities, 136,250 accepted assertions, 13,485 candidate assertions,
2,172 unresolved mentions, 1,117 explicit work references, 142 event
candidates, 241 strict relationship candidates, 25 open-world relationship
candidates and 21 open-world entity candidates. Validation passed every
passage and assertion with zero failures. The current review ledger contains
20 bounded provisional triplets (8 `DEVOTEE_OF`, 7 `PARENT_OF`, 3
`TEACHER_OF`, 2 `DISCIPLE_OF`); all other strict candidates remain pending or
rejected and `human_reviewed` remains false. The second clean comparison also
reported `equivalent:true`.

`semantic-evaluation --sample-size 100 --force` was regenerated against the
latest source and candidate hashes. It has 20 preliminary positives, 20
preliminary negatives and 60 unlabeled holdouts; all 100 evidence checks pass,
while qualified precision/recall/F1 remain null. Its coverage matrix now
records 2,172 ambiguous mentions, 109 structural speaker examples, 1,117
cross-reference examples and 142 event candidates as awaiting qualified
review. `graph_outcomes.py` was refreshed and the complete dependency-free
suite passes 42 tests.

The queue checkpoint now has 303 completed, 5,734 pending and zero failed
navigation pages. Five works (`kb`, `bs`, `cat`, `pop`, `cabh`) are
navigation-closed, but strict full processing remains zero because the expected
passage denominator and edition boundaries
are unresolved. The remaining acquisition and semantic-review blockers are
unchanged and are recorded in `blockers.md`.

## 2026-12-15 — BBD/OWK breadth batch and final checkpoint

Two small missing-book queues were drained together: four `bbd` pages added
127 direct passages and four `owk` pages added 187 direct passages; both had
zero failures and no new navigation links. The incremental compiler published
67,986 entities, 136,967 accepted assertions, 212,895 mentions and 2,193
unresolved mentions over 67,816 canonical passages. It also recorded 1,206
explicit work references, 244 strict relationship candidates, 25 open-world
relationship candidates and 21 open-world endpoint identities. Validation
passed all 67,816 passages and 136,967 assertions with zero failures.

The corpus hash invalidated the prior review binding, so the relationship
ledger was explicitly re-run against the new 244-candidate snapshot. It
selected 20 of 73 eligible rows as machine-verified provisional triplets (8
`DEVOTEE_OF`, 7 `PARENT_OF`, 3 `TEACHER_OF`, 2 `DISCIPLE_OF`); 224 IDs remain
pending or rejected, and `human_reviewed:false` remains unchanged. A clean
forced comparison published `build-a337509c66b1b891` and matched all compared
artifact hashes (`equivalent:true`).

The 100-row semantic evaluation intake was regenerated against the new source
and candidate hashes: 20 preliminary positives, 20 preliminary negatives and
60 unlabeled holdouts, with 100/100 evidence checks valid. Qualified metrics
remain null. The coverage matrix now records 2,193 ambiguous mentions, 1,206
cross-reference examples, 109 structural speaker examples and 142 event
candidates awaiting qualified review. The coverage reporter records seven
navigation-closed works and 5,726 pending pages, while strict full processing
remains zero. The complete test suite passes 42 tests.

## 2026-12-15 — JOSD/POY breadth batch and expanded provisional support

The next two small queues completed without failures: seven `josd` pages added
1,365 direct passages and seven `poy` pages added 120. The incremental graph
then validated 69,301 passages, 69,471 entities and 140,240 accepted
assertions before review rebinding. The source snapshot now contains 1,509
explicit work references, 14,033 candidate assertions, 2,275 unresolved
mentions, 244 strict relationship candidates, 25 open-world relationships and
21 open-world identities.

Because the strict candidate hash remained stable, the append-only review
reconciliation retained earlier current-snapshot approvals and added
deduplicated support. The explicit review report now contains 40 current
decision rows supporting 29 unique provisional triplets (16 `PARENT_OF`, 8
`DEVOTEE_OF`, 3 `TEACHER_OF`, 2 `DISCIPLE_OF`), with 224 candidate IDs still
pending or rejected. A second incremental compile published 29 provisional
semantic assertions; the forced clean comparison published
`build-d61d6a043d81559e` with identical artifact hashes.

The regenerated 100-row evaluation intake remains evidence-valid (100/100),
with 20 preliminary positives, 20 preliminary negatives and 60 unlabeled
holdouts; qualified metrics are still null. Coverage now reports 9
navigation-closed works (`kb`, `bbd`, `bs`, `cat`, `josd`, `owk`, `poy`, `pop`,
`cabh`) and 5,712 pending pages; strict full processing remains zero. The
complete dependency-free test suite passes 42 tests.
## 2026-12-15 — RV/Bhakti breadth batch and snapshot-bound reset

Eight `rv` pages added 305 direct passages and eight `bhakti` pages added 40;
both crawls completed with zero failures and no new navigation links. The
incremental compiler validated 69,646 passages, 69,816 entities and 141,108
accepted assertions before review rebinding. The current source snapshot now
contains 1,707 explicit work references, 14,199 candidate assertions, 2,292
unresolved mentions, 246 strict relationship candidates, 25 open-world
relationships and 21 open-world identities.

The strict candidate hash changed, so the earlier 29 provisional triplets were
correctly invalidated rather than carried forward. An explicit current-snapshot
review selected 20 of 73 eligible candidates; recompilation published 20
machine-verified provisional semantic assertions. The forced clean comparison
published `build-db079ba0d209b3be` with equivalent artifact hashes. No
human/scholarly approval is claimed.

The regenerated evaluation intake remains 100/100 evidence-valid with 20
preliminary positives, 20 preliminary negatives and 60 unlabeled holdouts;
qualified metrics remain null. Coverage now records 11 navigation-closed works
and 5,696 pending pages, while strict full processing remains zero. The full
dependency-free test suite passes 42 tests.

## 2026-12-15 — SSR/SB breadth batch and navigation expansion

Twelve `ssr` pages added 1,783 direct passages with zero failures. Twelve `sb`
pages produced no duplicate passages but discovered 338 additional navigation
items; the pending denominator therefore increased rather than being hidden.
The incremental compiler validated 72,149 passages, 72,319 entities and
146,471 accepted assertions before review rebinding. The current source
snapshot contains 2,064 explicit work references, 14,826 candidate assertions,
2,392 unresolved mentions, 249 strict relationship candidates, 25 open-world
relationships and 21 open-world identities.

The changed strict candidate hash invalidated the previous review binding.
Fresh explicit review selected 20 of 73 eligible candidates, and recompilation
published 20 machine-verified provisional semantic assertions. The forced clean
comparison published `build-9769dedc809f087a` with equivalent artifact hashes.

The regenerated evaluation intake remains 100/100 evidence-valid with 20
preliminary positives, 20 preliminary negatives and 60 unlabeled holdouts;
qualified metrics remain null. Coverage now records 14 navigation-closed works
and 5,988 pending pages (including the newly exposed SB navigation), while
strict full processing remains zero. The full dependency-free test suite passes
42 tests.

## 2026-12-15 — NOI/PQPA breadth batch and current baseline

Eleven `noi` pages added 55 direct passages and eleven `pqpa` pages added 679;
both batches completed with zero failures and no new navigation links. The
incremental compiler validated 70,380 passages, 70,550 entities and 142,604
accepted assertions before review rebinding. The current source snapshot now
contains 1,735 explicit work references, 14,294 candidate assertions, 2,295
unresolved mentions, 247 strict relationship candidates, 25 open-world
relationships and 21 open-world identities.

The changed candidate hash correctly invalidated prior provisional decisions.
An explicit fresh review selected 20 of 73 eligible candidates, and
recompilation published 20 machine-verified provisional semantic assertions.
The forced clean comparison published `build-2b68263321382603` with equivalent
artifact hashes; no human/scholarly approval is claimed.

The regenerated evaluation intake remains 100/100 evidence-valid with 20
preliminary positives, 20 preliminary negatives and 60 unlabeled holdouts;
qualified metrics remain null. Coverage now reports 13 navigation-closed works
and 5,674 pending pages, while strict full processing remains zero. The full
dependency-free test suite passes 42 tests.

## 2026-12-15 — SB follow-up and denominator correction

A bounded SB follow-up processed 25 pages with zero failures, adding 1,133
canonical passages and 883 new navigation items. The queue therefore grew to
6,846 pending pages; this is recorded as newly discovered work, not treated as
a failure or hidden denominator. The incremental compiler validated 73,282
passages, 73,452 entities and 148,759 accepted assertions before review
rebinding. The source snapshot now contains 2,086 explicit work references,
14,893 candidate assertions, 2,430 unresolved mentions, 258 strict
relationship candidates, 27 open-world relationship candidates and 21
open-world identities.

The changed candidate hash invalidated prior provisional decisions. Fresh
explicit review selected 20 of 76 eligible candidates; recompilation published
20 machine-verified provisional semantic assertions. The forced clean
comparison published `build-af20b4eb923545ab` with equivalent artifact hashes.

The regenerated 100-row evaluation intake remains 100/100 evidence-valid with
20 preliminary positives, 20 preliminary negatives and 60 unlabeled holdouts;
qualified metrics remain null. Coverage records fourteen navigation-closed
works, SB still open, and 6,846 pending pages. The full dependency-free test
suite passes 42 tests.

## 2026-12-15 — Bhagavad-gītā breadth batch and navigation expansion

A bounded `bg` crawl processed 25 pages with zero failures, adding 348 direct
passages and 261 new navigation items. The pending queue therefore increased
to 7,082 pages; the new navigation denominator is preserved rather than
treated as a failure. The incremental compiler validated 73,630 passages,
73,800 entities and 149,471 accepted assertions before review rebinding. The
current source snapshot contains 2,086 explicit work references, 14,953
candidate assertions, 2,464 unresolved mentions, 260 strict relationship
candidates, 27 open-world relationship candidates and 21 open-world
identities.

The changed candidate hash invalidated prior provisional decisions. Fresh
explicit review selected 20 of 76 eligible candidates; recompilation published
20 machine-verified provisional semantic assertions. The forced clean
comparison published `build-29028263b0d2c24e` with equivalent artifact hashes.

The regenerated 100-row evaluation intake remains 100/100 evidence-valid with
20 preliminary positives, 20 preliminary negatives and 60 unlabeled holdouts;
qualified metrics remain null. Coverage records fourteen navigation-closed
works, while BG, SB and CC remain open. The full dependency-free test suite
passes 42 tests.

## 2026-12-15 — Groq semantic extraction critical repair

The Groq provider was repaired in place without selecting another model or
making a remote request. `groq_semantic.py` now uses a single strict
normalization path for canonical nested results, historical flat relationship
objects, explicit empty results, missing results and malformed responses. The
provider sends a strict JSON Schema response format (`groq-oss-json-schema-v2`)
whose predicate/type vocabulary is derived from `ontology.json`; cache keys now
bind provider/base URL, model/revision, reasoning effort, prompt/schema and
ontology fingerprints, generation settings, passage/source hashes and candidate
content.

The offline replay command (`python pipeline.py groq-replay`) made zero API
requests, normalized 8 of the 10 historical passage results, recovered all 8
relationship proposals with independently validated source hashes and exact
derived spans, and retained them as candidate-only rows requiring semantic
review. The two missing passage IDs remain incomplete; no model assertion was
promoted. Results are recorded in `reports/groq_historical_replay.json` and
`graph/candidates/groq_semantic_replay.jsonl`.

The cumulative provider now maintains a per-task ledger with resumable statuses,
stable task identities, raw-response cache separation, missing/invalid retry
handling, idempotent output merges and atomic staged candidate publication.
Standalone entity materialization, inverse-predicate metadata swapping,
repeated-quote ambiguity detection, non-assertive audit exclusion, per-run
quota accounting and explicit queue labels for relationship, identity, event,
concept and remaining-corpus coverage were added. The dependency-free suite
passes 55 tests, including 17 Groq normalization/cache/materialization/quota
regressions. The full suite now passes 57 tests. No canonical remote processing was executed because the coding
process still lacks the authorized Groq credentials/zero-cost confirmation.

## 2026-12-15 — Caitanya-caritāmṛta breadth batch and review support

A bounded `cc` crawl processed 25 pages with zero failures, adding 3,911 direct
passages and 3,873 new navigation items. The pending queue therefore increased
to 10,930 pages; this newly exposed navigation is preserved in the checkpoint.
The incremental compiler validated 77,541 passages, 77,711 entities and
157,314 accepted assertions before review rebinding. The current source
snapshot contains 2,087 explicit work references, 15,020 candidate assertions,
2,480 unresolved mentions, 260 strict relationship candidates, 27 open-world
relationship candidates and 21 open-world identities.

The strict candidate hash stayed stable; append-only review reconciliation
retained earlier approvals and added deduplicated support. The current review
report contains 40 decision rows supporting 29 unique machine-verified
provisional triplets. Recompilation published 29 provisional semantic
assertions, and the forced clean comparison published
`build-447aad71c8f3576b` with equivalent artifact hashes.

The regenerated evaluation intake remains 100/100 evidence-valid with 20
preliminary positives, 20 preliminary negatives and 60 unlabeled holdouts;
qualified metrics remain null. Coverage records fourteen navigation-closed
works, while BG, SB and CC remain open. The full dependency-free test suite
passes 42 tests.

## 2026-12-15 — Semantic engine integration correction

The deterministic, Groq and Hugging Face semantic candidate paths now share
`ontology_engine.validate_candidate_rows()` and the same ontology/evidence
contract. Structural validity is recorded separately from semantic entailment;
invalid endpoints, unresolved identities, missing qualifiers and bad source
spans remain audit-only candidates and cannot be promoted. Groq materialization
now preserves standalone entity mentions, passage-level TextSection subjects,
inverse endpoint metadata and ontology-derived predicates including
`EXPLAINS_CONCEPT`, `DESCRIBES_PRACTICE` and `OCCURRED_AT`. Event records retain
source evidence and explicitly do not infer chronology or causality.

`semantic_engine.run()` and the pipeline now propagate processing limits,
batch size, completion tokens, model, reasoning effort, remote-corpus permission
and the explicit zero-cost gate while retaining default-deny behavior. Hybrid
mode is deterministic plus Groq; historical GPT-2 reports are preserved but
GPT-2 is no longer invoked by active hybrid expansion. The stable passage-level
evaluation artifact is `reports/semantic_passage_evaluation_set.jsonl`; its
inventories and metric fields remain explicitly provisional until qualified
annotation.

The offline historical Groq replay was rerun with zero API requests: 8
structured proposals were retained as candidate-only, with 2 missing passage
IDs still incomplete. A deterministic 100-passage pilot produced 193 candidate
assertions (189 structural/evidence-valid), 37 event nodes and 6 unresolved
identity mentions; no semantic assertion was accepted. The hybrid run produced
the deterministic side and a blocked Groq side because credentials and the
zero-cost/remote authorization gates are absent. The dependency-free suite now
passes 64 tests, including the four requested integration regressions, the ontology-schema regression and passage-level concept/location checks.

The published graph integrity gate was rerun after these changes: 77,701
passages, 77,871 entities and 157,617 assertions were checked with zero
failures in 116.436 seconds. Publication remains the validated snapshot
`build-68619c80787a70be`; the new semantic pilot artifacts remain candidate-only
until a deliberate review/recompile step.

A second validation after the qualifier-contract and ontology-schema refinements
again passed all 77,701 passages, 77,871 entities and 157,617 assertions with
zero failures in 109.945 seconds.

After restoring the published event artifact and isolating pilot event output,
the final integrity scan passed the same 77,701 passages, 77,871 entities and
157,617 assertions with zero failures (198.843 seconds). The published snapshot
ID remains `build-68619c80787a70be`.

Baseline assertion breakdown is 77,701 `PART_OF` structural edges, 77,701
`BELONGS_TO_WORK` bibliographic edges, 2,087 `REFERS_TO` reference edges and
128 `SPOKEN_BY` mention/attribution edges; the published substantive semantic
assertion count remains 0. Candidate semantic outputs are tracked separately
from this accepted baseline.

The acquisition checkpoint currently records 494 completed pages, 10,898
pending pages and zero failures across the 27-work navigation inventory. This
track remains separate from semantic extraction.

## 2026-12-15 — Owner-authenticated Groq pilot reconciliation

The owner ran the existing Groq command from an authenticated PowerShell
session with `GROQ_ZERO_COST_CONFIRMED=true`,
`GROQ_MAX_AUTHORIZED_USD=0`, `GROQ_REMOTE_PROCESSING_AUTHORIZED=true` and
`--allow-remote-corpus`. I did not repeat that request. The actual output was
one request for ten selected passages, 8 structured results, 2 missing passage
results, 5,658 total tokens (4,058 prompt + 1,600 completion), zero reported
cost and no automatic promotion. Canonical text transmission was true for
that owner-authorized run.

The original run used the historical `groq_openai_compatible_oss120b_v1`
provider and `groq-oss-semantic-v1` prompt. Its raw response/cache and ten
extraction rows are preserved. `python pipeline.py groq-reconcile` performed
an offline normalization only: 8 relationship candidates were recovered, all
8 had exact source evidence and ontology-valid structure, 0 new standalone
entities/events were emitted, and the same 2 missing passage IDs remain
incomplete. All 8 rows are pending semantic review and remain outside the
accepted graph. Results are recorded in
`reports/groq_live_pilot_reconciliation.json` and
`graph/candidates/groq_semantic_relationships.jsonl`.

The zero materialized candidates in the original v1 report were a
materialization defect, not a claim that the model emitted no relationships:
flat historical relationship rows were stored in empty arrays. The offline
reconciler fixes that representation and the endpoint resolver now recognizes
model-proposed IDs that match accepted registry identities while retaining
alternate candidate IDs for review. No additional remote inference was used.

The portable task exporter was reconciled against the owner pilot ledger.
Completed historical v1 rows are now skipped by passage ID plus source hash
even when the active prompt/schema version has advanced; deliberate
reprocessing remains available through the explicit force/include-processed
path. A metadata-only export produced 7 new tasks and skipped 3 completed
pilot passages, with zero canonical text included or transmitted. The full
local suite passes 70 tests and the Python modules compile successfully. The
current snapshot was refreshed without changing the validated accepted graph.
Two consecutive exports produced the same task-file SHA-256, confirming that
task exchange checkpoints are reproducible rather than timestamp-dependent.

## 2026-12-15 — Incremental seed-discovery delta and registry repair

The historical seed-discovery checkpoint did not match the current corpus and
had no complete per-passage hash manifest. I added
`incremental_seed_discovery.py` and exposed it as
`python pipeline.py discover-seeds-incremental`. On its first controlled run,
the new track selected only 19,349 direct-acquisition passages after the old
checkpoint; it did not rescan the 57,058 Chroma-derived passages. The scan used
an Aho–Corasick matcher with 8,664 patterns and 52,033 trie nodes, completed in
75.837 seconds, and wrote an exact ID/content-hash manifest for all 77,701
passages.

The delta produced 861 upstream-alias records, 2,527 recurring heuristic
candidate records and 6,073 below-recurrence pending records. All 15,606
persisted evidence rows passed local span, quote and passage-hash validation.
The candidate registry grew from 22,762 to 23,550 records (788 new distinct
candidate IDs); accepted seeds remained 116 and no candidate was promoted.
Classification now reports 15,763 Terms, 4,783 PhilosophicalConcepts, 2,441
Personalities, 237 Places, 141 Lineages, 110 Works, 45 SacredObjects, 25
SpiritualPractices and 5 Events, with 7,139 identities still requiring review.

The first merge implementation briefly doubled counts for newly created
records. Because the immutable delta and run marker were available, the repair
subtracted each incoming count exactly once for 3,361 affected records
(`registry/incremental_merge_count_repair.json`). Registry validation remains
valid with zero invalid evidence rows. A repeat incremental run selected zero
passages; changed existing IDs are blocked by default and require explicit
`--allow-changed` review. The graph snapshot was refreshed after the repair;
accepted graph counts and the zero-accepted-substantive boundary are unchanged.

The expanded registry was sampled with `python pipeline.py evaluate-seeds
--sample-size 200`: 200 source-linked candidates across 37 strata were written
to `reports/candidate_evaluation.jsonl` (5 Events, 23 Lineages, 30
Personalities, 29 PhilosophicalConcepts, 25 Places, 15 SacredObjects, 14
SpiritualPractices, 39 Terms and 20 Works). The set is explicitly provisional;
no human labels or precision/recall claims were inferred.

After the final CLI/report changes, `python -m unittest discover -s tests -q`
completed with 74 tests passing in 32.145 seconds; `py_compile` also passed for
the incremental discovery, pipeline and graph-outcome modules.

## 2026-12-15 - Restore and verify semantic publication

The current graph snapshot was reconciled against the validated clean-compare
rollback at `graph/.previous/build-447aad71c8f3576b`. The historical accepted
set contains 29 provisional substantive relationships. `python pipeline.py
relationship-reconcile` matched every row to a current strict candidate with
the same subject, predicate, object, source passage, text hash, evidence span
and exact quote. Current ontology/type gates and review decisions also passed
for all 29. Before repair, the published graph contained zero of these
triplets; after reconciliation and the normal compiler, all 29 are published
again. Six additional retained approvals make 35 current provisional semantic
assertions in total.

The reconciliation writes `reports/historical_relationship_reconciliation.json`
and the row-level ledger
`graph/review/historical_relationship_reconciliation.jsonl`. It records the
classification vocabulary explicitly, 29/29 `supported_eligible`, zero
evidence/endpoint/ontology failures, 29/29 dependency checks unchanged after
an unrelated synthetic passage addition, and no model or upstream assertion
imports. The ledger selector in `semantic_relationships.py` was corrected to
follow `supersedes_decision_id` chains rather than sorted JSONL order; a review
pass added 73 dependency backfills, and the subsequent pass reports zero
legacy-unbound accepted approvals.

Two incremental compiler runs were used only because the first materialized
the recovered edges and the second incorporated the newly bound review
fingerprints. The final `build-incremental` result is:

- 77,701 passages and 77,871 entities.
- 157,652 accepted assertions: 155,402 structural, 2,087 bibliographic, 128 mention-attribution, and 35 substantive semantic.
- 262 strict relationship candidates, 27 open-world relationship candidates, 142 event candidates and 2,498 unresolved mentions.
- 35 accepted semantic predicates: 22 `PARENT_OF`, 8 `DEVOTEE_OF`, 3 `TEACHER_OF`, 2 `DISCIPLE_OF`.
- 100% graph validation: 157,652/157,652 assertions valid, 0 failures; publication snapshot `build-de612b0de4a855e6`.

`graph_outcomes.py` was regenerated; it now exposes an evidence-backed
two-hop `Brahma -> Narada -> Vedavyasa` teacher path. All semantic rows retain
exact source evidence, machine-verification status and current dependency
fingerprints; no row is represented as scholarly approval.

Portable task exchange is now connected to the same compiler. Imported worker
outputs, when present, are loaded from the three `portable_cloud_*` candidate
files, recorded in the manifest/checkpoint and retained candidate-only. The
current exchange is empty, so
`reports/portable_worker_compiler_integration.json` reports
`ready_no_imported_rows` rather than inventing a cloud result. No canonical
passage was exported or sent by this process.

`python pipeline.py groq-status` confirms no inherited key or remote gate in
this process; it made zero new requests. Lifetime accounting remains the
owner-generated six requests and 17,936 tokens. The full repository suite now
passes 98 tests, including the new reconciliation, supersession and portable
compiler checks.

## 2026-12-15 — Bounded semantic production from local Viśvarūpa hypotheses

The next milestone was executed as source-grounded candidate production rather
than another provider or deployment change. `semantic_production.py` uses the
existing corpus, mention cache, ontology gates and relationship extractor. It
does not copy upstream Viśvarūpa assertions and does not call a remote model.

The first bounded entity batch examined 50 of the 1,050 locally corroborated
upstream reconciliation records. Every decision retains the upstream pack/id
and exact Vedabase evidence context in `registry/upstream_entity_reviews.jsonl`.
Twenty-three rows were locally supported as candidate identities, six required
a local type correction, and 21 remained ambiguous. These are machine reviews,
not human or scholarly approvals, and the accepted seed registry did not change.

The relationship-hypothesis batch evaluated 50 high-value upstream edges after
mapping endpoint labels to local evidence. Only one had a matching local
candidate pattern; 38 were co-occurrence-only/ambiguous, six were
negated-or-ambiguous, and five were absent from the local corpus search. The
row-level artifact explicitly marks upstream evidence as non-Vedabase evidence
and records up to three local contexts per hypothesis.

Three direct source batches then processed 25 passages each from Bhagavad-gītā,
Śrīmad-Bhāgavatam and Caitanya-caritāmṛta. The common deterministic extractor
and exact span/hash checks produced 55 evidence occurrences (40 `PARENT_OF`, 6
`DEVOTEE_OF`, 6 `INSTRUCTS`, 3 `DISCIPLE_OF`) representing 33 unique normalized
triplets (53 unique semantic triplets when unioned with the current published
semantic set). All 55 evidence rows validate exactly. The batches also produced one
new unrepresented entity surface, `Virāḍrāja`, from an explicit genealogical
appositive. All rows are candidate-only and retain `agent_context_read:true`,
method/version, source passage and hash. Existing 35 provisional published
relationships and 13 Groq candidates were preserved.

Artifacts: `reports/semantic_production.json`,
`reports/semantic_production_checkpoint.json`,
`registry/upstream_entity_reviews.jsonl`,
`graph/candidates/upstream_relationship_hypotheses.jsonl`,
`graph/candidates/semantic_production_relationships.jsonl` and
`graph/candidates/semantic_production_entities.jsonl`. The focused semantic
production tests pass. An incremental compiler run then published the
candidate artifacts in snapshot `build-79afd1e22a9880d0`; accepted counts stayed
at 157,652 assertions and graph validation passed all 157,652 assertions with
zero failures. A subsequent forced clean-vs-incremental comparison included the
two semantic-production candidate files and matched all 18 content artifacts
(`equivalent:true`, 566.842 seconds). No candidate was promoted.

## 2026-12-15 - Actual in-agent semantic extraction

The earlier semantic-production direct batch was not agent reasoning: it called
the deterministic extractor and relabeled its rows. That path remains useful
for retrieval and comparison, but it is not counted as this milestone.

`in_agent_semantic_production.py` is a separate bounded source-reading track. I
read the exact local English Vedabase passages selected from BG, SB and CC and
authored the structured interpretations directly. Raw results carry
`deterministic_extractor_used:false`, `source_read_directly:true`, exact source
hashes/spans and the Viśvarūpa workqueue specification reference. Unsupported
ideas (such as WIELDS/MEMBER_OF where absent from the local ontology) remain
proposals rather than invented predicates.

Two advancing runs are persisted:

- `run:in-agent:5494afbb2862b34a6bb98f40`: 30 passages (10 each from BG, SB and
  CC), five task identities per passage, 150 completed tasks.
- `run:in-agent:68b08c3acca8c99aad379491`: six different passages (two each),
  30 additional completed tasks; the next invocation returned `no_pending_tasks`.

The combined raw and validated artifacts contain 36 passage results, all passing
task/source/evidence validation. Candidate materialization produces 17
relationships, 84 evidence-bearing entity candidate/mention rows and 27 events;
the accepted graph remains unchanged. The second-run novelty report identifies
three genuinely new relationship triplets, one new `Ācāryaratna` surface and two
resolved surfaces after comparison with strict, open-world, historical, Groq and
prior-production layers.

The repair pass fixed reproduced defects: asymmetric relation reversal,
wrong-passage evidence, empty/zero-length evidence, nearby-location type
coercion and ordinal `Third` endpoint creation. The open-world artifact now has
26 corrections and no ordinal entity. The incremental compiler published
snapshot `build-04e66ab39fc6ccd9`; accepted counts remain 77,701 passages,
77,871 entities and 157,652 assertions, with zero validation failures. The full
offline suite passes 107 tests.

## 2026-12-15 — Continuous in-agent semantic production

The hardcoded interpretation list was removed from `in_agent_semantic_production.py`.
The original 36 readings were preserved in
`data/in_agent_semantic/historical_results.jsonl`; new readings are external
JSONL data selected dynamically from the local corpus using
`data/in_agent_semantic/selection_config.json`.

The resumed workqueue completed 100 unique previously unprocessed passages:
40 Bhagavad-gita, 30 Srimad-Bhagavatam and 30 Caitanya-caritamrta. Five
objective tasks were tracked per passage in
`cache/in_agent_semantic/task_ledger.jsonl`. The run history contains 22
records including bounded claims, ingests and retries. Evidence and ontology
failures were kept retryable; corrected readings were replayed rather than
marking bad rows complete.

The consolidated repair imported 136/136 historical/current result rows after
validation. Candidate-only materialization currently contains 37 relationship
rows, 433 entity-evidence rows and 130 event rows in the `in_agent_semantic_*`
artifacts. No accepted assertion changed and no remote inference or source
transmission was used. The incremental compiler then published snapshot
`build-e93a79dd95b876ca` with `compile_mode: incremental_extraction_cache`.
`reports/graph_validation.json` passed all 157,652 accepted assertions with
zero failures; the accepted baseline remains unchanged.

The complete offline regression suite was then rerun after the final repair:
`python -X utf8 -m pytest -q tests` passed 108 tests in 40.22 seconds.

## 2026-12-15 — Continuous semantic production sprint (90 new passages)

The ten initially claimed passages were completed through the existing
claim/read/write/ingest workflow, followed by eight additional bounded batches.
This sprint added 90 distinct source passages, all from Bhagavad-gita Chapter 1
and Chapter 2 priority rows. The cumulative in-agent result set is now 226
distinct raw/validated passage results (36 historical plus 190 dynamic rows),
with 3,664 task passage groups in the ledger: 226 complete and 3,438 still
claimed for future work. The task ledger retains five objective rows per group
and no accepted graph assertion was changed.

The targeted correctness repairs were exercised in production. Current source
hash validation passed for all 226 consolidated results. Completed results are
required to contain list-valued `entities`, `relationships` and `events`
arrays. Candidate publication occurs before completed-task ledger closure and
is atomic/idempotent. Novelty is calculated against pre-existing candidate
layers with current task IDs excluded; repeated interpretations are reported as
reuse rather than as new triplets. During this sprint there were 9 failed
evidence/ontology import attempts and 9 successful retry imports (one passage
needed two correction attempts); no final failed result remains among the 226
consolidated rows.

The raw readings contributed 363 entity candidates (234 distinct normalized
surfaces), 39 relationship proposals (36 distinct normalized triplets) and 69
event candidates across the 90 new passages. After repair consolidation, the
candidate-only artifacts contain 76 relationship rows, 843 importer-counted
entity rows (852 physical rows including 9 retained historical audit rows),
and 199 event rows. Entity candidate distribution by physical row is:
255 PhilosophicalConcept, 224 Personality, 114 DivineManifestation,
65 SpiritualPractice, 54 Term, 51 Place, 32 Work, 26 Lineage, 16 SacredObject
and 15 Event. Relationship predicates include 25 CAUSES, 11 MANIFESTATION_OF,
8 DEVOTEE_OF, 7 INSTRUCTS, 7 TEACHER_OF, 6 DISCIPLE_OF, 5 OCCURRED_AT,
3 EXPLAINS_CONCEPT, 2 PARTICIPATES_IN and 2 PARENT_OF.

The persisted novelty reports classify 35 triplets as genuinely new after
comparison with prior candidate layers, 2 as confirmed existing relationships,
2 as additional evidence for existing relationships and 5 as reused
interpretations; no current-task self-matches were counted as novelty.

The run ledger grew from 22 to 39 records during the sprint (17 bounded
claim/ingest/retry runs). Agent reading usage was 90 new source passages; no
provider-token count exists because all interpretation was performed in-agent
from local files.

`python -X utf8 pipeline.py build-incremental` published snapshot
`build-fff2c6474a6ae2b8`. Validation passed all 157,652 accepted assertions
over 77,701 canonical passages and 77,871 entities with zero failures; accepted
counts remain unchanged (35 machine-verified provisional substantive semantic
assertions). The incremental extraction cache reused all 77,701 passage rows
in 23.634 seconds, and the preserved cold/incremental benchmark remains
177.002 seconds versus 19.559 seconds (9.05x); clean-equivalence is recorded
as true in `reports/incremental_extraction.json`. `graph_outcomes.py` regenerated
the baseline and semantic snapshot manifests with the new candidate hashes.

The full offline regression suite passed 111 tests in 51.56 seconds. No remote
provider was called, no canonical text left the local repository, and no model
candidate was promoted. The next production checkpoint is the remaining 3,438
claimed passage groups; the 500-passage exploration target is not yet reached.

## 2026-12-15 — ChatGPT recovery reconciliation

The supplied `data/ChatGPT` recovery bundle contained 1,496 completed readings
and a matching 1,496-row manifest. The accompanying report was stale: it
described 206 completed ledger groups, while the live ledger already contained
226. A read-only reconciliation found 10 recovery rows already validly
materialized, 1,486 missing imports, 36 retryable/stale-claim tasks, zero
missing passages, zero task mismatches and zero source-hash mismatches.

The first bounded import exposed and repaired a proposal-audit publication bug
(the JSONL writer requires an `id` key). Candidate/result artifacts published
before that interruption were recovered idempotently; no task was closed before
candidate publication. All five objective rows for each of the 1,486 missing
passage groups were then closed after validation. The recovery bundle now has
1,496 valid completed result rows, zero rejected recovery rows and zero
unresolved recovery tasks. The cumulative in-agent ledger is 1,712 completed
passage groups (3,664 distinct groups total), with 8,560 completed task rows
and 9,760 remaining claimed rows.

The old 200-row importer took 294.673 seconds because it called
`groq_semantic.materialize_model_candidates` once per result, rebuilding the
registry and rerunning batch validation. The refactored importer uses one
session-scoped `SemanticMaterializationContext` and one bulk materializer call
while retaining per-record evidence validation. A post-refactor 200-row batch
took 13.852 seconds (21.27x faster): one 77,701-passage corpus load, one
registry load, one materializer initialization/call, 200 validated records,
335 entity candidates, 57 relationship candidates and 18 events. Progress was
emitted every 25 records; candidate files were persisted before result-ledger
and authoritative task-ledger closure.

Candidate-only totals after reconciliation are 685 relationship rows, 3,859
entity rows, 360 event rows and 1,483 proposal rows. Raw and validated in-agent
result ledgers each contain 1,712 rows. The accepted graph was not modified,
no remote inference or source transmission occurred, and no model-generated
assertion was promoted. The authoritative report is
`reports/chatgpt_recovery_import.json`.

## 2026-12-15 — Ingestion performance and ChatGPT queue expansion

The next non-overlapping ChatGPT bundle,
`data/ChatGPT/chatgpt_next_500_recovered_source_readings.jsonl`, contained 500
completed readings with exact local hashes. All 500 were still claimed locally;
they were imported through the same validator/materializer in one bounded batch
in 14.753 seconds: 500 validated, 1,095 entity candidates, 145 relationships
and 78 events. The live ledger now has 2,212 completed passage groups out of
3,664, with no recovery rejects or unresolved tasks.

The read-only ingestion benchmark
`reports/chatgpt_ingestion_benchmark.json` loads the 77,701-passage corpus once
and profiles 10/100/500 rows without authoritative writes or extraction. The
500-row benchmark completes in 4.207 seconds excluding shared source loading;
all 500 records validate and no retries are required. Across the 500-row
profile, the measured top operations are source loading (9.629 seconds),
entity resolution/materialization (2.837 seconds) and candidate persistence
(1.117 seconds). Graph compilation, regression testing and AI interpretation
were intentionally not run.

The production importer now accepts a shared passage index, completed-task
index and `SemanticMaterializationContext`, avoiding repeated corpus/registry
initialization across sub-batches. Candidate writes remain batched and
atomic; task completion still follows candidate persistence. Chapter context
construction now uses an indexed chapter map. Preparing the next 500-passage
BG/SB/CC manifest fell from several minutes of repeated corpus scans to
16.986 seconds. The resulting manifest excludes all 2,049 prior ChatGPT task
IDs and all 2,212 valid-result tasks, with 167 BG, 167 SB and 166 CC passages.

After the 500-row import, candidate-only physical totals are 830 relationship
rows, 4,954 entity rows, 438 event rows and 1,986 proposal rows; raw and
validated in-agent readings each contain 2,212 unique task rows. The accepted
graph remains unchanged because no graph compilation or semantic promotion was
requested in this sprint.

## 2026-12-16 — Production assignments, source acquisition and identity review

The historical ChatGPT reading audit found 2,049 unique staged task IDs across
the local `data/ChatGPT/*readings*.jsonl` bundles. All 2,049 already have valid
completed result-ledger records; 1,496 repeated rows are historical duplicates,
with zero eligible missing imports and zero current-corpus hash mismatches. No
semantic extraction or duplicate import was repeated.

Five new independent 500-passage ChatGPT production manifests were prepared:
`chatgpt_production_manifest_001.jsonl` through `_005.jsonl`. They contain
2,500 unique passages (250 BG and 250 SB per manifest), preserve task IDs,
source hashes, ontology/prompt/schema fingerprints, chapter context IDs and
upstream hints, and are registered in
`data/ChatGPT/chatgpt_assignment_ledger.jsonl`. The existing next-500 manifest
was also registered as `chatgpt-existing-next500-002` so the ledger covers the
pre-ledger assignment. Across all six assignments there are 3,000 unique
passages and zero cross-assignment overlap; all 3,000 source hashes match the
current corpus. Remote processing remains unauthorized and no text was sent.
Because the configured BG/SB/CC prose/purport/translation queue was already
claimed, the new manifests use the remaining canonical synonym, original,
transliteration and chapter-summary sections as an explicit lower-priority
fallback; these are not counted as completed readings until ChatGPT returns
validated results.
The authoritative in-agent ledger now has 45,164 distinct passage groups,
2,212 completed groups and 2,500 newly claimed production groups (the existing
500 assignment was already claimed); candidate outputs remain review-only.

The independent source queue advanced through a bounded 100-page crawl using
the existing restart-safe fetcher. It added 2,300 canonical sections without
failed pages, bringing the local acquisition checkpoint to 594 completed pages
and 80,001 corpus passages, with 10,836 queue items still pending. The accepted
graph was not compiled, so the previous 77,701-passage accepted snapshot remains
unchanged while the new source sections await normal incremental processing.

Unresolved identity mentions were consolidated into
`registry/contextual_identity_review_groups.jsonl`: four deterministic groups
(Absolute Truth, meditation, renunciation and Kurukṣetra), 2,504 mentions over
1,922 passages, all with locally validated exact spans/hashes. The report is
`reports/contextual_identity_review_groups.json`; every group remains
`unresolved_contextual_review` with `promotion_authorized:false`.

Persistent artifacts: `reports/chatgpt_readings_reconciliation.json`,
`data/ChatGPT/chatgpt_assignment_report.json` and
`corpus/checkpoint.json`. The consolidated milestone checkpoint is
`reports/semantic_production_checkpoint.json` (2,212 completed groups, 2,788
remaining to the 5,000 target). No full graph compile, remote inference or
automatic semantic promotion was performed.

## 2026-12-16 — Acquisition, discovery and validated publication follow-up

The next independent source-acquisition batch completed through the existing
restart-safe fetcher: 100 pages, 765 newly discovered navigation items and
2,582 new canonical sections in 994.45 seconds. No page failed. The checkpoint
now records 794 completed pages, 85,154 canonical passages and 11,401 pending
queue items. The runtime confirms the previously measured network-bound crawl;
no further performance optimization was introduced.

The inventory reconciliation now reports 21 works with imported/complete
candidate coverage and 6 still pending; all 27 catalog works have at least one
local passage, while strict full-work completion remains unproven. The refreshed
coverage report records 762 imported source pages, 21 navigation-closed works,
10 ChromaDB-missing books and 0 works with a strict reconciled denominator.

Incremental seed discovery processed only the 2,582 new passage IDs using the
existing Aho–Corasick matcher. It produced 568 upstream-alias records and 588
heuristic records; the merge persisted 1,156 candidate rows and added 116 new
candidate identities. All 5,158 new evidence checks passed. Classification now
contains 23,690 normalized candidates (7,925 semantic), and registry validation
passes 100,823/100,823 evidence checks with zero duplicate IDs or invalid rows.

The identity review index remains four context-dependent groups (Absolute
Truth, meditation, renunciation and Kurukṣetra), with 2,961 validated mentions
and no promotion authorization. No global alias substitutions were applied.

The incremental graph compiler published snapshot `build-febabac2edc85ef6` for
the new corpus hash. The validated snapshot contains 85,324 entities, 260,490
mentions, 173,980 accepted structural assertions, 17,874 candidate assertions,
142 events and 35 machine-verified provisional semantic assertions. Graph
validation checked all 173,980 assertions and found zero failures. Candidate and
review artifacts remain separate; no model-generated assertion was promoted.

`export_graph.py` now emits the rights-aware
`reports/graph_export_manifest.json` for the canonical local JSONL snapshot,
with hashes for 11 accepted/candidate/review artifacts and documented local
RDF/GraphML conversion guidance in `docs/graph-export.md`. The goals audit now
reports 6 complete gates, 1 partial gate and 3 incomplete gates: source catalog
closure, strict corpus completeness and qualified semantic evaluation remain
open. The milestone checkpoint remains 2,212 validated ChatGPT/in-agent passage
groups, with 2,788 still required to reach 5,000; the five prepared 500-row
ChatGPT manifests remain unprocessed until returned readings are supplied.

## 2026-12-16 — Historical ChatGPT reading reconciliation and 5,000 milestone

The read-only staged-reading audit initially found 4,000 completed readings
that were present in `data/ChatGPT` but absent from the authoritative result
ledger. They were not re-extracted. One missing batch-6 manifest was
reconstructed solely from matching task rows in the authoritative task ledger;
all 500 task IDs were found with no duplicate or missing IDs.

The optimized importer then processed batches 6–12 and 14 (500 rows each,
bounded as 200/200/100). All 4,000 rows passed task, current-source-hash,
schema, exact-evidence and ontology validation; zero rows were rejected, and
candidate persistence completed before every task-ledger closure. The final
audit reports 6,049 staged unique readings already valid, 1,496 historical
duplicate rows, zero eligible missing imports and zero source-hash mismatches.

The authoritative result/task ledger now contains 6,212 distinct completed
passage groups, so the 5,000-reading milestone is genuinely met. Candidate-only
physical totals after the imports are 13,187 entity rows, 1,423 relationship
rows, 827 event rows and 5,986 proposal rows; the accepted graph was not
promoted from these readings. The importer performance reports remain
session-scoped and bounded (the measured 200-row post-refactor runs are roughly
1.1–2.8 seconds, with validation progress every 25 records).

One incremental compiler pass published snapshot `build-26d7f28f2da6becd`,
retaining 85,324 entities, 260,490 mentions and 173,980 accepted structural
assertions while staging 18,467 candidate assertions. Its hard validation
checked all 173,980 accepted assertions with zero failures. The export manifest
and production checkpoint were regenerated after publication; no full graph
rebuild, remote inference or automatic semantic promotion occurred.

## 2026-12-16 — Continued canonical acquisition after the 5,000 milestone

The independent source queue completed another bounded 100-page batch in
994.60 seconds. It discovered 949 new navigation items and added 2,811
canonical sections with zero failed pages. The corpus checkpoint now records
894 completed pages, 87,965 passages and 12,250 pending queue items; the
increase in pending work reflects newly discovered navigation, not lost work.

The incremental discovery pass selected only those 2,811 new passage IDs and
merged 1,286 candidate rows from 5,596 valid evidence checks. Registry
classification now contains 23,848 normalized candidates (8,053 semantic),
with 7,384 unresolved/review-required candidates. Registry validation passes
101,751/101,751 evidence checks and zero duplicate candidate IDs; the four
contextual identity groups now contain 3,059 validated mentions and remain
unresolved without promotion.

Incremental publication snapshot `build-53cf899d77161dbf` is bound to the new
corpus hash. It contains 88,135 entities, 266,556 mentions, 179,643 accepted
structural assertions, 18,731 candidate assertions, 142 events and 35
machine-verified provisional semantic assertions. Hard validation checked all
179,643 accepted assertions with zero failures. The portable export manifest,
coverage report and production checkpoint were refreshed; the 6,212 completed
reading groups remain above the 5,000 target.

The compliance audit now recognizes the canonical-corpus gate as complete for
the current checkpoint (corpus count, graph count, source hash, queue failures
and published validation all agree). The overall goal remains incomplete only
because catalog closure, rights/edition scope and qualified semantic evaluation
are still open.

## 2026-12-16 — SPL closure and post-milestone acquisition

The work-filtered SPL crawl completed 66 pages in 656.00 seconds, added 10,452
canonical passages, and reported zero failed pages. The authoritative corpus
checkpoint now contains 106,413 passages across 1,137 completed source pages,
with 13,416 queue items pending and no queue failures. Inventory reconciliation
now reports 24 imported/complete-candidate works and 3 pending works; 24 works
are navigation-closed, while strict expected denominators remain unavailable.

Incremental discovery scanned only the 15,350 passages added since the prior
91,063-passage manifest. It merged 2,645 candidate rows from 12,452 valid
evidence checks and added 1,123 candidate identities. Classification now holds
25,123 normalized candidates (9,318 semantic, 15,805 lexical), with 8,595
review-required identities and 723 deterministic triage eligibles. Registry
validation reports zero duplicate IDs and 107,720/107,720 valid evidence checks.
The four contextual identity groups contain 3,207 validated mentions and remain
unresolved; no global alias substitutions or automatic promotion occurred.

Incremental graph publication snapshot `build-b1c470823cad2769` is bound to the
current corpus hash and validates all 217,455 accepted assertions with zero
failures. It contains 106,583 entities, 304,922 mentions, 217,455 accepted
assertions, 20,725 candidate assertions, 142 event records, 35 accepted
provisional semantic assertions and 319 semantic relationship candidates. The
export manifest, coverage report and production checkpoint were refreshed; the
6,212 completed ChatGPT/in-agent reading groups remain above the 5,000 target.

No further performance optimization was performed. The remaining gates are
catalog/denominator closure, independently qualified semantic evaluation, and
rights/edition scope confirmation.

## 2026-12-16 — Bhagavad-gītā acquisition follow-up

The work-filtered BG crawl completed 100 pages in 985.06 seconds. It reported
498 additions and zero failures; the authoritative checkpoint reconciles to
106,906 canonical passages, 1,237 completed pages and 13,316 pending queue
items. Inventory remains 24 imported/complete-candidate works and 3 pending;
24 works are navigation-closed and strict expected denominators remain
unresolved.

Incremental discovery selected only 493 new passage IDs, merged 511 candidate
rows from 1,899 valid evidence checks and added 44 candidate identities.
Classification now contains 25,167 normalized candidates (9,318 semantic and
15,849 lexical); registry validation reports 107,899/107,899 valid checks and
zero duplicate IDs. Contextual identity review now has five groups and 3,415
validated mentions, with promotion still disabled.

Snapshot `build-08afcac6e9eb3a67` was published incrementally and validates all
218,445 accepted assertions with zero failures. Current graph totals are
107,076 entities, 306,451 mentions, 218,445 accepted assertions, 20,833
candidate assertions, 142 event records, 35 accepted provisional semantic
assertions and 325 semantic relationship candidates. Export, coverage,
production checkpoint and compliance audit were refreshed; the audit remains
7 complete / 3 incomplete gates.

## 2026-12-16 — Śrīmad-Bhāgavatam acquisition follow-up

The work-filtered SB crawl completed 100 pages in 995.50 seconds, discovered
3,817 navigation items, added 4,049 reported passages and had zero failures.
The authoritative checkpoint now records 110,955 passages, 1,337 completed
pages and 17,033 pending queue items; the pending increase reflects newly
discovered navigation.

Incremental discovery selected only the 4,049 new passage IDs, merged 1,570
candidate rows from 6,901 valid evidence checks and added 102 candidate
identities. Classification now contains 25,269 normalized candidates (9,420
semantic, 15,849 lexical), with 8,689 review-required candidates. Registry
validation reports 108,764/108,764 valid evidence checks and zero duplicate IDs.
The five contextual identity groups contain 3,432 validated mentions and remain
unresolved without promotion.

Snapshot `build-9945e3217841b07e` was published incrementally and validates all
226,550 accepted assertions with zero failures. It contains 111,125 entities,
313,951 mentions, 226,550 accepted assertions, 21,061 candidate assertions,
142 event records, 35 accepted provisional semantic assertions and 332 semantic
relationship candidates. Coverage, export, checkpoint and compliance artifacts
remain to be refreshed after this snapshot if the command session is still
open; no semantic extraction or automatic promotion was performed.

## 2026-12-16 — ChatGPT batch 6–14 reconciliation

The optimized importer was rerun idempotently for
`chatgpt_batch14_500_readings.jsonl` against its matching manifest. The audit
found all 500 task IDs already valid-completed, zero eligible missing imports,
zero hash mismatches, and no graph promotion. Batch 14 therefore added no new
rows in this run and remains candidate-only.

The new range audit
(`reports/chatgpt_batches_6_14_reconciliation.json`) reconciles 4,500 manifest
passages across batches 6–14. Readings are present for batches 6–12 and 14
(4,000 rows total); batch 13 has a 500-row manifest and source report but no
`chatgpt_batch13_500_readings.jsonl`. The authoritative result ledger contains
6,212 valid-completed distinct passage tasks. The mathematically expected
6,712 count is reachable only after the missing batch-13 readings are supplied;
the importer did not fabricate or reconstruct them.

The 495-passage BG source delta acquired while the goal was paused was then
processed deterministically through discovery, registry validation and the
incremental compiler. Snapshot `build-af5d310140137df0` now matches the
111,450-passage corpus hash and validates 227,545 accepted assertions with zero
failures. It contains 111,620 entities, 315,434 mentions, 21,172 candidate
assertions, 142 event records, 35 accepted provisional semantic relationships
and 338 semantic relationship candidates. Coverage, export, production
checkpoint and compliance reports were refreshed; the audit is again 7
complete / 3 incomplete gates.

## 2026-12-16 — Bhagavad-gītā queue closure

The bounded BG crawl resumed from 1,637 completed pages and processed the
remaining 82 queued pages. It added 403 canonical passages, discovered no new
navigation items, recorded zero failed pages and zero malformed/recovered delta
records, and finished with 1,719 completed pages, 16,651 pending queue items and
112,838 canonical passages. The crawl elapsed time was 805.16 seconds.

Incremental discovery selected 398 genuinely new passage IDs and merged 410
candidate rows from 1,548 valid evidence checks, adding 26 candidate identities.
Classification now contains 25,395 normalized candidates (9,420 semantic and
15,975 lexical), with 8,692 review-required identities. Registry validation
reports 109,413/109,413 valid evidence checks, zero duplicate IDs and five
contextual identity groups containing 3,606 validated mentions; promotion
remains disabled.

Snapshot `build-9cc87f13f8eb04ea` matches the
`17fe3d198d95cb0417b02f471b6289a8bbe0a1505f5c7cbe2456c0b00235157a` corpus
hash and validates all 230,345 accepted assertions with zero failures. Current
graph totals are 113,008 entities, 319,427 mentions, 230,345 accepted
assertions, 21,555 candidate assertions, 142 event records, 35 accepted
provisional semantic assertions and 353 semantic relationship candidates.
Coverage, export, production checkpoint and the goals audit were refreshed;
the audit remains 7 complete / 3 incomplete gates. SB and CC acquisition and
independent semantic adjudication remain open.

## 2026-12-16 — Caitanya-caritāmṛta acquisition and publication

The bounded CC crawl processed 100 pages, discovered 2,674 navigation items,
added 2,978 canonical passages and recorded zero failed pages or malformed
recovery records. The checkpoint reached 1,919 completed pages, 23,113 pending
queue items and 120,156 canonical passages.

Incremental discovery selected 2,978 new passage IDs and merged 824 candidate
rows from 3,608 valid evidence checks, adding 90 candidate identities.
Classification now contains 25,600 normalized candidates (9,600 semantic and
16,000 lexical), with 8,867 review-required identities. Registry validation
reports 110,825/110,825 valid evidence checks, zero duplicate IDs and five
contextual identity groups containing 3,730 validated mentions; promotion
remains disabled.

Snapshot `build-bcd60f1ba5c6653b` matches the
`4b6c19dd61461c9390375175b2ae35fdbb163f605e9faf7d7511faaa27691d4d` corpus
hash and validates all 244,991 accepted assertions with zero failures. Current
graph totals are 120,326 entities, 330,240 mentions, 244,991 accepted
assertions, 22,003 candidate assertions, 142 event records, 35 accepted
provisional semantic assertions and 360 semantic relationship candidates.
Coverage, export, production checkpoint and the goals audit were refreshed;
the audit remains 7 complete / 3 incomplete gates. SB and CC queues remain
open, and qualified semantic adjudication and strict catalog denominators are
still required.

## 2026-12-16 — CC acquisition checkpoint and ChatGPT batches 15–24

The next bounded CC crawl processed 100 pages, added 307 canonical passages,
recorded no new navigation items, zero failed pages and zero malformed/recovery
records. The authoritative corpus checkpoint now records 2,019 completed pages,
23,013 pending queue items and 120,463 passages. This source delta was kept
separate from the last published graph snapshot while assignment preparation
ran; no semantic extraction was performed.

The assignment reconciliation selected ten independent 500-passage batches for
ChatGPT. It indexed all existing manifests, readings, assignment rows, task
ledger rows and result-ledger rows, then reserved 5,000 new passages with five
task kinds per passage. The report records a baseline of 6,712 valid-completed
readings, 65,624 eligible unassigned passages remaining after preparation, 307
newly acquired SB/CC passages selected, and 1,224 passages with unresolved
contextual identity evidence.

All ten manifests contain exactly 500 rows. Cross-batch overlap, overlap with
valid results or active assignments, missing passages and source-hash
mismatches are all zero. The assignment ledger now contains 8,000 unique
reserved passages. No batch-15–24 readings files or placeholder results were
created; expected output paths and the bounded 200/200/100 import contract are
recorded in `reports/chatgpt_batches_15_24_expected_outputs.json`.

## 2026-12-16 — Srimad-Bhagavatam acquisition follow-up

The bounded SB crawl processed 100 pages, discovered 3,988 navigation items,
added 4,340 canonical passages and recorded zero failed pages or malformed
recovery records. The checkpoint now records 1,819 completed pages, 20,539
pending queue items and 117,178 canonical passages; elapsed time was 996.07
seconds. Queue growth is expected because SB pages expose additional chapter,
volume and passage links.

Incremental discovery selected 4,340 new passage IDs and merged 1,519 candidate
rows from 6,760 valid evidence checks, adding 115 candidate identities.
Classification now contains 25,510 normalized candidates (9,535 semantic and
15,975 lexical), with 8,803 review-required identities. Registry validation
reports 110,415/110,415 valid evidence checks, zero duplicate IDs and five
contextual identity groups containing 3,616 validated mentions; promotion
remains disabled.

Snapshot `build-4a036c4ca09dc92b` matches the
`8dbcc3bd7804cde47fc6a401cdb5d25a0a778313c9c10884cc1869bf93874815` corpus
hash and validates all 239,029 accepted assertions with zero failures. Current
graph totals are 117,348 entities, 326,435 mentions, 239,029 accepted
assertions, 21,757 candidate assertions, 142 event records, 35 accepted
provisional semantic assertions and 360 semantic relationship candidates.
Coverage, export, production checkpoint and the goals audit were refreshed;
the audit remains 7 complete / 3 incomplete gates. SB remains partial because
navigation discovery expanded its queue; CC acquisition, strict denominators
and independent semantic adjudication remain open.

## 2026-12-16 — ChatGPT batch 13 reconciliation

The supplied `chatgpt_batch13_500_readings.jsonl` was reconciled against its
matching 500-row manifest and imported through the optimized session-scoped
validator/materializer. Three bounded batches (200/200/100) validated all 500
rows, found zero duplicate valid-completed tasks, zero source-hash/task/hash
mismatches, zero rejects and zero unresolved tasks. Candidate persistence
completed before each result-ledger update.

The authoritative ledger advanced from 6,212 to 6,712 distinct completed
passages, meeting the 5,000-reading milestone and the requested batch-range
total. The range reconciliation now reports all 4,500 batch-6–14 manifest
passages with readings present and no missing batch-13 rows. Candidate artifacts
remain review-only: 500 proposal rows were imported, no accepted semantic
assertion was promoted, and the graph was not compiled during this import.

The importer report is `reports/chatgpt_batch13_import.json`; the range audit is
`reports/chatgpt_batches_6_14_reconciliation.json`. Because the CC source delta
was already acquired but not yet compiled, the published graph snapshot remains
bound to the prior 117,178-passage corpus until the next authorized incremental
compile.

## 2026-12-16 — Owner-directed removal of ChatGPT batch 15–24 manifests

The owner clarified that the ten batch-15–24 manifest files were intentionally
removed. A deterministic restoration process was stopped before it committed
any files, and its temporary restoration/linkage scripts were removed. No
replacement manifests, placeholder readings or new assignments were created.

The 5,000 reservation rows remain in the assignment ledger because they were
already persisted by the preparation operation, but the corresponding manifest
package is not currently available for ChatGPT processing. This state is
recorded in `reports/chatgpt_batches_15_24_manifest_removal.json`; no future
import should treat those reservations as readable until the owner explicitly
requests replacement manifests or release/reconciliation of the reservations.

## 2026-12-16 — CC delta publication after batch-package clarification

The 307-passage CC delta was processed independently of the removed ChatGPT
manifests. Incremental discovery selected all 307 new IDs, merged 239 candidate
rows from 907 valid evidence checks and added 29 candidate identities.
Classification now contains 25,629 normalized candidates (9,603 semantic and
16,026 lexical), with 8,870 review-required identities. Registry validation
reports 110,961/110,961 valid evidence checks, zero duplicate IDs and five
contextual identity groups containing 3,790 validated mentions; promotion
remains disabled.

Snapshot `build-039f05806dec696a` matches the
`baa5bba40ff4c417217dbbf983d79a5e09133e01c13e3d7ff38dc43b424e4dfc` corpus
hash and validates all 245,605 accepted assertions with zero failures. Current
graph totals are 120,633 entities, 330,383 mentions, 245,605 accepted
assertions, 22,005 candidate assertions, 142 events, 35 accepted provisional
semantic assertions and 360 semantic relationship candidates. Coverage, export,
production checkpoint and goals audit were refreshed; the audit remains 7
complete / 3 incomplete gates.

## 2026-12-16 — SB bounded acquisition and publication (batch 2)

The next bounded SB crawl processed 100 pages, discovered 1,193 navigation items
and added 1,681 canonical passages. No page failed and no malformed or recovery
records were found. The authoritative corpus checkpoint now contains 122,144
passages, 2,119 completed pages and 24,106 pending queue items.

Incremental discovery selected the 1,681 new passage IDs, merged 970 candidate
rows and added 35 candidate identities after 4,068/4,068 evidence checks passed.
Classification and registry validation report 25,664 normalized candidates,
8,877 review-required identities, zero duplicate IDs and 111,212/111,212 valid
evidence checks. Five contextual identity groups contain 3,791 validated
mentions; promotion remains disabled.

Snapshot `build-62e9d007751e93f9` matches the
`cd76613a4f14a61c4fbcd5835b265e6c0b6adb6b32d308b673163122e07b58c3` corpus
hash and validates all 248,967 accepted assertions with zero failures. Current
graph totals are 122,314 entities, 332,983 mentions, 248,967 accepted
assertions, 22,051 candidate assertions, 142 events, 35 accepted provisional
semantic assertions and 364 semantic relationship candidates. Coverage, export,
production checkpoint and goals audit were refreshed; the audit remains 7
complete / 3 incomplete gates. The removed ChatGPT batch-15–24 package remains
untouched.

## 2026-12-22 — Phase 5B Viśvarūpa-guided architecture

The local Viśvarūpa checkout was audited read-only at commit
`a0a62dd2657f61f59b6e64c5d39ef5b5ccf6b1fd`. Required agent instructions,
architecture/audit documents, extraction contract/schema, workqueue, ontology,
validation gates, matcher, promotion and parallel modules were fingerprinted.
The audit records the MIT code license and CC BY 4.0 authored-data boundary;
source-specific licenses remain authoritative. Upstream graph edges and source
passages were not imported.

`phase5b_visvarupa.py` now provides a read-only SQLite source adapter and a
configuration-aware Phase 5B workqueue. Chapter windows are bounded in memory
and include target/context roles, exact hashes, token counts, source metadata,
existing entity handles, concept handles, speaker hints and the local
predicate vocabulary. The derived Phase 5 SQLite ledger holds the Phase 5B
configuration, batch, task, result and evidence tables; no corpus copy is
created. Task IDs include source hash, ontology/config, schema, prompt and rule
fingerprints. Owner/token lease fencing rejects stale completions.

The current production smoke batch reused three already-valid Phase 5 results
after exact source/config/evidence checks (`reused=3`, `pending=0`,
`invalidated=0`). New Phase 5B result payloads contain a single candidate
payload; reuse points to the immutable historical result rather than copying
raw and normalized JSON.

Bounded benchmark evidence (`reports/phase5b_benchmark.json`) covers 16 actual
passages across Bhagavad-gītā, Śrīmad-Bhāgavatam,
Caitanya-caritāmṛta and prose. Isolated and chapter-aware modes each produced
16/16 valid candidate results with exact evidence validity 1.0 and 67 candidate
occurrences (50 entities, 13 relationships, 3 events and 1 teaching). Measured
throughput was 512.5 and 521.1 passages/minute, with 42.4–43.8 MB resident
memory; chapter windows averaged 526.375 context tokens. These are structural
grounding measurements, not theological precision/recall claims.

The Phase 5 self-test was repaired to use a temporary ledger, and provider
reconciliation now rejects missing source hashes. The Phase 5B self-test passed
stale lease fencing, successful publication, expiry recovery, missing-hash
rejection and production-ledger isolation. The focused suite passed 21 tests.
No full-corpus extraction, remote transmission or graph compilation was run.

## 2026-12-19 — Source-only acquisition resumed with transactional archive (live checkpoint)

The resumable source-only runner completed and verified another 500-page batch
without invoking semantic extraction, entity resolution or graph compilation.
The authoritative queue now records 4,460 completed pages, 21,765 pending or
in-progress pages, zero failed pages and zero quarantined pages. The completed
batch produced 131,900 canonical passages; the source store and extracted source
archive both report `passed` verification, with 4,461 archived page payloads and
74,273 archived sections. Raw HTML remains temporary and is removed only after
archive/store verification; the extracted archive and SQLite source store remain
the replayable source of truth.

The single-writer watchdog remains active under the acquisition lock and has
advanced to the next queue batch. Remaining pages are uncached Vedabase pages,
so the runner is honoring the configured robots delay rather than issuing
parallel requests. The source checkpoint estimates approximately 219,907
seconds for the current queue at the measured 5.938 pages/minute; this is a
live, incomplete acquisition state, not a full-catalog completion claim.

The semantic evaluation intake was refreshed against the new snapshot with a
100-passage source-linked development/holdout set and 100 candidate examples.
All 100 automated evidence locator/hash checks passed. The report remains
`provisional_unadjudicated`: 80 examples are unlabeled, no qualified or human
review is claimed, and precision/recall/F1 remain null. This preserves the
mandatory review boundary rather than converting deterministic checks into
semantic quality claims.

## 2026-12-16 — SB bounded acquisition and publication (batch 3)

The next bounded SB crawl processed 100 pages and added 467 canonical passages;
no new navigation links, failed pages, malformed records or recovery records
were reported. The authoritative checkpoint now contains 122,929 passages,
2,319 completed pages and 23,906 pending queue items.

Incremental discovery selected the 467 new passage IDs, merged 595 candidate
rows and added 44 candidate identities after 2,309/2,309 evidence checks passed.
Classification and registry validation report 25,742 normalized candidates,
8,878 review-required identities, zero duplicate IDs and 111,551/111,551 valid
evidence checks. Five contextual identity groups contain 3,839 validated
mentions; promotion remains disabled.

Snapshot `build-f74205280ddf05c7` matches the
`57d9a1cb1ca423b8cc525e4372692af30cb0a1bd5364e7a71ebacf42ee635541` corpus
hash and validates all 250,538 accepted assertions with zero failures. Current
graph totals are 123,099 entities, 334,207 mentions, 250,538 accepted
assertions, 22,124 candidate assertions, 142 events, 35 accepted provisional
semantic assertions and 367 semantic relationship candidates. Coverage, export,
production checkpoint and goals audit were refreshed; the audit remains 7
complete / 3 incomplete gates. The removed ChatGPT batch-15–24 package remains
untouched.

## 2026-12-16 — CC bounded acquisition and publication (batch 3)

The next bounded CC crawl processed 100 pages and added 318 canonical passages;
no new navigation links, failed pages, malformed records or recovery records
were reported. The authoritative checkpoint now contains 122,462 passages,
2,219 completed pages and 24,006 pending queue items.

Incremental discovery selected the 318 new passage IDs, merged 333 candidate
rows and added 34 candidate identities after 1,156/1,156 evidence checks passed.
Classification and registry validation report 25,698 normalized candidates,
8,878 review-required identities, zero duplicate IDs and 111,384/111,384 valid
evidence checks. Five contextual identity groups contain 3,835 validated
mentions; promotion remains disabled.

Snapshot `build-ebeb79d3ccd53e42` matches the
`186243af2e97f2656f450c2bee8e6178cc1d205c6b5d9c69407b613391e906e3` corpus
hash and validates all 249,603 accepted assertions with zero failures. Current
graph totals are 122,632 entities, 333,288 mentions, 249,603 accepted
assertions, 22,062 candidate assertions, 142 events, 35 accepted provisional
semantic assertions and 364 semantic relationship candidates. Coverage, export,
production checkpoint and goals audit were refreshed; the audit remains 7
complete / 3 incomplete gates. The removed ChatGPT batch-15–24 package remains
untouched.
## 2026-12-22 — Phase 6 contextual pilot started

The frozen Phase 5B source and task ledger were reconciled before contextual
work. The authoritative source index contains 218,625 records, of which
218,450 are canonical passages and 175 are exact deduplicated provenance rows.
Historical semantic records were reduced to passage-level coverage rather than
counted as raw rows: 18,777 complete compatible ChatGPT readings, 4,800 valid
deterministic readings, 31 provider-specific complete passages and 1,878
partial-only passages produce a historical union of 25,014 distinct passages.
The Phase 6 production queue was initialized without copying source text and
reused the 18,777 compatible ChatGPT readings only after exact source-hash and
evidence validation. 193,436 canonical passages remain pending.

The first 100 contextual targets were selected across Bhagavad-gītā,
Śrīmad-Bhāgavatam, Caitanya-caritāmṛta and other prose. Ten chapter-aware
packages were claimed with owner/token leases. Packages 001–005 have now been
read by agents and imported through the transactional `ingest-agent` path:
50/50 returned rows were accepted, 340 evidence rows were materialized, and
all final evidence quotes matched their target text spans. Package 004 exposed
three predicates absent from the current ontology (`KILLS`, `OF_LINEAGE`, and
`CONTRASTS_WITH`); these were preserved as evidence-backed
`unresolved_relationships`, the failed results were reopened with fresh leases,
and the corrected rows were accepted without coercing them into the graph.
All imported payloads retain provider/model/config fingerprints,
interpretation summaries and unresolved identities, and remain candidate-only.

The importer is idempotent: re-running package 002 produced 10
`already_completed` outcomes, zero new evidence rows and no duplicate results.
The focused Phase 5B test file passes 3/3 tests. Pilot semantic precision and
recall remain unmeasured because an independent adjudication set has not yet
been created; exact grounding is a structural gate, not a theological quality
claim. Packages 006–010 remain claimed or in active reading. No corpus source,
graph snapshot or accepted assertion was modified, and no graph compilation or
external inference was run.

## 2026-12-22 — Phase 6 100-passage pilot closed

All ten chapter-aware packages have now been read, validated and imported.
`reports/phase6_pilot_100_results.json` independently reconciles 100 distinct
task IDs and 100 completed pilot tasks. It reports 1,014 exact evidence-span
checks with zero failures, zero package overlap, zero duplicate result IDs,
zero source-hash failures, zero task-identity failures and zero candidate-only
violations. The candidate-only pilot inventory contains 697 entity candidates,
137 ontology-compatible relationships, 46 events, 131 teachings and three
unresolved relationship proposals whose predicates are not currently in the
ontology. The 100 passages are distributed evenly across Bhagavad-gītā,
Śrīmad-Bhāgavatam, Caitanya-caritāmṛta and *Beyond Birth and Death* (25 each).

The importer materialized 997 deduplicated evidence links for the 1,014 claim
items, retained interpretation summaries and unresolved identities in result
payloads, and left the production queue at 100 pilot completions, 175
deduplicated provenance tasks, 18,777 historical reuses and 199,573 pending
tasks. A repeat of package 002 returned ten idempotent `already_completed`
outcomes with no new evidence. The package/result artifacts occupy 2,697,190
bytes. A measured idempotent importer session used 41.45–41.54 MB resident
memory and 0.056 seconds; agent interpretation time was not instrumented.

This closes the structural pilot gate only. No independent theological labels
exist yet, so semantic precision, recall and evidence entailment remain null;
all 100 contextual readings remain candidate-only and no graph compilation or
promotion was performed. The next bounded milestone is 500 passages, subject
to an adjudication plan and the same evidence/ontology safeguards.

## 2026-12-22 — Phase 6 500-passage expansion prepared

The 500-passage expansion was prepared without reusing the pilot assignments.
`reports/phase6_batch_500_packages.json` records exactly 500 newly claimed
passages in 50 ten-passage packages: 125 each from Bhagavad-gītā,
Śrīmad-Bhāgavatam, Caitanya-caritāmṛta and *Beyond Birth and Death* prose.
The production ledger now has the completed 100-passage pilot, the 175
deduplicated provenance rows, 18,777 historically reused compatible readings,
and 500 active contextual leases. Packages 001–003 have been dispatched to the
three available readers. No result placeholders were created; completion still
requires a real reading, exact evidence validation, candidate persistence and
lease-fenced task closure.

The first 12 expansion packages are now genuinely imported: 100/500 passages
completed, 1,980 additional evidence links materialized, zero rejects and 380
active leases remaining. The package namespace remains non-overlapping with
the pilot and is resumable; the next reader rotation is packages 013–015.

Packages 013–015 have since been reconciled as well. The current expansion
checkpoint is 150/500 completed passages, 2,558 additional evidence links, zero
rejected imports and 350 active leases. Packages 016–018 are the next reader
rotation; active claims continue to be excluded from completed counts.

The 016–018 rotation is now imported too. The expansion checkpoint is
180/500 completed passages, 3,018 additional evidence links, zero rejected
imports and 320 active leases. Packages 019–021 are now dispatched.

Packages 019–021 have now been imported: 210/500 expansion passages, 3,639
additional evidence links, zero rejects and 290 active leases. Packages 022–024
are the current reader rotation.

Packages 022–024 are now imported: 240/500 expansion passages, 4,196
additional evidence links, zero rejects and 260 active leases. Packages 025–027
are dispatched next.

Packages 025–027 are now imported: 270/500 expansion passages, 4,547
additional evidence links, zero rejects and 230 active leases. Packages 028–030
are dispatched next.

