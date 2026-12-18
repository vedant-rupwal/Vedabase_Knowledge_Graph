# Seed-registry lifecycle

The registry is a staged, evidence-preserving input to graph compilation. It is
not an assertion that every discovered string is a distinct Vaiṣṇava entity.

## Inputs

- `accepted.jsonl` is the curated/accepted seed input used by the current graph.
- `upstream_candidates.jsonl` is an immutable import of reusable Viśvarūpa
  aliases and provenance. Upstream relationships and theological assertions are
  never imported.
- The canonical source of corpus evidence is `../corpus/passages.jsonl`.

Discovery reads `accepted.jsonl` and `upstream_candidates.jsonl` only. It does
not feed mutable discovery output back into the matcher.

## Staged outputs

- `raw_discovery.jsonl`: bounded source discoveries with exact passage spans.
- `candidates.jsonl`: normalized semantic candidates, with aliases and source
  evidence. `normalized_candidates.jsonl` is a byte-equivalent published
  snapshot for downstream consumers.
- `classified_candidates.jsonl`: deterministic type, evidence and identity
  review fields.
- `semantic_candidates.jsonl`: non-lexical candidates.
- `lexical_terms.jsonl`: ordinary vocabulary retained for lookup but excluded
  from semantic entity promotion.
- `rejected.jsonl`: deterministic malformed/generic rejections.
- `unresolved.jsonl`: identity, evidence, classification and other review
  cases that are not accepted.
- `promotion_approvals.jsonl`: explicit snapshot-bound provisional approvals
  for a bounded batch. These are operator decisions, not scholarly approval.
- `promotion_decisions.jsonl`: append-only batch decisions, including blocked
  or provisional runs.
- `evidence.jsonl`: exact source-span evidence rows with source hash and URL.
- `evidence_deduplicated.jsonl`: one canonical row per evidence ID, with all
  extraction methods retained in `extraction_methods`/`method_provenance`.
- `evidence_normalized.jsonl`: the deduplicated view restricted to candidates
  and accepted seeds for routine validation and promotion.
- `evidence_raw_only.jsonl`: deduplicated evidence whose candidate is not in
  the current candidate/accepted registries; retained for discovery audit.
- `evidence_conflicts.jsonl`: distinct duplicate payloads requiring review.
- `contextual_candidate_reviews.jsonl`: bounded, review-only contextual
  classifications and exact evidence for high-value candidates.
- `discovery_passage_manifest.jsonl`: exact passage ID/content-hash manifest
  used by the incremental discovery track.
- `incremental_candidates.jsonl`, `incremental_pending.jsonl` and
  `raw_discovery_incremental.jsonl`: candidate-only delta artifacts from the
  latest bounded scan.
- `incremental_discovery_checkpoint.json`: resumable delta checkpoint; changed
  existing IDs are blocked unless explicitly enabled.
- `incremental_merge_count_repair.json`: idempotent record of the one-time
  repair for the pre-idempotency merge count defect.
- `upstream_reconciliation.jsonl`: one provenance-bound row per Viśvarūpa
  alias-registry entity. It records the upstream pack/id/licence, local
  candidate mapping, exact-evidence counts, ambiguity and review state. It is
  not a graph assertion file.
- `reports/visvarupa_reuse_checkpoint.json`: input/output hashes for the
  read-only upstream audit, including an explicit no-modification and
  no-promotion state.

`manifest.json` records paths, counts, hashes, schema version, input/output
roles and checkpoint state. `discovery_checkpoint.json` records corpus,
accepted-seed, immutable-upstream, ontology, implementation, normalization and
classification fingerprints plus the candidate output hash.

## Commands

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
python pipeline.py promote-seeds                 # blocked by default
python pipeline.py disambiguate-seeds
python pipeline.py semantic-relationships
python pipeline.py registry-reconcile
python pipeline.py deduplicate-evidence
python pipeline.py contextual-review --batch-size 50
python pipeline.py visvarupa-audit
```

Promotion is intentionally blocked until a reviewed or explicitly authorized
provisional decision is available. A provisional run, if authorized, must be
bounded with `--max-promotions`, validated first, and remains marked
`auto_promoted_pending_review`; it never imports upstream graph assertions.

All evidence quotes are regenerated from persisted spans and checked against
the canonical passage hash. Chapter-title metadata is not used as a text-span
fallback when the title is absent from passage content.

## Current snapshot

The validated registry has 116 accepted seeds, 3,122 immutable upstream
candidates, 53,822 historical raw discoveries, 23,550 normalized candidates,
7,787 semantic candidates, 15,763 lexical terms, 122 rejected candidates and
7,139 unresolved/review-required records. The latest incremental delta selected
19,349 direct-acquisition passages and retained 15,606 valid exact evidence
rows. Eight accepted additions are bounded, snapshot-bound provisional
approvals; they have not received scholarly review.

Alias disambiguation and relationship extraction are separate downstream
artifacts. The current cache lineage contains 3,052 ambiguous alias mentions
(1,301 resolved and 1,751 abstentions) and 207 strict relationship candidates.
The promoted-entity filter contains 9 relationship candidates, all pending
review. Neither aliases nor relationships are silently merged into the accepted
graph without source-backed review.

## Viśvarūpa reuse audit

`python pipeline.py visvarupa-audit` regenerates the read-only upstream audit
artifacts in `reports/`. The current audit examines 3,425 upstream alias
entities and keeps 1,003 new corroborated candidates, 47 accepted-alias
overlaps, 1,895 unsupported identities and 480 ambiguous identities separate.
The adapter inventories 173,774 upstream edge rows but imports none of them;
upstream relationships remain hypotheses/reference metadata until local
Vedabase evidence, ontology validation and review exist. Source-specific
licences and `redistribute` flags are retained from each upstream manifest.

Evidence deduplication is checkpointed in `evidence_dedup_checkpoint.json` and
uses `cache/evidence_dedup.sqlite3` with `evidence_id` as a primary key. The
current raw ledger has 222,446 rows, 127,272 unique IDs, 95,162 exact duplicate
rows, 12 method-only variants, zero conflicts and zero distinct-span loss.
