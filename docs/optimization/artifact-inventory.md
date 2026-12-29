# Artifact inventory and ownership

The inventory distinguishes authoritative material from rebuildable data. A
file is not considered removable merely because another file has similar
content; the dependency and provenance role must be verified first.

| Area | Role | Retention | Removal rule |
|---|---|---|---|
| `corpus/passages.jsonl` | Canonical extracted source text | Permanent | Never remove without a verified replacement and rollback |
| `corpus/chroma_records.jsonl` | Read-only upstream import/provenance | Permanent while Chroma lineage is in scope | Migrate only with source-hash equivalence |
| `registry/` | Candidate, accepted, evidence, and review knowledge | Permanent for accepted/review data | Deduplicate only through stable IDs and evidence checks |
| `graph/` current files | Published accepted graph and candidate boundary | Permanent current generation | Replace atomically after validation |
| `graph/.previous/` | Rollback backups | One verified snapshot by default | Prune only after successful publication and validation |
| `graph/.staging/` | Temporary build generations | Until publish/failure cleanup | Remove only when stale and not active |
| `data/source_archive/` | Durable extracted source replay layer | Permanent local, rights-controlled | Verify archive/corpus/raw hashes before any raw-payload purge |
| `cache/*.html[.gz]` | Raw source acquisition cache | Temporary after archive verification | Remove only with `--purge-source-html`; retain metadata and archive |
| `cache/*.sqlite*` | Derived validation/index databases | Rebuildable, checkpointed | Remove only when a current report/replacement is verified; use the guarded `--remove-rebuildable-indexes` path where eligible |
| `cache/in_agent_semantic/` | Task/result/provenance ledger | Permanent until archival receipt exists | Archive only after reconciliation and hash verification |
| `data/ChatGPT/` | External reading payloads and manifests | Permanent or compressed archive | Never delete before immutable receipt/import verification |
| `reports/` | Audit and reproducibility evidence | Permanent for release history | Compact only with a manifest and preserved hashes |
| `.git/` | Version history | Permanent unless owner approves migration | Never rewrite history automatically |

The generated `reports/storage_audit.json` is the machine-readable inventory
for the current state. `storage_manager.py` is the only supported cleanup
entry point; it defaults to preview mode.
