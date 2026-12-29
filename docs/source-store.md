# Indexed source store

The repository evaluated the existing JSONL corpus and compressed extracted
archive before adding a source-only retrieval layer. The archive is excellent
for provenance and page replay, but it is not transactional and has no
full-text index. `data/source_store/source_store.sqlite3` therefore provides a
compact indexed source view rather than another semantic database.

Its tables retain pages, canonical passages, unique text records, meaningful
blocks, navigation links and quarantine records. `texts` is keyed by
`text_sha256`, so duplicate text is stored once while every passage ID and
source location remains distinct. FTS5 indexes the unique text records. The
store is rebuildable from `corpus/passages.jsonl`, `hierarchy.jsonl` and the
verified source archive, and source-page commits use SQLite transactions.

Current measured baseline:

| Measure | Value |
|---|---:|
| Pages indexed | 15,834 |
| Canonical passages | 128,486 |
| Unique text records | 123,946 |
| Meaningful non-passage blocks | 755 |
| Navigation links | 82,746 |
| Store size | approximately 375 MB |
| Full verification | passed; 0 failures |
| Initial rebuild | 111.5 seconds |

The store preserves Chroma-derived and directly acquired rows separately by
their original passage IDs and metadata. Updating a directly acquired page
replaces only its prior direct rows; it never deletes upstream Chroma-derived
rows sharing the same URL.
