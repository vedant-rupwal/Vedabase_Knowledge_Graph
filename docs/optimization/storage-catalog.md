# Persistent storage catalog

## Current catalog checkpoint - 2026-12-19

`cache/storage_catalog.sqlite3` currently indexes 8,230 stable artifacts and
30 dependencies. `storage_catalog.py verify` passes with zero changed or
missing artifacts; the source-only checkpoint intentionally leaves the graph
validation view stale until a later graph-stage rebuild.
The catalog indexes the retained extracted source archive, source store and
metadata; raw HTML files are not required for source replay.

The source-only workflow also indexes `data/source_store/source_store.sqlite3`
as an authoritative extracted-source artifact and records its corpus/archive
dependencies. The graph-validation SQLite view may be reported as `stale` after
a source-only checkpoint because it intentionally is not rebuilt during source
acquisition; this does not invalidate the source store or trigger graph work.

Normal graph publication now creates or reuses and verifies those extracted
source records before the guarded raw-payload purge. The catalog therefore
tracks the retained source layer rather than relying on disposable HTML files.

`storage_catalog.py` builds `cache/storage_catalog.sqlite3`, a derived
metadata index over the working tree. It records each artifact's relative path,
lifecycle role, authoritative/derived flag, size, mtime and (for the
authoritative roots on the initial build) SHA-256. It also records explicit
dependencies between the corpus, source archive, registry, ontology, graph
publication and verification reports.

The JSONL corpus, registry, graph, source archive and indexed source store remain
authoritative; the
SQLite catalog is disposable and can be rebuilt atomically. A second command
checks stat identities and stored hashes without reading every JSONL record:

```text
python storage_catalog.py build --hash-mode authoritative
python storage_catalog.py verify
```

The current catalog contains 8,230 stable artifacts and 30 dependency edges,
including the existing SQLite passage-validation view and ChatGPT archive. The initial build
hashed the authoritative artifacts; repeat builds reuse unchanged identities.
Verification checks the indexed passage SQLite view against the authoritative
corpus hash and currently passes with zero changed, missing or hash-mismatched
artifacts. This index is the basis for future dependency-aware report refresh
and cleanup; it does not silently delete or rewrite any source or graph record.
