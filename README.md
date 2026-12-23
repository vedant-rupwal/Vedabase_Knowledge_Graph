# Vedabase book graph pilot

This separate directory implements a local, rights-controlled slice of the project specified in the workspace's `goals.md`. The sibling `visvarupa/` repository is an architectural reference. The graph is independent of its website and an LLM.

Run from this directory after installing `requirements.txt`:

```powershell
$env:PYTHONIOENCODING='utf-8'
python pipeline.py inventory
python pipeline.py discover https://vedabase.io/en/library/bg/ https://vedabase.io/en/library/bg/2/ https://vedabase.io/en/library/ssr/
python pipeline.py ingest https://vedabase.io/en/library/bg/2/13/ https://vedabase.io/en/library/ssr/introduction/
python pipeline.py import-chroma --db-path 'C:\Users\vedan\Python\GooglePlugin\chroma_db\chroma.sqlite3'
python pipeline.py build
python pipeline.py validate
python pipeline.py coverage
python pipeline.py neighbors --node entity:vedabase:personality/krishna --limit 20
python pipeline.py traverse --node entity:vedabase:personality/krishna --depth 2 --limit 100
# Multiple predicates can be supplied for a focused cross-book path:
python pipeline.py traverse --node passage:chroma:josd:josd-chapter-2:purport:116 --depth 2 --predicate 'REFERS_TO,BELONGS_TO_WORK' --limit 50
python pipeline.py evidence --assertion assertion:...
python pipeline.py evaluation-seed --sample-size 100
python pipeline.py disambiguate-seeds
python pipeline.py semantic-relationships
python pipeline.py semantic-relationship-audit
python pipeline.py contextual-reclassify
python pipeline.py registry-reconcile
python pipeline.py deduplicate-evidence
python pipeline.py contextual-review --batch-size 50
python pipeline.py visvarupa-audit                         # read-only upstream reuse audit
python pipeline.py semantic-pilot --sample-size 200 --force
python pipeline.py semantic-evaluation --sample-size 100 --force
python pipeline.py semantic-relationships --force
python pipeline.py relationship-review --allow-provisional --max-promotions 20
python pipeline.py semantic-pilot --sample-size 100 --provider local-gpt2
python pipeline.py semantic-pilot --sample-size 100 --provider hybrid
python pipeline.py semantic-pilot --sample-size 100 --provider open-world-local
python pipeline.py groq-status
python pipeline.py groq-benchmark
python pipeline.py groq-replay                              # offline; zero API requests
python pipeline.py groq-semantic --sample-size 100 --batch-size 1  # permission-gated
python pipeline.py export-tasks --processing-limit 10              # metadata-only by default
python pipeline.py import-results --task-file cache/task_exchange/worker_results.jsonl
python pipeline.py hf-space-status
python pipeline.py hf-space-semantic --sample-size 100 --batch-size 1  # permission-gated
python hf_space_benchmark.py  # synthetic-only; requires a deployed Space
python pipeline.py build-incremental
python graph_outcomes.py
python pipeline.py validate
python pipeline.py build-clean-compare
python -m unittest discover -s tests -v
```

Seed-registry expansion is also staged and resumable:

```powershell
python pipeline.py registry-init
python pipeline.py registry-audit
python pipeline.py discover-seeds
python pipeline.py discover-seeds-incremental
python pipeline.py discover-seeds-incremental --merge-delta # merge a freshly scanned delta
python pipeline.py discover-seeds-incremental --merge-existing-delta
python pipeline.py discover-seeds-incremental --repair-legacy-merge-counts
python pipeline.py repair-registry
python pipeline.py validate-registry
python pipeline.py classify-seeds
python pipeline.py evaluate-seeds --sample-size 200
python pipeline.py promote-seeds                 # intentionally blocked by default
```

The alias and relationship stages are targeted and checkpointed:
`disambiguate-seeds` consumes the persisted unresolved mention cache and writes
contextual resolutions, abstentions, conflicts and unknown-entity artifacts;
`semantic-relationships` writes only pending-review candidates. `semantic-relationship-audit`
reconciles the historical excerpt triage to current candidate IDs and retrieves
complete local source passages without granting approval. `contextual-reclassify`
creates an evidence-bound review artifact for high-value candidate identities;
it does not merge or mutate the registry. The `open-world-local` pilot runs the
cached local model on at most 100 complete audit contexts and writes a separate
pending-only report. `registry-reconcile` records the current promotion snapshot
separately from the historical discovery snapshot. `deduplicate-evidence` creates SQLite-backed one-row-per-evidence-ID
views while retaining the raw ledger unchanged. `contextual-review` creates a
bounded evidence-linked review queue; its deterministic rules do not modify
classifications or promote entities. None of these stages performs global alias
substitution or promotes unsupported assertions.

The Viśvarūpa reuse audit is provenance-bound and read-only. It inventories
upstream pack licences and edge coverage, reconciles every upstream alias
entity against the local Vedabase candidate/evidence snapshot, and writes the
reuse matrix and ontology crosswalk under `reports/`. Upstream relationships
are counted for audit only; they are never imported as Vedabase assertions.

The open-world candidate files are `graph/candidates/open_world_relationships.jsonl`
and `graph/candidates/open_world_entities.jsonl`; contextual high-value type
groups are in `registry/contextual_reclassifications.jsonl`. Both are review-only
and preserve source spans, hashes, candidate IDs and ambiguity metadata.

See `registry/README.md` for the immutable-input, discovery, classification,
evidence and promotion lifecycle. The current registry snapshot is valid but
not fully reviewed: it has 116 accepted seeds, 23,550 normalized candidates and
7,139 unresolved/review-required records. The incremental discovery manifest
tracks all 77,701 passage IDs and exact content hashes; changed IDs are blocked
unless explicitly reviewed. Eight explicitly source-inspected seed approvals
and 35 current-snapshot relationship approvals are published provisionally;
`human_reviewed` remains
false, no unreviewed bulk promotion has been performed, and no upstream
relationships are imported.

`inventory.json` and `hierarchy.jsonl` are versioned metadata. `cache/`, `corpus/` and `graph/` are ignored because distribution scope has not been established. Raw HTML is cached, source sections retain their exact extracted Unicode text, and build outputs are deterministic from the fixed inventory and corpus. The manifest pins input hashes. Repeated ingestion uses cached HTML and replaces records by stable ID. Network acquisition checks robots, waits at least ten seconds between page requests, retries transient errors, and has timeouts. The page parser keeps verse sections distinct and uses page anchors for prose paragraph IDs.

The current ontology has `Work`, `Edition`, and `TextSection` nodes plus curated semantic entities. `PART_OF` goes from a text section to its edition; `BELONGS_TO_WORK` goes from a text section to its abstract work; `REFERS_TO` goes from a prose section to a work when an exact catalog title or explicit Chroma `source_ref` citation is present. Structured metadata citations use the `source_ref` field as their exact evidence locator; direct textual references use a content span. Semantic relationships and unresolved entity links remain separated for review.

This remains an incomplete graph. The current bounded acquisition has at least one passage for each of the 27 catalog works, but the queue still has pending pages and no work is marked fully processed. See `IMPLEMENTATION_TRACKER.md`, `progress.md`, and `blockers.md`.

The current published snapshot contains 77,871 entities and 157,652 accepted
assertions over 77,701 canonical passages. Accepted relationship classes are
structural (`PART_OF` and `BELONGS_TO_WORK`), bibliographic (`REFERS_TO`),
deterministic speaker attribution (`SPOKEN_BY`) and 35 machine-verified
provisional substantive semantic assertions. The strict relationship engine
retains 262 candidates, and the open-world correction layer adds 27 pending
endpoint relationships over 21 pending entity identities. Model-generated
rows remain candidate-only; the 35 deterministic provisional rows are not
scholarly approval.
The published graph retains 142 pending event candidates, while the bounded
pilot writes its 37 event nodes to
`graph/candidates/semantic_pilot_events.jsonl`. `reports/graph_baseline_current.json`
preserves the validated baseline; `reports/semantic_graph_outcomes.json`
summarizes predicate/method/evidence/review-status counts.

The local model comparisons are bounded and offline. A cached GPT-2 snapshot was
run over 100 strict relationship contexts (263.559 seconds) and 100 complete
excerpt-audit contexts (567.981 seconds); both produced zero structured outputs
and zero promotions. See `reports/local_model_semantic_pilot.json` and
`reports/open_world_local_model_pilot.json`. The review ledger is append-only and
snapshot-bound; `graph/review/accepted_relationships.jsonl` deduplicates
triplets while retaining supporting evidence. `reports/graph_clean_compare.json`
records clean/incremental equivalence for semantic, event, review and open-world
artifacts.
Both local execution timings are retained in
`reports/local_model_semantic_pilot_history.json`.

`python pipeline.py relationship-reconcile` compares the historical 29-edge
rollback snapshot with current candidate, evidence, ontology and review inputs.
It restores only rows that still pass every gate and records row-level reasons
in `reports/historical_relationship_reconciliation.json`. The current report
classifies all 29 as `supported_eligible`, and the incremental compiler
publishes them with current dependency fingerprints. It also verifies that an
unrelated passage addition does not invalidate any of the 29 approvals.

Groq integration is implemented in `groq_semantic.py` through the OpenAI-compatible
SDK. `groq-status` reports only credential presence/length and local quota state;
it never prints secrets. `groq-benchmark` records the supplied synthetic benchmark
and a separate 120B/20B development/held-out plan. `groq-replay` normalizes and
audits historical responses without making API calls. `groq-semantic` uses the
ontology-derived strict JSON Schema, raw-response cache plus persistent task
ledger, batch-size-one default, cumulative idempotent publication, bounded
retries, per-run quota accounting and exact evidence validation. Canonical text
transmission requires `--allow-remote-corpus`,
`GROQ_REMOTE_PROCESSING_AUTHORIZED=true`, and an explicit
`GROQ_ZERO_COST_CONFIRMED=true` with `GROQ_MAX_AUTHORIZED_USD=0`. Groq rows
remain pending candidates and cannot match the deterministic review ledger.

An owner-authorized ten-passage pilot was executed once from an authenticated
PowerShell session: one request, 5,658 tokens, 8 historical structured rows and
2 missing passage results. Offline reconciliation now combines those rows with
5 later v2 rows, preserving 13 raw relationship proposals and 13 candidate
rows (8 v1 + 5 v2); all remain pending review and no accepted assertion changed.

Portable cloud exchange is available without deploying a server:

```powershell
python pipeline.py export-tasks --processing-limit 10
# Add --allow-remote-corpus only after remote text processing is authorized.
python pipeline.py import-results --task-file cache/task_exchange/worker_results.jsonl
```

`task_exchange.py` binds each task to a passage hash, schema/prompt/ontology
versions and a stable ID. Imported worker results are rejected on hash,
evidence, version or ontology failures and remain candidate-only. The shared
`portable_worker.py` implementation and Kaggle/Colab notebook
`notebooks/portable_semantic_batch.ipynb` generate synthetic tasks first,
require per-task canonical authorization, enforce strict JSON Schema and exact
one-result-per-passage handling, keep failed/incomplete tasks retryable, and
bind checkpoints to manifest/model/batch/prompt/schema/ontology/generation
configuration. Qwen2.5-3B/7B Q4_K_M weights are downloaded only in the cloud
runtime; canonical text remains refused unless `ALLOW_REMOTE_CORPUS=true` and
the task manifest grants authorization.

`python pipeline.py portable-compiler-status` reports whether imported portable
relationship, entity and event rows are present and bound to the graph
manifest. The current exchange is empty (`ready_no_imported_rows`); no cloud
worker output is claimed.

`reports/current_semantic_snapshot.json` is the concise current-state report.

The Hugging Face CPU provider is integrated in `hf_space_semantic.py` and uses
the isolated Docker package under `hf-space/`. It is blocked until a private
zero-cost Space is eligible and configured; `reports/hf_space_eligibility.json`
records the account check and the non-billing 403 duplication result. The
adapter preserves the same evidence, cache, review and deterministic-fallback
boundaries as Groq.

The current evidence ledger contains 222,446 raw rows and 127,272 unique
evidence IDs after deduplication. Exact duplicate rows account for 95,162
records; 12 additional rows differ only by extraction method and are merged
with method provenance. No conflicting duplicate payloads or evidence-span
losses were found. The bounded contextual queue contains 50 candidates and 392
ledger-validated evidence rows, including the requested classifier-risk
families; every row remains review-only.

`reports/coverage.json` explicitly records zero strict-fully processed works,
fourteen navigation-closed works, 10,930 pending queue pages, and an
unknown total passage denominator
until deeper navigation and the ten missing catalog books are reconciled.

`semantic-evaluation` creates a deterministic source-linked evaluation intake.
Its provisional labels and exact evidence checks are useful for review
triage, but qualified precision/recall/F1 remain null until an independent
reviewer adjudicates the held-out records.

The semantic engine correction uses one shared ontology/evidence validator for
deterministic, Groq and Hugging Face candidates. Structural validity is kept
separate from semantic entailment; unresolved and invalid rows stay in review
artifacts. Hybrid mode is deterministic plus Groq, and historical GPT-2 reports
are retained only for audit. The stable passage-level evaluation artifact is
`reports/semantic_passage_evaluation_set.jsonl`; it is explicitly unqualified
until independent scholarly labels are supplied.

The bounded semantic-production track can be rerun without a remote provider:

```powershell
python pipeline.py semantic-production --entity-limit 50 --hypothesis-limit 50 --batch-size 25
```

It examines local evidence for corroborated Viśvarūpa entity candidates,
reviews upstream relationship edges as hypotheses, and reads bounded BG/SB/CC
passage batches through the existing deterministic extractor. The current run
examined 50 entities, evaluated 50 hypotheses and read 25 passages from each
of the three books, producing 55 relationship candidates and one new
`Virāḍrāja` entity surface. Outputs are in
`reports/semantic_production.json`, `registry/upstream_entity_reviews.jsonl`,
`graph/candidates/upstream_relationship_hypotheses.jsonl` and
`graph/candidates/semantic_production_relationships.jsonl`. Upstream edges,
machine-reviewed rows and direct-agent rows remain candidate-only; no accepted
graph assertion or seed registry record is changed by this command.

The supplied GooglePlugin ChromaDB is read in SQLite `mode=ro`; the adapter never calls `reindex.py`, writes to the source database, or regenerates embeddings. It writes an audit-preserving raw registry and normalized passages into this project's local-only `corpus/`, with reconciliation in `reports/chroma_import.json`. The source database is outside this repository and is not copied into it.
## Extracted source retention

Acquired Vedabase pages are converted into the durable extracted source
archive under `data/source_archive/`. It stores canonical sections, evidence
text hashes, source URLs, parser metadata and the original raw-page hash. After
`python source_archive.py verify` passes, raw HTML payloads may be removed with
the guarded `python storage_manager.py cleanup --execute --purge-source-html`
command. The fetcher can then run in local archive-only mode (`--archive-only`)
and replay acquired pages without another download. See
`docs/optimization/source-archive.md` for the retention boundary and exact
HTML-byte replay policy.

Normal `python pipeline.py build` now performs the archive build and verification
automatically after a validated graph publication, then invokes the same guarded
raw-payload purge. If a verification or cleanup gate fails, cleanup is deferred
and reported without invalidating the graph. `build-clean-compare` deliberately
skips this mutation so it can compare equivalent builds against unchanged source
inputs.

## Independent source-only acquisition

Source acquisition is available as an independent workflow. Run
`python source_acquisition.py acquire --max-pages 50 --persist-interval 10` to
fetch, parse, verify and transactionally retain source pages without running
entity discovery, semantic extraction or any graph build/validation. The
workflow updates the source queue, extracted archive and indexed store, removes
temporary HTML only after verification, and records a source checkpoint
separate from the last graph snapshot. See `docs/source-acquisition.md` and
`docs/source-store.md`.

Before a future commit or artifact migration, run the read-only repository
guard:

```powershell
python storage_manager.py repo-check
```

It reports tracked generated data, missing historical working-tree paths and
oversized tracked files without deleting data or rewriting Git history.

Exact generated graph/report copies can be reviewed with
`python storage_manager.py deduplicate` and physically deduplicated only with
the explicit `--execute` flag. The command preserves every logical path and
does not modify corpus or source archive files. It may hard-link only the two
exact byte-equivalent registry compatibility paths, two explicitly allowlisted
immutable recovery/result cache pairs, and the duplicate Batch 13 provenance
report pair; all other registry and cache files are excluded. The exact allowlist is recorded in
`storage_manager.py` and in the deduplication report.

Before moving or backing up generated artifacts, run
`python storage_manager.py restore-verify`. It checks the current graph,
retained rollback snapshot, extracted source replay, ChatGPT archive and
artifact catalog without downloading or modifying source data.
