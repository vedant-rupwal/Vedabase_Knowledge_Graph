# Extracted source archive and raw-page lifecycle

The source cache is now split into two layers:

1. `cache/<sha(url)>.json` retains URL, acquisition time, raw-page SHA-256,
   HTTP metadata, and the current storage location.
2. `data/source_archive/pages/<sha(url)>.json.gz` retains the extracted source
   record: canonical passage rows, exact passage text and text hashes, source
   URL, raw-page hash, parser version, navigation links and extracted blocks.

`data/source_archive/index.jsonl` and `manifest.json` provide stable lookup,
counts and an index hash. `source_archive.py verify` checks archive payload
hashes, section text hashes, source identity and correspondence with
`corpus/passages.jsonl`. It also reports raw-payload and extracted-payload
duplicate groups by content hash; URL provenance remains separate even when a
future acquisition contains identical bytes.

The archive is intentionally ignored by ordinary Git commits because it is
local, rights-controlled source material; `.gitkeep` preserves the directory
layout. Back it up through the project's local snapshot/backup policy rather
than redownloading the source.

After a successful archive verification, raw `.html`/`.html.gz` payloads may be
removed with the explicit guarded command:

```text
python storage_manager.py cleanup --execute --purge-source-html
```

The command never removes metadata, canonical passages, registry evidence,
graph assertions, review records or the extracted archive. It also requires a
passed graph-integrity gate and a passed source-archive verification. The
pipeline fetcher checks the raw cache first, then transparently renders a
parser-compatible local representation from the archive, so source validation
and deterministic re-ingestion do not redownload an acquired page.

Normal `pipeline.py build` now performs the same sequence automatically after
validated graph publication: it builds/reuses the archive, verifies it against
the corpus, and calls the guarded purge. A failed archive or cleanup gate is
recorded as deferred rather than deleting an unverified payload. Clean-build
comparison runs opt out so their source inputs are not mutated.

The archive is an extracted replay layer, not a byte-for-byte HTML copy. The
original raw-page hash is retained for provenance; exact HTML replay requires
choosing a separate raw-byte retention policy. Evidence validation uses the
canonical passage text and its `text_sha256`, which remain authoritative.
