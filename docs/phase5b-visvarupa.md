# Phase 5B — Viśvarūpa-guided semantic extraction

Phase 5B adapts reusable Viśvarūpa architecture to the frozen Vedabase
project without copying the source corpus, importing upstream assertions, or
publishing a graph. The local checkout audited for this phase is recorded in
`reports/phase5b_upstream_audit.json` (commit `a0a62dd2657f61f59b6e64c5d39ef5b5ccf6b1fd`).

## Reuse and attribution boundary

The adapter reuses the ideas and interfaces of Viśvarūpa's deterministic
matching, chapter-bounded in-agent queue, typed provenance, exact quote
grounding and G0–G10 validation gates. The existing
`visvarupa_reuse.py` audit remains the crosswalk for local entity/predicate
interpretation. Upstream aliases are candidate provenance only; upstream graph
edges, theological assertions and source passages are never imported.

Viśvarūpa code is MIT licensed. Its authored graph data is CC BY 4.0 where
declared, while each source text retains its own license and redistribution
flag. The adapter keeps this distinction and does not broaden it.

## Architecture

`phase5b_visvarupa.py` provides:

- `VisvarupaSQLiteAdapter`: read-only `mode=ro` access to the frozen
  `data/source_store/source_store.sqlite3`; it materializes target/context
  windows in memory only and records canonical IDs, hashes, section types,
  chapter keys, token counts, context/target roles, existing entity handles,
  concepts, speaker metadata and the local predicate vocabulary.
- `Phase5BConfig`: provider/model/schema/prompt/rule/ontology/context
  dependencies. Its fingerprint is included in every Phase 5B config, task and
  result, so changing a relevant dependency creates a new task identity.
- `phase5b_*` SQLite tables in the existing derived Phase 5 ledger. The source
  tables and accepted graph are not changed. Phase 5B results store one
  candidate payload; historical Phase 5 raw/normalized columns remain
  immutable for provenance and are not duplicated by new results.
- Transactional batches and tasks with owner/token leases. Completion checks
  task identity, owner, token, lease, passage ID and exact source hash before
  candidate persistence. A task is closed only after its result/evidence
  transaction succeeds.
- Exact evidence validation for all entities, relationships, events and
  teachings. Missing arrays, missing hashes, unsupported ontology types or
  predicates, invalid spans and quote mismatches remain rejected candidates.
- Exact historical reuse: a completed Phase 5 result is reusable only when its
  source hash and provider/model/schema/prompt fields match and its normalized
  evidence revalidates against the current source passage. Reuse stores a
  reference to the prior result rather than a second payload copy.

`Phase5SemanticEngine` now also fences its legacy result publication by the
claim owner and lease, requires exact provider source hashes, and runs its
self-test entirely in a temporary database. Three prior production invalidated
self-test rows are documented, not rewritten, in
`reports/phase5b_legacy_self_test_reconciliation.json`.

## Phase 6 contextual workqueue

Phase 6 uses the same ledger and source adapter for genuine contextual readings
without copying the frozen corpus or requiring a remote provider. The
`PHASE6_CONTEXT_CONFIG` fingerprint includes the local ontology, schema, prompt,
rule and chapter-window dependencies. `initialize-production` creates one
source-indexed task per canonical passage (retaining exact-text
deduplications), and compatible historical ChatGPT rows are reused only after
current source-hash and evidence checks. `prepare-pilot` and `prepare-expansion`
write bounded, leased packages with target text, chapter context, entity handles,
predicate vocabulary, task identity and recovery metadata.

Agent-authored results are imported only through `ingest-agent`:

```powershell
python phase5b_visvarupa.py reconcile-history
python phase5b_visvarupa.py initialize-production
python phase5b_visvarupa.py prepare-pilot --limit 100
python phase5b_visvarupa.py prepare-expansion --limit 500 --batch-size 10 --batch-prefix phase6_batch_500
python phase5b_visvarupa.py ingest-agent --package cache/semantic_phase5/phase6_batches/phase6_batch_500_001.json --results cache/semantic_phase5/phase6_agent_results/phase6_batch_500_001.jsonl
python phase5b_visvarupa.py pilot-report
python phase5b_visvarupa.py expansion-report --batch-prefix phase6_batch_500 --expected-passages 500
```

The importer validates required extraction arrays, task identity, current source
hash, ontology domains/ranges and every exact evidence span before persisting
candidate rows. Evidence is committed in the same transaction as the result;
only then is the lease closed. Failed tasks can be reopened and retried without
losing their audit row. `pilot-report` and `expansion-report` independently
reconcile manifests, result JSONL, evidence spans and task-ledger state rather
than trusting importer counters. Unsupported predicates are retained as
`unresolved_relationships` proposals instead of being coerced into the accepted
ontology. All Phase 6 outputs remain candidate-only; semantic precision/recall
requires an independently adjudicated set, and graph compilation/promotion is
not part of the bounded extraction workflow.

## Bounded verification

The representative benchmark uses 16 actual frozen passages: four each from
Bhagavad-gītā, Śrīmad-Bhāgavatam, Caitanya-caritāmṛta and prose. It runs
isolated and chapter-aware configurations in temporary ledgers.

The machine-readable results are in `reports/phase5b_benchmark.json`:

- both configurations produced 16/16 valid candidate results;
- exact evidence validity was 1.0 for both runs;
- isolated windows averaged 88.5 tokens and 0 context tokens;
- chapter-aware windows averaged 614.875 total / 526.375 context tokens;
- deterministic candidate occurrences were 67 (50 entities, 13
  relationships, 3 events, 1 teaching) in each bounded run;
- measured throughput was about 512.5 passages/minute isolated and 521.1
  chapter-aware on this Windows run, with 42.4–43.8 MB resident memory;
- no source text was transmitted and no graph compilation ran.

These are schema, ontology and exact-grounding measurements only. They are not
theological precision, recall or entailment claims; those remain pending an
independently adjudicated evaluation set.

The isolated lease/recovery test is in `reports/phase5b_self_test.json` and
verifies stale completion rejection, valid completion, expired-lease recovery,
missing-hash rejection and no production-ledger mutation. The Phase 5B gate is
`reports/phase5b_acceptance.json`.

## Usage

```powershell
python phase5b_visvarupa.py audit
python phase5b_visvarupa.py benchmark
python phase5b_visvarupa.py self-test
python phase5b_visvarupa.py reconcile-self-tests
python phase5b_visvarupa.py status
python phase5b_visvarupa.py acceptance
```

For a bounded, explicitly selected work batch, pass canonical passage IDs to
`prepare`; this does not fabricate readings:

```powershell
python phase5b_visvarupa.py prepare --batch-id batch:phase5b:example --ids <passage-id> ...
python phase5b_visvarupa.py process --batch-id batch:phase5b:example --limit 10
```

All generated semantic results remain candidate-only until the existing local
review lifecycle adjudicates them. Full-corpus extraction and graph
publication were intentionally not run.
