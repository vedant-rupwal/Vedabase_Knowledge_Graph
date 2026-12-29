# Phase 5 scalable semantic extraction architecture

## Scope and authority

Phase 5 consumes passages directly from the frozen authoritative source
database, `data/source_store/source_store.sqlite3`. The source archive,
canonical source export, and `corpus/source_checkpoint.json` remain unchanged.
The Phase 5 ledger is derived state at
`cache/semantic_phase5/semantic_phase5.sqlite3`; it can be discarded and
rebuilt from the source checkpoint without redownloading or modifying source
records.

The published graph is intentionally not rebuilt in this phase. Existing
ChatGPT, Groq, in-agent, review and graph artifacts remain in their original
locations and are imported into the ledger as candidate-only external records.

## Session architecture

`phase5_semantic_engine.py` initializes the source fingerprint, ontology,
accepted registry, Aho–Corasick alias matcher and deterministic contextual
provider once per `Phase5SemanticEngine` session. It then exposes:

- `source_inputs`: one indexed row per canonical passage, with source hash,
  context fingerprint, duplicate inventory group and safe extraction-input key.
- `tasks`: transactional, leased, idempotent work items. Exact text plus equal
  relevant context is represented by one canonical extraction input; distinct
  provenance passages retain deduplicated task rows.
- `results`: raw and normalized candidate-only extraction results with status,
  validation timing and failure reasons.
- `entities`, `relationships`, `events` and review-only `teachings` are emitted
  as separate extraction arrays. Teaching clauses preserve exact evidence but
  never infer a teacher, student or doctrinal truth.
- `evidence` and `result_evidence`: unique evidence payloads referenced by
  result components. Evidence identity includes passage ID, source hash, span
  and exact quote, so distinct provenance locations are never collapsed.
- `external_results`: immutable copies of historical provider rows with source
  link and candidate-only validation state.

Claims use SQLite transactions and lease expiration. A task is marked complete
only in the same transaction that persists its result and evidence. Invalid or
failed results remain in the ledger and are never silently promoted. Repeated
execution sees the completed result and reuses it; expired claims return to the
pending queue. Result publication is lease-fenced by the claimed owner and
lease time. External/provider rows require both an exact canonical passage ID
and an exact source hash; a missing hash is a source-link failure. The
self-test runs in a temporary ledger and never creates production invalidation
rows.

## Commands

```text
python phase5_acceptance.py audit
python phase5_semantic_engine.py initialize
python phase5_semantic_engine.py reconcile
python phase5_semantic_engine.py benchmark
python phase5_semantic_engine.py process --batch-size 100 --rate-limit-per-minute 0
python phase5_semantic_engine.py self-test
python phase5_semantic_engine.py status
python phase5_semantic_engine.py acceptance
python phase5_semantic_engine.py retry-failed --limit 100
```

`benchmark` is deliberately bounded. It processes three disjoint batches of
100, 500 and 1,000 canonical extraction inputs and does not compile the graph
or transmit source text. `self-test` exercises transaction rollback,
interruption/lease recovery, repeated-task reuse, invalid-result handling,
exact evidence validation and schema-change rejection.

`--rate-limit-per-minute` applies a configurable per-passage extraction throttle
and is persisted in benchmark telemetry. `retry-failed` requeues only tasks
whose result transaction failed; invalidated records and their evidence remain
unchanged. `acceptance` writes the machine-readable architecture gate at
`reports/phase5_architecture_acceptance.json` without extracting new passages.

## Current gate and benchmark evidence

The Phase 4 gate passed in `reports/phase5_phase4_acceptance.json`:

- restoration replay, ordered reconstruction parity for all 218,625 passages,
  cache metadata exceptions, semantic artifact integrity, catalog integrity;
- ChatGPT batches 6–43: 18,777 distinct readings, zero missing passages, source
  hash mismatches, duplicate task IDs or candidate-only violations;
- 106,881 historical external records reconciled to current source IDs/hashes.

The deterministic architecture benchmark is in
`reports/phase5_architecture_benchmark.json`. Current runs measured 2,283,
2,244 and 2,256 passages/minute for the 100/500/1,000 batches, 41.86–48.18 MB
resident memory, 0 model tokens and $0 estimated inference cost. All measured
candidate evidence passed exact local validation. Qualified theological
precision/recall remain `null` until independently adjudicated labels exist.
The latest refresh after adding the review-only teaching array measured
2,283/2,244/2,256 passages per minute and 41.86-48.18 MB resident memory;
the machine-readable report is authoritative for the complete telemetry.
Repeated execution reused 100 completed tasks without re-extraction. The
observed deterministic throughput extrapolates to approximately 2.02 hours for
218,450 unique extraction inputs; this is an architecture estimate, not a
claim that full-corpus extraction has run.

The engine is ready for provider-specific full-corpus processing only after a
separate semantic-quality gate selects the provider/configuration. No full
corpus extraction or graph compilation was performed by this phase.

The final architecture gate is recorded as `passed` in
`reports/phase5_architecture_acceptance.json`. It includes the Phase 4 entry
checks, source fingerprint, 100/500/1,000 benchmark coverage, historical
reconciliation, recovery/idempotence tests, candidate-only boundary, rate-limit
control and the explicit no-compilation/no-transmission safeguards. Qualified
theological precision and recall remain intentionally unqualified pending
independent adjudication.
