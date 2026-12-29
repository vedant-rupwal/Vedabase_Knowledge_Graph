# Retention policy

The default policy is stored in `config/storage_policy.json`.

- Keep the current published graph and one verified rollback snapshot.
- Remove older rollback snapshots only after a new graph passes hard
  validation and publication is atomic.
- Treat staging directories older than 24 hours as cleanup candidates, never as
  automatically removable data. Explicit `--remove-staging` is required.
- Build and verify the extracted source archive before removing raw source
  payloads. Keep the metadata JSON, URL, acquisition timestamp, parser/source
  hashes and canonical sections. Raw HTML/gzip removal requires the explicit
  `--purge-source-html` command and a passed archive-integrity gate.
- Keep canonical corpus, accepted/review registries, evidence, task ledgers,
  and ChatGPT batch receipts. Do not purge them as cache data.
- Keep derived SQLite indexes only while their source fingerprint matches; a
  replacement must be built and verified before disposal of the old index.
- Never rewrite Git history automatically.

Use `python storage_manager.py cleanup` for a preview. Use `--execute` only
after reviewing the generated report and confirming the integrity gate.

The read-only restoration gate is:

```text
python storage_manager.py restore-verify
```

It verifies the extracted source archive and local archive replay, the current
graph integrity gate, the retained rollback snapshot, the compressed ChatGPT
bundles/receipts, and the disposable artifact catalog without downloading or
mutating source or graph data. The report is written to
`reports/storage_restoration_verification.json`.
