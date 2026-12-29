# Blocker register

## Phase 5 architecture checkpoint - 2026-12-22

The architecture and bounded benchmark gates are complete. No source or graph
integrity blocker remains. Full-corpus semantic extraction is intentionally
pending a provider-quality/adjudication gate: the deterministic benchmark
proves throughput, exact evidence validation and recovery behavior, but it
does not establish qualified theological precision or recall. Those metrics
remain explicitly unqualified until independent labels are available.

The published graph snapshot predates the frozen source expansion, as required
by the Phase 5 constraint not to rebuild the graph. The Phase 5 ledger keeps
that distinction explicit and does not promote or overwrite historical
semantic artifacts. Current ledger status is 218,625 source/task rows, 4,800
completed deterministic benchmark tasks, 175 deduplicated tasks, 3
intentionally invalidated self-test tasks, and 213,647 pending tasks.

The architecture gate itself is passed in
`reports/phase5_architecture_acceptance.json`. Remaining work is a semantic
quality/adjudication decision for any provider-specific full-corpus run, not a
source, persistence, recovery or evidence-integrity failure. Rate limiting and
failed-task retry controls are available for that future run.

## Phase 4 source consolidation completed - 2026-12-22

No active source-consolidation blocker remains. The source archive, canonical
JSONL export, and rebuilt SQLite store reconcile successfully and are frozen
by `reports/source_freeze_manifest.json`. One catalog/navigation root page is
present in the archive/store but not the 26,225-item acquisition queue; it has
zero extracted sections and is documented as an expected denominator
difference. Twenty-one source-cache metadata entries still have no raw payload,
but the extracted archive manifest has no missing payloads and independent
archive verification passed, so they do not represent lost extracted evidence.

Exact normalized-text duplicates are intentionally retained with source
locations for provenance review. No canonical source representation was
deleted. No active acquisition lock or worker remains; historical
`.source_acquisition.lock.stale-*` markers are retained as provenance. The
semantic graph remains a separate, unfrozen workstream and was not modified
by this phase.

## Source-only acquisition completed - 2026-12-22

No active acquisition blocker remains. The authoritative queue is exhausted at
26,225 completed pages with zero pending or in-progress items. The final
receipt reports 218,625 canonical passages, zero failures and zero quarantines;
archive and SQLite store verification passed independently. Raw HTML cleanup is
complete, the acquisition lock is absent, and both workers have exited. The
semantic/graph pipeline was intentionally left untouched; any remaining graph
work is outside this source-acquisition objective.

## Verified source-only recovery batch checkpoint - 2026-12-22 (recovered loop batch 2)

The recovered source-only worker completed another 500-page batch. The durable
receipt records 23,787 completed pages, 2,438 pending pages, 210,704 canonical
passages, and zero failures or quarantines; archive and SQLite store
verification passed and the graph snapshot remained unchanged. The remaining
blocker is the unfinished source coverage queue, not a detected integrity
failure.

## Verified source-only recovery batch checkpoint - 2026-12-22 (recovered loop batch 1)

After recovering an interrupted source-only worker, the resumed loop completed
another 500-page batch. The durable receipt records 23,287 completed pages,
2,938 pending pages, 209,074 canonical passages, and zero failures or
quarantines; archive and SQLite store verification passed and the graph
snapshot remained unchanged. The remaining blocker is the unfinished source
coverage queue, not a detected integrity failure.

## Verified source-only recovery batch checkpoint - 2026-12-21 (resumed loop batch 6)

The resumed source-only worker completed another 500-page batch. The durable
receipt records 22,451 completed pages, 3,774 pending pages, 206,302 canonical
passages, and zero failures or quarantines; archive and SQLite store
verification passed and the graph snapshot remained unchanged. The remaining
blocker is the unfinished source coverage queue, not a detected integrity
failure.

## Verified source-only recovery batch checkpoint - 2026-12-21 (resumed loop batch 5)

The resumed source-only worker completed another 500-page batch. The durable
receipt records 21,951 completed pages, 4,274 pending pages, 204,683 canonical
passages, and zero failures or quarantines; archive and SQLite store
verification passed and the graph snapshot remained unchanged. The remaining
blocker is the unfinished source coverage queue, not a detected integrity
failure.

## Verified source-only recovery batch checkpoint - 2026-12-21 (resumed loop batch 4)

The resumed source-only worker completed another 500-page batch. The durable
receipt records 21,451 completed pages, 4,774 pending pages, 203,051 canonical
passages, and zero failures or quarantines; archive and SQLite store
verification passed and the graph snapshot remained unchanged. The remaining
blocker is the unfinished source coverage queue, not a detected integrity
failure.

## Verified source-only recovery batch checkpoint - 2026-12-21 (resumed loop batch 3)

The resumed source-only worker completed another 500-page batch. The durable
receipt records 20,951 completed pages, 5,274 pending pages, 201,429 canonical
passages, and zero failures or quarantines; archive and SQLite store
verification passed and the graph snapshot remained unchanged. The remaining
blocker is the unfinished source coverage queue, not a detected integrity
failure.

## Verified source-only recovery batch checkpoint - 2026-12-21 (resumed loop batch 2)

The resumed source-only worker completed another 500-page batch. The durable
receipt records 20,451 completed pages, 5,774 pending pages, 199,796 canonical
passages, and zero failures or quarantines; archive and SQLite store
verification passed and the graph snapshot remained unchanged. The remaining
blocker is the unfinished source coverage queue, not a detected integrity
failure.

## Verified source-only recovery batch checkpoint - 2026-12-21 (resumed loop batch 1)

The resumed source-only worker completed another 500-page batch. The durable
receipt records 19,951 completed pages, 6,274 pending pages, 198,191 canonical
passages, and zero failures or quarantines; archive and SQLite store
verification passed and the graph snapshot remained unchanged. The remaining
blocker is the unfinished source coverage queue, not a detected integrity
failure.

## Source-only worker recovery - 2026-12-21

The acquisition worker exited after the queue reached 19,451 completed pages,
leaving one recoverable `in_progress` page and a stale PID lock. No failure,
quarantine, or temporary archive/store file was found. Exactly one source-only
loop has been resumed and is progressing; the remaining blocker is still the
unfinished source coverage queue, not an integrity failure. The last durable
500-page receipt (19,096 completed) passed archive and SQLite store verification.

## Verified resumed source-only batch checkpoint - 2026-12-21 (cumulative batch 20)

The resumed source-only worker completed another 500-page batch with archive
and SQLite store verification passed. The authoritative queue records 15,096
completed and 11,129 pending pages, 179,419 canonical passages, and zero
failures/quarantines. The loop has begun the next batch; the remaining blocker
is the open source coverage queue, not a detected integrity failure.

## Verified resumed source-only batch checkpoint - 2026-12-21 (cumulative batch 19)

The resumed source-only worker completed another 500-page batch with archive
and SQLite store verification passed. The authoritative queue records 14,596
completed and 11,629 pending pages, 177,240 canonical passages, and zero
failures/quarantines. The loop has begun the next batch; the remaining blocker
is the open source coverage queue, not a detected integrity failure.

## Verified resumed source-only batch checkpoint - 2026-12-21 (cumulative batch 18)

The resumed source-only worker completed another 500-page batch with archive
and SQLite store verification passed. The authoritative queue records 14,096
completed and 12,129 pending pages, 175,029 canonical passages, and zero
failures/quarantines. The loop has begun the next batch; the remaining blocker
is the open source coverage queue, not a detected integrity failure.

## Verified resumed source-only batch checkpoint - 2026-12-20 (cumulative batch 17)

The resumed source-only worker completed another 500-page batch with archive
and SQLite store verification passed. The authoritative queue records 13,596
completed and 12,629 pending pages, 172,833 canonical passages, and zero
failures/quarantines. The loop has begun the next batch; the remaining blocker
is the open source coverage queue, not a detected integrity failure.

## Verified resumed source-only batch checkpoint - 2026-12-20 (cumulative batch 16)

The resumed source-only worker completed another 500-page batch with archive
and SQLite store verification passed. The authoritative queue records 13,096
completed and 13,129 pending pages, 170,707 canonical passages, and zero
failures/quarantines. The loop has begun the next batch; the remaining blocker
is the open source coverage queue, not a detected integrity failure.

## Verified resumed source-only batch checkpoint - 2026-12-20 (cumulative batch 15)

The resumed source-only worker completed another 500-page batch with archive
and SQLite store verification passed. The authoritative queue records 12,596
completed and 13,629 pending pages, 168,458 canonical passages, and zero
failures/quarantines. The loop has begun the next batch; the remaining blocker
is the open source coverage queue, not a detected integrity failure.

## Verified resumed source-only batch checkpoint - 2026-12-20 (cumulative batch 14)

The resumed source-only worker completed another 500-page batch with archive
and SQLite store verification passed. The authoritative queue records 12,096
completed and 14,129 pending pages, 166,303 canonical passages, and zero
failures/quarantines. The loop has begun the next batch; the remaining blocker
is the open source coverage queue, not a detected integrity failure.

## Verified resumed source-only batch checkpoint - 2026-12-20 (cumulative batch 13)

The worker was safely resumed after its prior process terminated. The resumed
loop completed 500 pages with archive and SQLite store verification passed.
The authoritative queue records 11,596 completed and 14,629 pending pages,
164,066 canonical passages, and zero failures/quarantines. The remaining
blocker is the open source coverage queue, not a detected integrity failure.

## Verified source-only batches 7-12 checkpoint - 2026-12-20

The source-only worker completed six additional 500-page batches with archive
and SQLite store verification passed for each. The latest receipt records
10,832 completed and 15,393 pending pages, with zero failures/quarantines.
Batch 13 is active; the remaining blocker is the open source coverage queue,
not a detected integrity failure.

## Verified source-only batch checkpoint - 2026-12-20 (batch 6)

The source-only worker completed a sixth 500-page batch with archive and
SQLite store verification passed. The queue records 7,832 completed and
18,393 pending pages, with zero failures/quarantines. The remaining blocker is
the open source coverage queue, not a detected integrity failure.

## Verified source-only batch checkpoint - 2026-12-20 (batch 5)

The source-only worker completed a fifth 500-page batch with archive and
SQLite store verification passed. The queue records 7,332 completed and
18,893 pending pages, with zero failures/quarantines. The remaining blocker is
the open source coverage queue, not a detected integrity failure.

## Verified source-only batch checkpoint - 2026-12-20 (batch 4)

The source-only worker completed a fourth 500-page batch with archive and
SQLite store verification passed. The queue records 6,832 completed and
19,393 pending pages, with zero failures/quarantines. The remaining blocker is
the open source coverage queue, not a detected integrity failure.

## Verified source-only batch checkpoint - 2026-12-20 (batch 3)

The source-only worker completed a third 500-page batch with archive and
SQLite store verification passed. The queue records 6,332 completed and
19,893 pending pages, with zero failures/quarantines. The remaining blocker is
the open source coverage queue, not a detected integrity failure.

## Verified source-only batch checkpoint - 2026-12-20

The source-only worker completed another 500-page batch with archive and SQLite
store verification passed. The queue records 5,832 completed and 20,393 pending
pages, with zero failures/quarantines. The remaining blocker is the open source
coverage queue, not a detected integrity failure.

## Verified source-only batch checkpoint - 2026-12-19

The repaired source-only worker completed another 500-page batch with archive
and SQLite store verification passed. The queue records 5,332 completed and
20,893 pending pages, with zero failures/quarantines; the next batch is active.
The remaining blocker is coverage volume, not a detected integrity failure.

## Live source-only acquisition status - 2026-12-19

The repaired source-only worker remains active. The authoritative queue records
5,215 completed pages, 21,009 pending pages, one in progress, and zero failures
or quarantines. The remaining blocker is the still-open authorized source queue;
semantic and graph work remains intentionally untouched until this acquisition
track is complete.

## Queue-write retry repair - 2026-12-19

| ID | Issue | Impact | Current handling / resolution needed |
|---|---|---|---|
| B105 | A second source-only writer hit `PermissionError: [WinError 5]` during atomic queue replacement. | The writer stopped before fetching the next page; repeated interruptions would make the long acquisition run unreliable. | Repaired `_write_json`/`_write_jsonl_atomic` with fsync and bounded exponential retry/backoff in `_atomic_replace`; preserved the temp artifact and restarted one loop. Monitor the repaired run for recurrence. |

## Live source-only continuation - 2026-12-19

The prior source-only writer terminated during an atomic Windows queue-file
replacement. The newer temp queue was parseable and contained the completed
page that had already been persisted to the archive, corpus and source store.
The queue was promoted only after checking that all existing item IDs and
completed IDs were preserved and that failure/quarantine counts did not regress.
One resumable loop is active again.

| ID | Issue | Impact | Current handling / resolution needed |
|---|---|---|---|
| B103 | A source-only writer hit `PermissionError: [WinError 5]` during `os.replace(discovery_queue.json.tmp, discovery_queue.json)`. | The process stopped after durable page publication but before the queue rename; an unguarded restart could have reprocessed the page or discarded the newer queue state. | Resolved for this interruption by promoting the validated temp queue, preserving a pre-recovery backup and writing `reports/source_acquisition_queue_recovery.json`. Continue the single locked loop and monitor for recurrence. |
| B104 | The authorized source queue remains open after recovery. | 4,646 pages are complete and 21,584 remain pending/in-progress; full source-corpus closure is not yet achieved. | Keep the source-only loop active under the robots delay; do not invoke semantic extraction or graph compilation from this checkpoint. |

## Source-only checkpoint - 2026-12-19

The source acquisition track is now independent of semantic and graph work.
After 130 source-only pages, 3,727 pages are completed and 22,498 remain
pending; zero pages failed or were quarantined. The source archive and indexed
store verify cleanly, while the last graph snapshot remains unchanged. The
remaining source blocker is coverage volume, not graph integrity.

| B102-S | Authorized source queue remains open. | 22,498 discovered pages remain pending after 3,727 completed pages; no failed pages are present. | Continue restart-safe bounded source-only acquisition; do not trigger graph builds from source checkpoints. |

| B102-G | Semantic quality remains provisional and unadjudicated. | This source-only initiative intentionally performs no semantic extraction or promotion. | Preserve the existing candidate/review lifecycle and evaluate semantics in a separate future stage. |

## Current-state update - 2026-12-19

The latest validated checkpoint contains 127,874 canonical passages from 3,597
completed source pages, with 22,628 pages pending and zero failed pages. The
extracted source archive contains 3,598 pages and 70,227 sections; raw HTML has
been removed after hash/archive/graph gates, and archive-only replay and
restoration verification pass. The remaining blockers are source inventory
closure and qualified semantic adjudication, not raw-page retention.

| B101 | The authoritative source queue remains open after the latest bounded SB/CC acquisitions. | The current checkpoint contains 127,874 passages from 3,597 completed pages, with 22,628 pages still pending and zero failed pages; SB and CC remain partial, while `transcripts` and `letters` are explicitly unavailable locally. | Continue the existing restart-safe, rights-aware acquisition in bounded batches and reconcile each source delta through archive verification, incremental extraction and one validated graph publication. |

| B102 | Semantic quality is still provisional and unadjudicated. | Structural evidence/hash validation is clean, but the 100-row evaluation intake has no independent qualified labels; precision, recall, entailment, identity, modality and event metrics remain null. | Keep all model/in-agent semantic outputs candidate-only and obtain independent qualified development/held-out annotations before promotion or quality claims. |

| B100 | Existing Git history/index still contains large generated artifacts. | The read-only repository guard and complete migration manifest report 7,328 tracked generated/local files (2,957,881,881 present working-tree bytes), 3,848 tracked paths absent from the working tree after guarded cleanup, and 21 tracked files over 50 MiB. Removing or rewriting them is a repository-history operation and is not safe to perform implicitly. | Keep the guard and `reports/repository_migration_manifest.jsonl` active; perform an owner-approved migration or history rewrite separately, with a verified local backup. |

| B98 | Storage lifecycle migration is only partially complete. | The extracted source archive, guarded raw-page removal, persistent artifact/dependency catalog and ChatGPT receipt/archive are verified. A normalized SQLite candidate now passes exact parity, but its 1.048 GiB footprint and measured build/verification cost provide no current benefit, so JSONL remains authoritative. | Preserve the parity reports and revisit a SQLite cutover only when a measured workload/storage advantage and rollback plan exist. |

| B99 | Historical derived reports were not synchronized to the current graph snapshot. | `goals_compliance_audit.py` was rerun read-only after storage changes; the current audit now reports 7 complete and 3 incomplete gates against the live 125,550-passage validation. Older milestone reports remain historical rather than authoritative. | Resolved for the current compliance audit; retain older reports as historical and do not treat them as live baselines. |

| B97 | The overlap audit found 54 same-source, same-URL exact duplicate record groups in the canonical corpus. | These rows share normalized and raw text hashes but have distinct passage IDs; deleting or merging them without confirming canonical section identity could alter evidence lineage and graph counts. The other exact/near overlaps are provenance-classified mirrors or intentional scriptural reuse. | Keep the 54 groups unchanged until a source-aware deduplication policy identifies the canonical record, preserves aliases/evidence, and proves graph-output equivalence. |

| B96 | ChatGPT batches 6–43 are structurally integrated, but their semantic assertions remain candidate-only. | 18,777 readings are source/hash/ontology-valid and fully ledger-completed, yet no qualified reviewer has adjudicated entailment, entity identity, relation direction, event interpretation or theological distinctions; accepted graph counts therefore exclude model assertions. | Preserve all evidence and provenance in the candidate/review lifecycle; obtain independent semantic adjudication before any promotion. This is separate from the open source acquisition and rights/coverage blockers below. |

| B95 | The bounded SB queue remains open after the latest acquisition pass. | The authoritative corpus now has 125,292 passages and 2,923 completed source URL records, but 23,302 source URLs remain pending; SB remains partial and strict catalog denominators are unavailable. | Continue the existing restart-safe, rights-aware SB/CC acquisition in bounded batches. Reconcile each source delta through incremental discovery and one validated publication; do not claim full catalog coverage. |

| B94 | The bounded CC queue remains open after the latest acquisition pass. | The authoritative corpus now has 124,835 passages and 2,823 completed source URL records, but 23,402 source URLs remain pending; CC remains partial and strict catalog denominators are unavailable. | Continue the existing restart-safe, rights-aware SB/CC acquisition in bounded batches. Reconcile each source delta through incremental discovery and one validated publication; do not claim full catalog coverage. |

| B93 | The bounded SB queue remains open after the latest acquisition pass. | The authoritative corpus now has 124,503 passages and 2,723 completed source URL records, but 23,502 source URLs remain pending; SB remains partial and strict catalog denominators are unavailable. A queue-save interruption was recovered without corruption or duplicate passage publication. | Continue the existing restart-safe, rights-aware SB/CC acquisition in bounded batches. Reconcile each source delta through incremental discovery and one validated publication; do not claim full catalog coverage. |

| B92 | The bounded CC queue remains open after the latest acquisition pass. | The authoritative corpus now has 124,036 passages and 2,619 completed source URL records, but 23,606 source URLs remain pending; CC remains partial and strict catalog denominators are unavailable. | Continue the existing restart-safe, rights-aware SB/CC acquisition in bounded batches. Reconcile each source delta through incremental discovery and one validated publication; do not claim full catalog coverage. |

| B91 | The bounded SB queue remains open after the latest acquisition pass. | The authoritative corpus now has 123,713 passages and 2,519 completed URL records, but 23,706 source URLs remain pending; SB remains partial and strict catalog denominators are unavailable. | Continue the existing restart-safe, rights-aware SB/CC acquisition in bounded batches. Reconcile each source delta through incremental discovery and one validated publication; do not claim full catalog coverage. |

| B90 | The bounded CC queue remains open after the latest acquisition pass. | The authoritative corpus now has 123,251 passages and 2,419 completed pages, but 23,806 queue items remain pending; CC remains partial and strict catalog denominators are unavailable. | Continue the existing restart-safe, rights-aware SB/CC acquisition in bounded batches. Reconcile each source delta through incremental discovery and one validated publication; do not claim full catalog coverage. |

## Critical execution repair evidence (2026-12-15)

| ID | Issue | Impact | Current handling / resolution needed |
|---|---|---|---|
| B36 | The owner-pilot artifact mixed v1 flat relationship rows, v2 nested rows and incomplete task rows. | A later v2 batch could make the historical eight appear to contain zero relationships and overwrite the candidate layer with only five current rows. | Resolved offline: the common normalizer and cache recovery now report 13 raw proposals/13 candidate rows (8 v1 + 5 v2), retain 21 incomplete rows, bind source hashes/evidence and merge candidate artifacts idempotently. No accepted assertion changed. |
| B37 | Provider reset headers can be compound (`1h12m0s`) and request/token windows expire independently; failed reservations previously remained in the run budget. | A first-number parser could block or misbudget requests for the wrong duration, and failed calls could consume local reservations. | Resolved in the repaired provider: duration parsing supports compound/fractional units, request/token windows are separate, daily counters are not reset by short token expiry, raw SDK headers are retained and failed reservations are released. Regression tests cover the supplied headers. |
| B38 | The portable notebook previously loaded canonical tasks before generating synthetic work, accepted missing results as empty, and checkpointed failures as done. | Cloud workers could transmit without per-task authorization or silently mark incomplete extraction complete. | Resolved in `portable_worker.py` and `notebooks/portable_semantic_batch.ipynb`: synthetic-first manifest construction, per-task authorization/hash checks, strict schema validation, exact one-result handling, retryable failure/incomplete/blocked states and configuration-bound checkpoints. |
| B39 | Two legacy root-level HF connectivity scripts require `HF_MODEL` during pytest collection. | `python -m pytest -q` cannot collect the full repository in an environment without the optional HF benchmark variable. | No semantic code is blocked: `python -m pytest -q tests` passes 94 tests. Set the optional HF benchmark environment or exclude those scripts for a full root-level collection; no remote inference was attempted here. |

## Viśvarūpa reuse audit (2026-12-15)

| ID | Issue | Impact | Current handling / resolution needed |
|---|---|---|---|
| B40 | The upstream registry contains 3,425 alias entities, but 1,895 have no exact Vedabase evidence in the current corpus snapshot. | Upstream presence is not proof that an entity occurs in or belongs to the authorized Vedabase graph. | `registry/upstream_reconciliation.jsonl` marks these `unsupported_in_vedabase`; they remain candidates only and are not promoted. Re-run `python pipeline.py visvarupa-audit` after corpus growth. |
| B41 | 555 Viśvarūpa transliteration match-key collisions span distinct upstream records. | Spelling normalization can identify a review collision but cannot establish theological or narrative identity. | The adapter records `ambiguous_identity` and preserves every upstream pack/id/provenance. Human/contextual review is required before any merge. |
| B42 | Several upstream packs cite non-redistributable or unknown-license source texts (for example BORI, HCAL, GRETIL/reference-only records). | Reusing upstream source text or quotations could exceed the source licence even when the code is MIT. | `reports/visvarupa_source_inventory.json` preserves each manifest `licence` and `redistribute` flag. Only metadata/aliases are reused in this batch; no upstream passages are copied. |

## Authoritative current-state note (2026-12-15)

Use `reports/current_semantic_snapshot.json` for current counts; older blocker
rows retain their historical milestone values for auditability. The current
snapshot contains 77,701 passages, 77,871 entities, 157,652 validated accepted
assertions, 35 machine-verified provisional substantive semantic assertions,
262 strict relationship candidates, 26 open-world relationship candidates, 20
open-world entity candidates, 142 event candidates and 2,498 unresolved
mentions. Acquisition has 494 completed pages,
10,898 pending pages, 14 navigation-closed works and zero verified
full-denominator works. The separate seed registry contains 116 accepted seeds,
23,550 candidate records and 7,139 unresolved/review-required candidate
identities; accepted graph counts are unchanged. The owner pilot used one Groq
request and 5,658 tokens; reconciliation preserves 13 raw proposals and 13
candidate rows (8 v1 + 5 v2), all pending review.

## Current execution additions (2026-12-15)

| ID | Issue | Impact | Current handling / resolution needed |
|---|---|---|---|
| B31 | Provider credentials and processing gates are process-local and were absent during the initial repair audit; the current status artifact now shows them inherited, but no new remote call was made in this repair batch. | A future process must re-check the gates before spending quota or transmitting canonical text. | `reports/groq_provider_status.json` records presence only (never the secret), SDK 2.36.0, `remote_processing_authorized:true`, `zero_cost_confirmed:true` and zero new requests in this batch. Run the synthetic benchmark or a bounded permission-gated batch only when the owner intends to spend the available free quota; keep `GROQ_MAX_AUTHORIZED_USD=0`. |
| B32 | Portable cloud workers have not yet returned a validated result, and no canonical text was exported by this coding process. | Cloud model quality, latency and memory metrics remain unmeasured; semantic graph growth remains candidate-only. | `notebooks/portable_semantic_batch.ipynb` and `task_exchange.py` are executable and default-deny. A metadata-only export produced 7 new tasks and skipped 3 completed pilot passages (`source_text_included: false`); source text requires an explicit `--allow-remote-corpus` gate. |
| B33 | Existing review artifacts predate assertion-level dependency metadata. | A historical approval cannot be proven dependency-bound until the next review pass upgrades it; changed evidence or endpoints must not silently survive. | `semantic_relationships.py` now fingerprints candidate content, evidence passage/span, endpoint identities, ontology and review policy. Existing approvals are retained after current evidence validation and receive append-only dependency bindings during the next review; changed dependencies are explicitly rejected. |
| B34 | The owner-authenticated ten-passage run used the historical v1 materializer, which stored flat model relationship rows in empty arrays; two submitted passage IDs were also absent from the response. | The original report understated semantic output (0 materialized relationships) and the missing rows require retry before expansion. | `python pipeline.py groq-reconcile` made zero API calls, recovered 8 evidence- and ontology-valid relationship candidates from the preserved raw response, recorded the 2 missing IDs and kept all rows pending review. Use the current v2 provider for the next authorized batch; do not repeat this completed request. |
| B35 | The historical seed-discovery checkpoint fingerprint (`6126b051…`) predates the current corpus fingerprint (`de6decca…`). The first bounded delta is complete, but the manifest was created after that acquisition and cannot prove which older passages changed before the milestone. | Future scans must not silently process changed existing IDs or duplicate evidence. A full historical rescan is still unnecessary and expensive. | `incremental_seed_discovery.py` processed 19,349 direct-acquisition passages, installed `registry/discovery_passage_manifest.jsonl` for all 77,701 IDs and validated 15,606 exact evidence rows. Repeat runs select zero unchanged IDs; changed IDs are blocked by default and require explicit `--allow-changed` review. Treat pre-manifest historical changes as an unresolved coverage limitation, not as a reason to rescan blindly. |

| ID | Issue | Impact | Current handling / resolution needed |
|---|---|---|---|
| B30 | Shared structural validation is now implemented, but no qualified reviewer has yet adjudicated model entailment, endpoint identity or the new passage-level inventories. | Structurally valid Groq/HF candidates remain provisional and recall/precision cannot be claimed; remote semantic expansion must still be intentionally bounded even when the current process has free-quota gates. | `ontology_engine.validate_candidate_rows()` is used by all providers; the focused repository suite passes 94 tests, the stable passage evaluation set is explicitly unqualified, and the deterministic 100-passage pilot produced no accepted semantic assertions. |
| B1 | The owner's BBT permission is stated in `goals.md`, but the approved editions and redistribution/model-provider scope have not been recorded. | Canonical text and derived graph cannot be assumed publishable. | Source HTML, passages and graph are gitignored and marked `local_only_scope_unconfirmed`. Record exact permission terms before exports or provider processing. |
| B2 | The supplied Chroma corpus covers 17 of 27 catalog books; ten books are absent from Chroma. Bounded direct Vedabase acquisition now gives all 27 books at least one passage; fourteen works have exhausted their discovered queues, but 10,898 pages remain pending and no work is strict-fully processed. | Full eligible corpus coverage cannot be claimed. | `reports/chroma_import.json`, `reports/coverage.json` and `discovery_queue.json` record the ten Chroma gaps, 77,701 current passages, queue-closure signals, direct queue state and resumable expansion. |
| B3 | Chroma metadata provides reconstructed URLs for all imported records, but those URLs are not independently verified against current pages; edition IDs remain unknown. | Source identity and redistribution scope require explicit provenance labels. | Imported records carry `url_status: reconstructed`, `edition_status: unknown`, and local-only rights policy. Verify selectively before any export. |
| B4 | No qualified semantic reviewer or reviewed gold set is recorded. | Semantic precision and evidence-support targets cannot be claimed. | Keep 15,061 graph candidates (including 27 open-world rows), 262 strict relationship candidates and 2,498 unresolved alias mentions separate. `reports/semantic_gold_set.jsonl` provides a 20/20/60 provisional positive/negative/holdout intake with 100/100 evidence checks, while `reports/semantic_evaluation.json` explicitly leaves qualified metrics null. |
| B5 | 9,652 purport records do not match the legacy `Context: ... | Purport: ...` delimiter. | Context/purport separation is unresolved for those records. | Preserve original records and normalized content with `normalization_status: unresolved_context_boundary`; do not infer repeated translation context. |
| B6 | The current accepted semantic edges are built from deterministic source inspection; the local model comparison produced no structured outputs and no semantic recall evaluation exists. | Quality targets for nuanced relationships are unmet. | Keep deterministic review and local/hybrid model outputs separate; evaluate both on an independently labeled sample before changing promotion policy. |
| B7 | An earlier exploratory registry run reported 90,660 raw candidates, but its exact raw evidence ledger was overwritten before the corrective artifact separation was applied. | That historical run cannot be independently revalidated at record level; current metrics must not be conflated with it. | Preserve the historical summary in `reports/seed_discovery_legacy_90660.json`, treat `registry/raw_discovery.jsonl` (53,822 exact-span records) as the current authoritative ledger, and do not claim the old raw count as reproducible evidence. |
| B8 | No qualified human/scholarly reviewer has adjudicated the expanded registry. The current 200-example evaluation set is provisional and has no precision/recall metrics. | Automatic semantic promotion and the goals.md quality targets remain unavailable. | Keep 6,426 candidates unresolved/review-required; the eight promoted seeds are explicitly snapshot-bound provisional approvals, not scholarly validation. Obtain an independently labeled sample before any bulk promotion. |
| B9 | Candidate discovery is source-complete only for the current local 77,541-passage corpus; fourteen discovered navigation queues are closed, but 10,930 pages remain pending after CC navigation expanded and ten books are not represented in Chroma. | Cross-book entity recall and final definition-of-done coverage remain incomplete. | Continue resumable acquisition batches under the existing rights and robots policy; do not rebuild unaffected graph artifacts. |
| B10 | The historical full promotion validator exhausted available memory, so the default unbounded path is not safe for large batches. | Large automatic promotion remains unsafe even though the bounded batch succeeded. | The streaming candidate-scoped validator is now implemented and passed 95,197 evidence checks for the eight snapshot-bound approvals. Keep future promotions bounded and hash-checked; do not bypass evidence gates. |
| B11 | Contextual alias resolution and relationship extraction are deterministic candidates, not scholarly judgments. | Some of the 1,301 resolved aliases and 207 relationship candidates may still require theological or grammatical correction. | Preserve the rule, matched evidence and exact spans for every row; retain 1,751 abstentions and all 207 relationship candidates in review queues until an adjudicated set exists. |
| B12 | The classifier still contains upstream/type risks for Goloka, Vedāṃtas/Vedānta, Parva, Bandhu, Aṣṭaka, Mitra and Lava. | A frequency-ranked or upstream-derived type could collapse places, terms, works, lineages and personalities. | `registry/contextual_candidate_reviews.jsonl` records a bounded 50-row source-linked review queue, including ten risk rows. All remain `review_required`; no automatic correction or promotion is made. |
| B13 | The local model has executed, but no qualified semantic reviewer has evaluated the contextual candidate queue and the model produced no structured outputs. | Contextual triage improves auditability but does not establish entity identity or semantic precision/recall. | `reports/local_model_semantic_pilot_history.json` records the offline runs; obtain human labels before changing types or promoting additional candidates. |
| B14 | Candidate relationships involving newly promoted entities remain unadjudicated and include possible false directions (for example, a parent/type pattern can overread a commentary clause). | The graph has 20 machine-provisional substantive edges, but no human/scholarly semantic verification. | `graph/candidates/promoted_entity_relationships.jsonl` and the snapshot-bound review ledger retain exact evidence; keep unresolved candidates pending review and do not infer scholarly acceptance from entity promotion. |
| B15 | The new contextual semantic engine has no independently adjudicated gold set. | Entity linking, relation direction and event classification quality cannot yet be expressed as qualified precision/recall, even when deterministic evidence checks pass. | `semantic_evaluation.py` and `reports/semantic_gold_set.jsonl` provide a reproducible intake and preliminary label agreement only; `reports/semantic_pilot_evaluation.jsonl` still contains 40 structured, unlabeled examples. Keep all 287 pilot assertions and 142 event nodes pending review. |
| B16 | The first local model comparison was not semantically useful. | A real offline GPT-2 run was completed, but it produced zero structured outputs across 100 contexts; model-assisted recall/precision remains unmeasured. | `reports/local_model_semantic_pilot.json` records actual execution, CPU-only hardware, no external transmission, 263.559-second runtime and zero model-supported candidates. Do not promote model output. |
| B17 | Published substantive semantic edges are machine-verified provisional only. | The current graph contains 20 provisional teacher, disciple, devotion and genealogy edges, but none is human/scholarly verified. | `graph/review/relationship_review_decisions.jsonl` is snapshot-bound and append-only; `human_reviewed` remains false. Obtain qualified adjudication before treating these edges as verified knowledge. |
| B18 | Event extraction currently uses trigger phrases and source order, not validated event identity or chronology. | The 142 event nodes are useful review anchors but cannot support causal or chronological graph claims. | Event records carry exact evidence, `source_order_only`, `not_inferred_from_cooccurrence` and `pending_review` status. |
| B19 | The published graph has been validated against the current 77,541-passage corpus, but the catalog acquisition gap remains despite fourteen navigation-closed works. | Semantic coverage and recall across the ten Chroma-missing books cannot be considered complete. | Continue the separate resumable queue (10,930 pending pages) without rescanning unaffected cached passages. |
| B20 | The contextual relationship review is deliberately narrow: 29 unique triplets are provisionally accepted from 260 strict candidate IDs (40 current decision rows, including deduplicated support), while 231 candidate IDs remain pending/rejected, including all `INSTRUCTS` candidates. | Candidate coverage is broader than accepted semantic coverage; unsupported model or lexical co-occurrence must not enter the accepted graph. | Keep all candidates in `graph/candidates/semantic_relationships.jsonl`, retain rejection reasons and exact evidence, and expand review only through explicit snapshot-bound decisions. |
| B21 | Event extraction is functional but remains trigger-based and source-order-only. | The 142 event records are not validated event identities and cannot support inferred chronology, causality or participation claims as verified facts. | Keep `graph/events.jsonl` and `graph/candidates/events.jsonl` pending review; require event-level adjudication and explicit temporal evidence before promotion. |
| B22 | The supplied excerpt audit is bound to a historical 219-candidate snapshot, not the current strict snapshot. | Twenty-two audited IDs are absent and 34 current IDs lack audit rows; excerpt triage cannot be applied as current approval. | `reports/semantic_relationship_excerpt_audit.json` preserves both hashes, full local contexts, exact-match counts and zero promotion authorization. Re-run adjudication against the current snapshot before any ledger decision. |
| B23 | Open-world endpoint corrections are deterministic review candidates, not verified identities. | The 22 corrected rows include unknown and ambiguous endpoints; promoting them would risk conflating titles, epithets, compounds and distinct personalities. | Keep `graph/candidates/open_world_relationships.jsonl` and `open_world_entities.jsonl` pending. Review source context and identity alternatives independently; do not merge candidate IDs automatically. |
| B24 | The local model executed on 100 complete audit contexts but produced zero structured JSON outputs. | Model-assisted extraction currently adds no measurable semantic recall or precision and cannot support promotion. | Preserve `reports/open_world_local_model_pilot.jsonl`/`.json` as an offline evaluation; require an independently labeled set and a model that reliably emits the requested schema before using model output. |
| B25 | High-value candidate type conflicts remain unresolved. | The contextual artifact contains 77 distinct IDs and 41 existing PhilosophicalConcept conflicts across the requested personality/place surfaces. | `registry/contextual_reclassifications.jsonl` records exact evidence and alternatives with `merge_authorized:false`; obtain qualified review before registry mutation or accepted promotion. |
| B26 | Groq configuration is not inherited by the coding process, and the zero-cost confirmation gate is not set. | No new remote semantic expansion or independent GPT-OSS-20B comparison can run safely; the ledger contains one historical owner-supplied request, while this repair made zero new API requests. | `reports/groq_provider_status.json` records the missing key without exposing credentials. Re-run from a process that inherits `GROQ_API_KEY`; for any remote call also set `GROQ_ZERO_COST_CONFIRMED=true` and keep `GROQ_MAX_AUTHORIZED_USD=0`. Canonical text additionally requires `--allow-remote-corpus` and `GROQ_REMOTE_PROCESSING_AUTHORIZED=true` after provider/rights scope is confirmed. |
| B27 | The owner-reported Groq benchmark has no independently reproduced held-out result in this repository. | The 6-case result demonstrates feasibility but does not establish corpus-wide precision/recall or tokens per correct relationship. | `reports/groq_benchmark.json` preserves the supplied metrics and a separate 120B/20B low/medium/batched plan. Run the synthetic-only benchmark when credentials are safely inherited; keep canonical calls gated. |
| B28 | The authenticated Hugging Face account reports `isPro=false`; current official documentation gates new Docker/Gradio compute Spaces behind a paid plan. | The requested private `vedabase-kg-inference` CPU Basic duplication returned HTTP 403 before any subscription or payment action, so hosted connectivity and CPU benchmark measurements are unavailable. | `reports/hf_space_eligibility.json` records the 403 attempt. `vedantrupwal/Ask-The-Pandit` remains unchanged. The isolated `hf-space/` package and `hf_space_semantic.py` adapter are ready; deploy only after the account becomes eligible or the owner explicitly authorizes a zero-cost alternative. |
| B29 | Historical Groq records used a flat relationship shape and a ten-passage response omitted two passage IDs; the original provider treated both defects as zero candidates. | Remote semantic expansion cannot be evaluated until the repaired path is run under the owner’s explicit zero-cost, credential and canonical-text gates. | The v2 normalizer, strict schema, replay report, task ledger, cumulative merge and 17 regression tests are implemented. Offline replay recovered 8 proposals and preserved 2 missing results as incomplete; no API request was made. |
## Current semantic restoration state (2026-12-15)

The older current-state note above predates the restored publication and is
retained for historical audit. The authoritative current baseline is now:

- 77,701 canonical passages; 77,871 graph entities; 157,652 accepted assertions.
- Accepted assertion families: 155,402 structural, 2,087 bibliographic, 128 mention-attribution and 35 substantive semantic.
- The 35 substantive rows are machine-verified provisional only (22 `PARENT_OF`, 8 `DEVOTEE_OF`, 3 `TEACHER_OF`, 2 `DISCIPLE_OF`); 29 are recovered historical approvals.
- 262 strict candidates, 26 open-world relationship candidates, 20 open-world entity candidates, 142 event candidates and 2,498 unresolved mentions remain outside the accepted semantic boundary.
- Validation passed for all 157,652 assertions with zero failures. `reports/semantic_graph_outcomes.json` and `reports/current_semantic_snapshot.json` are regenerated from this snapshot.

| ID | Issue | Impact | Current handling / resolution needed |
|---|---|---|---|
| B43 | The prior published snapshot had retained review rows but materialized zero of the historical 29 substantive triplets. | Semantic graph traversal lost valid provisional edges even though source evidence and review decisions remained available. | Resolved by `relationship_reconciliation.py`, supersession-aware review selection and an incremental compile. `reports/historical_relationship_reconciliation.json` records 29/29 `supported_eligible`, exact evidence validation, 29/29 unrelated-addition dependency invariance and the final materialization. |
| B44 | No portable cloud worker result has been imported in the current process. | Portable CPU/GPU model quality, latency and candidate growth remain unmeasured; no imported relationship/entity/event can yet be evaluated. | Resolved integration boundary: `task_exchange.import_results()` validates hashes/evidence and writes candidate-only outputs; `pipeline.py` consumes all three `portable_cloud_*` files and records their fingerprints. `reports/portable_worker_compiler_integration.json` is explicitly `ready_no_imported_rows`. |
| B45 | Groq credentials and remote-processing gates are absent from this coding process. | No additional remote inference or canonical-text transmission can be safely executed here; owner-generated live results remain separate. | `reports/groq_provider_status.json` records `blocked_credentials_not_inherited`, zero current-run requests/tokens, and lifetime six requests/17,936 tokens without exposing credentials. Resume only from an owner-authorized process with the existing zero-cost gates. |

## Semantic production batch (2026-12-15)

| ID | Issue | Impact | Current handling / resolution needed |
|---|---|---|---|
| B46 | The 50 upstream entity reviews and 50 upstream relationship-hypothesis reviews are machine-contextual decisions, not qualified human or scholarly adjudication. | Six type corrections, 21 ambiguous identities and 49 relationship hypotheses cannot enter the accepted graph solely from this batch. | `registry/upstream_entity_reviews.jsonl` and `graph/candidates/upstream_relationship_hypotheses.jsonl` preserve exact local evidence, alternatives, provenance and `human_reviewed:false`. Obtain qualified review before promotion. |
| B47 | Direct BG/SB/CC extraction produced 55 evidence-backed candidate rows and one new `Virāḍrāja` surface, but they remain outside the accepted semantic snapshot. | Candidate growth is measurable, but accepted semantic counts and traversal do not change until dependency-bound review decisions are created. | The incremental compiler now stages and fingerprints `graph/candidates/semantic_production_relationships.jsonl` and `semantic_production_entities.jsonl` in snapshot `build-79afd1e22a9880d0`; keep them candidate-only until review. |
| B48 | Most upstream relationship hypotheses have only local co-occurrence or no local occurrence; upstream source loci are not Vedabase evidence. | Importing or promoting those edges would violate the source-authority boundary and risk cross-tradition identity errors. | The hypothesis artifact records 1 local candidate match, 38 ambiguous co-occurrences, 6 negated/ambiguous cases and 5 absent cases; no upstream edge was imported. |

| B49 | The 36 in-agent passage results pass task/source/evidence validation, but two of 17 relation rows fail the current ontology and none are qualified scholarly judgments. | Candidate novelty is measurable, but semantic precision, recall, endpoint identity and theological entailment remain unverified. | Keep all 17 relationships, 84 entity rows and 27 events candidate-only; retain the two ontology-invalid relations as audit-only and obtain independent labels before promotion. |
| B50 | Two in-agent relation candidates conflict with the current ontology (`SpiritualPractice` as a `CAUSES` domain and `DivineManifestation` as a `PARENT_OF` range). | Coercing either endpoint would introduce an incorrect type or relationship. | Preserve both as audit-only rows with exact evidence and validation errors; decide through an ontology/reviewer change, not automatic coercion. |
| B51 | The Viśvarūpa workqueue specification expects Sanskrit IAST loci, while this bounded authorized source set is Vedabase English text with canonical passage IDs. | A Sanskrit quote/locus cannot be supplied without inventing source content. | Use the documented `itihasa-v1-adapted-to-vedabase-english` task shape with exact local English quote/span/hash; do not fabricate Sanskrit fields. |
| B52 | Corpus and rights gaps remain independent of the successful local semantic milestone. | The graph cannot satisfy full-catalog coverage or publishability criteria yet. | Continue checkpointed acquisition/rights verification separately; do not block bounded semantic extraction on those gaps. |

| B53 | The 100-passage in-agent batch is source-grounded but not independently adjudicated. | Candidate novelty and evidence validity are measurable, but semantic precision/recall and theological correctness are not established. | Keep 37 relationship, 433 entity-evidence and 130 event rows candidate-only; create an independently labeled review set before promotion. |
| B54 | The consolidated candidate repair was followed by a long incremental compiler pass. | None for the current snapshot; the compiler completed and validation passed, but a clean-build equivalence comparison remains a separate quality gate. | Snapshot `build-e93a79dd95b876ca` and `graph/build_checkpoint.json` record the incremental fingerprints; `reports/graph_validation.json` is `passed_published_snapshot` with zero failures. |
| B55 | Several readings required ontology/evidence corrections during replay (unsupported type labels and exact quote mismatches). | A first-pass reading can be rejected even when the interpretation is useful; silently accepting it would weaken provenance. | Corrections are separate revisioned JSONL files; rejected rows remain retryable and the final repair imported only validated rows. |
| B56 | The 90 new in-agent readings are source-grounded and evidence/hash validated, but they have no independent theological or scholarly adjudication. | The 76 relationship rows, 852 physical entity rows and 199 event rows cannot be treated as verified knowledge or used for automatic promotion. | Keep all rows candidate-only with `promotion_authorized:false`; build an independently labeled review set before any semantic promotion. |
| B57 | The repair importer reports 843 current entity candidates while the physical JSONL artifact contains 852 rows because nine historical audit rows are retained for provenance. | Summing physical line counts with importer counts would overstate newly materialized entities. | Report both values explicitly; use `reports/in_agent_semantic_repair.json` for validated repair counts and the JSONL line count for retained audit inventory. |
| B58 | The latest incremental graph publication has not been followed by a forced graph clean-build comparison for the new in-agent candidate set. | Incremental validation passed, but newest-batch clean/incremental equivalence remains an open quality gate. | Run the bounded clean comparison when resources permit; do not rebuild the corpus or promote candidates while this remains open. |
| B59 | The 500-passage exploration target is not reached. | Semantic coverage remains limited to 226 distinct completed passages, all concentrated in the current BG priority queue. | Preserve the checkpoint and continue 10–20 passage batches across the configured BG/SB/CC priorities without reprocessing completed groups. |
| B60 | The recovered ChatGPT readings are source-grounded and structurally validated, but they are not independently adjudicated theological assertions. | 1,496 recovered readings produced candidate-only relationship/entity/event/proposal rows; none can be treated as accepted semantic knowledge solely from this reconciliation. | Keep `graph/candidates/in_agent_semantic_*` and `in_agent_semantic_proposals.jsonl` pending review. `reports/chatgpt_recovery_import.json` records zero automatic promotion and the exact evidence/provenance boundary. |
| B61 | The first recovery importer attempt terminated while writing proposal audit rows because the JSONL writer requires an `id` field. | Candidate/result artifacts had already been published, so a naive retry could duplicate or close tasks out of order. | Add stable proposal IDs, use session-scoped bulk materialization, reconcile valid result-ledger rows before selecting new batches, and close authoritative task groups only after publication. The interrupted 200 rows were recovered idempotently; no unresolved recovery task remains. |
| B62 | Ingestion still loads the 77,701-passage corpus once per independent process invocation. | A single 500-row import is fast, but repeatedly starting separate worker processes pays the 7–10 second source-load cost each time. | Reuse the shared passage index within each import session; the benchmark records source loading separately. A persistent on-disk index/long-lived worker is optional future work and was not added as unrelated infrastructure. |
| B63 | Existing ChatGPT readings remain candidate-only and are not independently adjudicated. | The 2,212 completed passage groups increase evidence coverage but do not establish scholarly semantic precision or justify automatic promotion. | Keep all new relationship/entity/event/proposal rows pending review; use the prepared non-overlapping manifest only through the same local hash/evidence/ontology importer. |
| B64 | The separate missing-catalog/source-acquisition track was not advanced during this ingestion sprint. | The authoritative local corpus remains 77,701 passages; full catalog coverage and rights/edition verification are still incomplete. | Continue acquisition only through the existing checkpointed, rights-aware workflow; do not block local ChatGPT-result ingestion or transmit canonical text without explicit authorization. |

| B65 | The five new ChatGPT assignments are prepared but no returned readings exist yet. | The 5,000 distinct validated-reading milestone cannot be reached by counting manifests; only validated local imports count. | `data/ChatGPT/chatgpt_assignment_ledger.jsonl` and the five production manifests are ready. Import returned readings through `chatgpt_recovery_import.py`/`task_exchange.import_results` with unchanged hashes and review-only promotion. |
| B66 | The bounded source crawl added 2,300 sections while the accepted graph remains bound to the prior snapshot. | New source material is locally acquired but not represented in accepted assertions until an authorized incremental extraction/compile run. | `corpus/checkpoint.json` records 80,001 passages, 594 completed pages, 10,836 pending and zero failures. Keep acquisition and semantic processing as separate checkpoints; do not run a full graph rebuild. |
| B67 | Four systemic unresolved alias groups remain context-dependent. | Global substitutions could conflate Brahman/Absolute Truth, yoga/meditation, practice/concept renunciation, or Kurukṣetra place/event. | `registry/contextual_identity_review_groups.jsonl` preserves 2,504 exact mentions and candidate alternatives with `promotion_authorized:false`; require contextual or qualified human adjudication. |

| B68 | The current source queue remains incomplete after the latest bounded crawl. | The local corpus has 87,965 passages and 27 works with some material, but 12,250 queue items remain pending, six works remain pending in the reconciled inventory, and no work has a strict full denominator. | Continue the existing rights-aware, restart-safe crawl in bounded batches; preserve the graph snapshot and queue checkpoint between batches. |
| B69 | The 5,000 validated-reading milestone was previously open. | The authoritative ChatGPT/in-agent result ledger now contains 6,212 distinct validated passage groups; the threshold is met without counting assignments. | Resolved for this milestone by importing eight existing 500-reading bundles through the hash/evidence/ontology validator. Continue preserving candidate-only status and do not re-run extraction. |
| B70 | Semantic quality remains unadjudicated. | Structural graph validation is clean, but the goals audit still reports `provisional_unadjudicated`; qualified entity/link/relation precision, recall and evidence-entailment metrics are null. | Obtain independently annotated development and held-out sets with qualified review before promoting substantive candidates or claiming the 95% targets. |
| B71 | Rights and edition scope are not fully recorded for redistribution. | The local graph and export manifest are explicitly `local_only_scope_unconfirmed`; imported Chroma URLs are reconstructed and edition IDs remain unknown. | Record the approved BBT editions and model/export scope before transmitting or distributing protected source text or derived exports. |

| B72 | The bounded SPL acquisition pass is complete, but the authoritative source queue is still open. | The corpus now has 106,413 passages from 1,137 completed pages; 13,416 queue items remain pending, three catalog works remain pending in inventory reconciliation, and strict expected denominators are still unavailable. | Continue the existing restart-safe, rights-aware queue in bounded work-filtered batches. Do not rebuild unaffected graph components; reconcile each new checkpoint through incremental discovery and publication. |

| B73 | The expanded candidate registry contains many unresolved identities after source growth. | 25,123 normalized candidates include 8,595 review-required identities; 3,207 mentions remain in four context-dependent alias groups. | Preserve candidate/review separation and exact evidence; perform contextual or qualified review before any identity merge or semantic promotion. |

| B74 | The BG bounded acquisition pass reduced but did not close the remaining catalog queue. | The checkpoint now records 106,906 passages and 13,316 pending pages; BG still has 382 pending pages, while SB and CC remain the other open works. | Continue bounded work-filtered acquisition through the existing queue, then reconcile and publish only changed source deltas. |

| B75 | The SB bounded acquisition pass expanded navigation faster than it closed the source queue. | The checkpoint now records 110,955 passages from 1,337 completed pages, with 17,033 pending queue items; inventory still has three partial works and no strict denominators. | Continue the same restart-safe SB/CC work-filtered queue. Treat newly discovered navigation as expected queue growth and keep each graph publication bound to the current corpus hash. |

| B76 | The post-SB derived-report refresh did not return after the validated graph publication. | `build-9945e3217841b07e` and its hard-validation output are persisted, but coverage/export/production-checkpoint/compliance summaries were last confirmed at the preceding BG checkpoint. | Refresh those read-only derived reports before the next source batch; do not recompile or re-extract solely for reporting. |

| B77 | Batch 13 in the requested ChatGPT range has a manifest and source report but no readings JSONL. | Batches 6–12 and 14 reconcile to 4,000 supplied readings and the authoritative ledger has 6,212 valid-completed passages; the requested 6,712 total is short by exactly 500. | Obtain the original `chatgpt_batch13_500_readings.jsonl` and import it through the same hash/evidence/ontology validator. Do not reconstruct readings from the report or manifest. |

| B78 | The post-SB derived-report refresh was pending while the source delta was uncompiled. | Resolved: the 495-passage BG delta was processed and snapshot `build-af5d310140137df0` now matches the 111,450-passage corpus; coverage, export, checkpoint and audit artifacts are current. | Keep B77 open for the missing batch-13 readings; no further action is required for the former reporting lag. |

| B79 | The BG navigation queue is now closed, but SB and CC still have open navigation queues and the catalog has no reconciled strict expected denominator. | The authoritative checkpoint contains 112,838 passages and zero failed pages; coverage reports BG as navigation-closed, while SB has 7,953 pending pages and CC has 8,698. Full catalog completeness and source recall cannot yet be claimed. | Continue the existing restart-safe SB/CC acquisition track in bounded batches; reconcile each delta and keep the graph bound to its current corpus hash. |

| B80 | SB navigation continues to expand as deeper chapter and passage links are discovered. | The latest bounded SB batch added 4,340 passages and 3,988 navigation items with zero failures; the authoritative checkpoint now has 117,178 passages, 20,539 pending queue items, and SB remains partial with 11,841 work-filtered pages pending. | Continue bounded SB/CC acquisition through the existing restart-safe queue; treat queue growth as unresolved inventory rather than claiming completeness. |

| B81 | Batch 13 readings were previously unavailable, preventing reconciliation of the requested 6,712-reading range. | Resolved: the supplied 500-row bundle imported with zero rejects, zero hash/task/ontology failures and candidate persistence before ledger closure. The authoritative ledger now contains 6,712 valid-completed distinct passages. | Preserve the batch-13 report and range reconciliation; keep all semantic rows candidate-only pending qualified review. |

| B82 | The CC source delta was acquired and candidate-merged while the graph remained paused. | 2,978 CC passages are in the corpus and 824 candidate rows were merged with valid evidence, but classification and graph publication have not yet run; the published snapshot remains bound to 117,178 passages. | On resume, classify/validate the CC delta and run one incremental compile/export/checkpoint cycle; do not perform semantic re-extraction. |

| B83 | The CC delta is now compiled, but the remaining SB and CC navigation queues still prevent full catalog closure. | Resolved for the delta: snapshot `build-bcd60f1ba5c6653b` covers 120,156 passages and validates 244,991 assertions with zero failures. Coverage still reports SB 11,841 pending pages and CC 11,272 pending pages; strict expected denominators remain unknown. | Continue bounded, restart-safe SB/CC acquisition and reconcile each source delta. Do not claim full catalog coverage until denominators and missing works are resolved. |

| B84 | The latest CC source delta is acquired but not yet incorporated into the published graph snapshot. | The checkpoint has 120,463 passages and zero crawl failures; the last validated graph snapshot covers 120,156 passages. This is intentional while the new ChatGPT assignment manifests are prepared, not a data-loss condition. | Process the 307-passage CC delta through incremental discovery/registry validation and one graph publication before relying on graph counts for the new source state. |

| B85 | The owner intentionally removed the batch-15–24 manifest files after assignment reservations were persisted. | The assignment ledger retains 5,000 prepared reservations, but no corresponding manifest files or readings files exist; those reservations must not be treated as processable work. | Do not restore or recreate the manifests. Await an explicit owner request to release/reconcile the reservations or prepare a replacement package. |

| B86 | The latest CC source delta was awaiting graph publication. | Resolved: snapshot `build-039f05806dec696a` now matches the 120,463-passage corpus hash and validates 245,605 assertions with zero failures. | Continue bounded SB/CC acquisition; keep source acquisition and any future assignment package changes separately checkpointed. |

| B87 | The bounded SB queue remains open after the latest acquisition pass. | The authoritative corpus now has 122,144 passages and 2,119 completed pages, but 24,106 queue items remain pending; navigation discovery continues to expand the denominator, and the catalog still lacks strict expected totals. | Continue the existing restart-safe, rights-aware SB/CC acquisition in bounded batches. Reconcile each source delta through incremental discovery and one validated publication; do not claim full catalog coverage. |

| B88 | The bounded CC queue remains open after the latest acquisition pass. | The authoritative corpus now has 122,462 passages and 2,219 completed pages, but 24,006 queue items remain pending; CC remains partial and strict catalog denominators are unavailable. | Continue the existing restart-safe, rights-aware SB/CC acquisition in bounded batches. Reconcile each source delta through incremental discovery and one validated publication; do not claim full catalog coverage. |

| B89 | The bounded SB queue remains open after the latest acquisition pass. | The authoritative corpus now has 122,929 passages and 2,319 completed pages, but 23,906 queue items remain pending; SB remains partial and strict catalog denominators are unavailable. | Continue the existing restart-safe, rights-aware SB/CC acquisition in bounded batches. Reconcile each source delta through incremental discovery and one validated publication; do not claim full catalog coverage. |

| B90 | Inventory status metadata had not been reconciled with the live queue and corpus after the storage lifecycle work. | The catalog previously showed all 29 works as pending even though local evidence supports 25 imported works, two partial works, and two unavailable works. This obscured acquisition state without changing source data. | Resolved as a metadata correction by running `reconcile_inventory.py`; `reports/inventory_reconciliation.json` now records per-work queue, navigation, corpus, and Chroma evidence. The inventory gate remains open because SB/CC are partial and strict catalog denominators/missing sources are unresolved. |

| B91 | A bounded SB acquisition temporarily advanced the corpus beyond the published graph snapshot. | The checkpoint reached 125,569 passages while the prior graph remained at 125,550; source/archive verification was valid but graph-bound validation was intentionally stale during the incremental build. | Resolved by the cached incremental publication `build-b179a016b56878be`; graph validation now matches the current corpus hash with 125,569 passages, 125,739 entities, 255,820 assertions, and zero failures. |
| B92 | The authoritative source queue is still open after the latest source-only checkpoint. | 4,460 pages are complete and 21,765 remain pending/in-progress; the current measured throughput is 5.938 pages/minute under the configured robots delay, so full closure is not yet achieved. | The single-writer watchdog remains active. Continue checkpointed acquisition; preserve the extracted archive and source store, and do not treat this live checkpoint as full-catalog completion. |

| B93 | Phase 5B structural validation is complete, but deterministic schema/grounding checks do not establish theological precision or recall. | The bounded BG/SB/CC/prose benchmark produced valid candidate payloads and exact evidence, but no independent adjudication labels exist for qualified semantic metrics. | Keep all Phase 5B outputs candidate-only; create an independently reviewed development/holdout set before semantic promotion or 95% quality claims. |
| B94 | Full-corpus Phase 5B extraction and graph publication remain intentionally unrun. | The read-only adapter, configuration-aware queue, strict hash/evidence checks, reuse, fencing and recovery are verified on bounded samples only. | Select an authorized provider/configuration through the existing quality gate, then process bounded batches; do not transmit source text or compile the graph from this architecture benchmark alone. |
| B99 | The Phase 6 100-passage pilot is structurally complete but not semantically adjudicated. | All 100 tasks passed exact evidence/hash/task/ontology checks, yet semantic precision, recall and theological entailment remain unmeasured. | Resolved the pilot-return blocker; proceed to the bounded 500-passage batch only with an independent review set planned, retaining every result candidate-only. |
| B100 | The current ontology does not contain every semantically useful predicate proposed by contextual readers. | Package 004 proposed `KILLS`, `OF_LINEAGE`, and `CONTRASTS_WITH`; accepting them directly would violate the ontology gate, while coercing them would distort meaning. | Preserve unsupported predicates in candidate-only `unresolved_relationships` with exact evidence and an explicit proposed predicate; require a separately reviewed ontology change before promotion. |
| B101 | Structural evidence validity is not semantic adjudication. | The imported 100-passage pilot has exact quote/span/hash validity and ontology-domain checks, but no independent labels for theological precision, recall or entailment. | Build an independently reviewed development/holdout set before any semantic promotion; keep all contextual outputs candidate-only and do not claim quality targets. |
| B102 | The 500-passage expansion has been claimed but only its first packages are under contextual reading. | 500 unique tasks are reserved in 50 packages; no placeholders or inferred completions exist, and the ledger correctly shows them as claimed until actual readings are imported. | Continue bounded reader rotation and import each package through `ingest-agent`; preserve all claims and recover leases if the session stops. |
| B103 | The 500-passage expansion is partially processed. | 100/500 passages are imported and 400 remain claimed; this is genuine progress but not the 500-passage milestone. | Continue packages 013 onward through the same contextual read/validate/persist workflow; do not count active claims as completed readings. |
| B104 | The 500-passage expansion remains in progress after a third bounded import round. | 300/500 passages are now accepted with 4,506 exact evidence checks and zero structural failures; 200 tasks remain claimed, so the expansion gate is not complete. | Continue packages 031 onward through the same contextual read/validate/persist workflow. Preserve candidate-only status and do not count active claims as completed readings. |
| B105 | The 500-passage expansion remains in progress after packages 031–035. | 350/500 passages are accepted with 5,388 exact evidence checks and zero structural failures; 150 tasks remain claimed, so the expansion gate is not complete. | Continue packages 036 onward through the same contextual read/validate/persist workflow. Preserve candidate-only status and do not count active claims as completed readings. |
| B106 | Structural completion of the 500-passage contextual expansion does not establish semantic precision or theological entailment. | All 500 rows pass task/hash/span/candidate-only checks, but no independent qualified adjudication has measured entity resolution, relationship precision/recall or teaching correctness. | Keep all 5,332 entity, 1,033 relationship, 373 event and 675 teaching candidates candidate-only. Build an independently labeled development/holdout set before any promotion or quality claim. |
| B107 | The completed 500-passage expansion produced no reference, causal-claim or cross-text-link rows, and no explicit speaker/listener metadata rows. | The arrays are supported by the importer and the package audit records zero values for these fields; this is a semantic coverage gap, not evidence that the corpus contains no such material. | Future package instructions now explicitly require these arrays and attribution metadata when source-supported. Treat the current zero counts as an unresolved extraction-quality limitation and do not infer absence. |
| B108 | The 1,000-passage expansion and full-corpus semantic run have not started. | The 500-passage structural gate passed, but independent semantic adjudication is still missing; starting another large batch before quality review would scale unmeasured errors. | Keep the 500-passage checkpoint as the production baseline. Build and adjudicate a labeled development/holdout set, then authorize the next bounded batch without graph publication or automatic promotion. |
| B109 | The 1,000-passage expansion is prepared but not yet semantically processed. | 1,000 new tasks are claimed in 100 packages; only packages 001–003 are currently dispatched, so active claims are not completed readings. | Continue bounded contextual reading/import with the same source/hash/evidence gates. Do not count leases as completed and do not publish or promote candidates. |
| B110 | The 1,000-passage expansion is only partially processed; comparison adjudication is complete but not qualified theological review. | 250/1,000 new passages are accepted with zero structural failures. All 20 comparison rows have independent agent labels, but recall is null and the labels are development signals rather than qualified scholarly judgments. | Continue bounded imports. Preserve the comparison artifact, build an exhaustive/qualified evaluation set before quality claims, and keep all candidates unpromoted. |
| B111 | The 1,000-passage expansion remains in progress after the latest reconciliations. | 480/1,000 new passages are accepted with zero structural failures; 520 remain claimed. The independent comparison remains a development signal with null recall, not qualified theological adjudication. | Continue the existing non-overlapping reader/import rotation. Keep candidate-only outputs, preserve exact evidence, and do not compile or promote until the batch and qualified review gates are complete. |

| B112 | Independent semantic precision/recall is still unmeasured for the repaired runner. | The bounded Codex contract sequence validates 1/1, 3/3 and 10/10 rows with exact evidence and zero structural failures, but no independently adjudicated reference set was used. | Build a reviewed development/holdout set before making semantic-quality or theological-entailment claims; keep all outputs candidate-only. |
| B113 | Full regression collection includes two environment-dependent Hugging Face tests. | `test_hf_connection.py` and `test_hf_extraction.py` fail collection when `HF_MODEL` is absent; the remaining 154 tests pass. | Configure the intended HF model before running those two tests; do not weaken their environment gate. |
| B114 | Short-run Codex throughput varies materially with request size and provider latency. | The earlier ten-passage run achieved 2.255 validated passages/minute (266.061 seconds, two requests), while the repaired 80-passage run achieved 10.209/minute (470.18 seconds, 12 requests); a short burst does not establish sustained full-corpus throughput. | Keep the adaptive scheduler and circuit breaker; use the completed sustained 500-passage benchmark to report steady-state throughput before any broader run. |
| B115 | Local Ollama inference did not complete within the bounded timeout. | Health check succeeded at `http://127.0.0.1:11434` and confirmed `qwen3:4b`; the one-passage request timed out at 120 seconds and accepted no result. | Tune or profile the local runtime separately, retaining the health gate and evidence validation; do not treat health availability as extraction success. |

| B116 | The historical 500-passage Codex benchmark reported 45 generic `codex_exit_1` provider failures without retaining enough stderr metadata to identify the remote cause. | The earlier controller performed no retries or circuit breaking, so the report cannot distinguish whether those exits were transient provider, rate-limit, usage-limit, authentication, network, timeout, or subprocess failures after the fact. | Resolved in code: bounded sanitized diagnostics now retain exit/status, elapsed time, stderr hash/length, structured error codes, retry-after and failure class; shared circuit breaking, jittered retry, adaptive concurrency and deferred-task accounting are covered by focused tests. Record the final sustained 500-passage run here after the existing process exits. |
