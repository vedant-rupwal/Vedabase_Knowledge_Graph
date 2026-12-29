# Safe migration plan

## Principles

Migration is additive and checkpointed. No authoritative corpus, accepted
graph, evidence, review decision, or ChatGPT reading is deleted as a side
effect of an optimization command. Every destructive-looking action must have
a dry-run report, a precondition check, a postcondition check, and a rollback
path.

## Batches

1. **Audit:** run `python storage_manager.py audit` and review
   `reports/storage_audit.json`.
2. **Source archive:** build and verify `data/source_archive/` from the
   canonical corpus and acquired cache. Keep URL/raw hashes, section text
   hashes and parser metadata. After verification, raw HTML/gzip payloads may
   be removed with `--purge-source-html`; the archive-only fetcher replays
   acquired sections without a network request.
3. **Snapshots:** after a validated publication, keep one rollback snapshot.
   Never prune the current generation or an active staging generation.
4. **Staging:** report stale directories first. Remove only with
   `--remove-staging` after the age and active-process checks pass.
5. **Indexes:** create or refresh derived SQLite indexes from stable JSONL
   hashes. Do not replace canonical JSONL until a clean rebuild and equality
   report pass.
6. **ChatGPT batches:** issue immutable receipts, then archive raw payloads
   losslessly. Remove only redundant working copies after reconciliation. The
   current receipt pass covers 38 reconciled batches; archive compression and
   working-copy cleanup remain separate guarded steps.
7. **Repository:** update ignore rules for newly generated artifacts, but do
   not rewrite Git history or remove already published data without approval.

## Rollback

Compressed source pages restore byte-for-byte through gzip decompression. Graph
publication keeps one verified rollback snapshot. Each migration report records
input hashes, output hashes, file counts, and reclaimed bytes. If any
postcondition fails, stop cleanup and restore from the last receipt/snapshot.

Before an artifact migration or backup handoff, run
`python storage_manager.py restore-verify`. A passing report confirms that the
current graph, retained rollback snapshot, extracted source replay and ChatGPT
archive can all be read locally without another network request.
