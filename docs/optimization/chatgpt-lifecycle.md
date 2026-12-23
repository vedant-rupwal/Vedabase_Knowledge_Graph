# ChatGPT batch lifecycle receipts

`chatgpt_lifecycle.py build` reads existing ChatGPT manifests/readings and the
authoritative result/task ledgers, then appends immutable receipt records to
`cache/task_exchange/chatgpt_lifecycle_receipts.jsonl`. A receipt binds the
manifest and readings SHA-256, task identity set, source-hash consistency,
candidate-only state, source report hash and current ledger completion state.

It never rewrites readings, candidates or task results and never promotes model
output. Re-running the command does not append a duplicate receipt. The first
reconciliation recorded 38 batch pairs, 18,777 manifest rows, 18,777 readings,
18,777 valid-completed result rows and 18,777 task-ledger completions; every
receipt is `RECONCILED` and candidate-only.

`chatgpt_lifecycle.py archive` creates deterministic gzip archives for the 38
reconciled manifest/reading pairs under `data/ChatGPT/archive/`. The archive
index preserves source and compressed hashes and row counts. Verification checks
all 76 bundles and currently passes with zero failures. After verification, the
76 redundant working manifest/reading files were removed with the explicit
`--execute --clean-working` request, reclaiming 121,863,294 bytes. The receipt
builder now reconstructs its 38-batch report directly from the compressed
archive, so deleted working directories are not a lifecycle dependency.
