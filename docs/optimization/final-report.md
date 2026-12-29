# Storage optimization final report

## Current verified state - 2026-12-19

The latest bounded CC/SB acquisition and single graph publication are fully
reconciled. The source archive contains 3,598 pages and 70,227 extracted
sections with zero verification failures. Graph snapshot
`build-640f6a02ccd2db79` contains 127,874 passages, 128,044 entities and
260,435 assertions; graph validation passed with zero failures. The source
queue has 3,597 completed, 22,628 pending and 0 failed pages.

After the archive and graph gates passed, the 40 newly acquired raw HTML files
were removed, reclaiming 3,422,462 bytes. Current raw `.html`/`.html.gz` counts
are zero. The retained content-addressed JSON.GZ archive, metadata, raw-page
hashes, URLs and parser provenance provide source verification and archive-only
replay without another download. This is an extracted replay layer rather than
an exact-byte copy of the original HTML.

The normal `pipeline.py build` lifecycle now performs this archive build and
verification automatically after a validated graph publication, then invokes
the existing guarded purge. Cleanup failures are recorded as deferred and do
not invalidate the graph; clean-build equivalence runs leave source inputs
unchanged.

The current storage audit reports the latest post-publication file and byte
counts in `reports/storage_audit.json`. The publication cleanup details (40
payloads and 3,422,462 reclaimed bytes) are retained in
`reports/graph_validation.json`; the current `reports/storage_cleanup.json`
receipt confirms that no additional raw payloads remain. The artifact catalog contains 7,958
artifacts and 27 dependencies; catalog verification and restoration verification
both pass with zero missing or changed artifacts. No candidate semantic output
was promoted. The project remains incomplete pending source-coverage closure
and qualified semantic review.

This document remains an in-progress report. The initiative began with a
read-only baseline on 2026-12-18; the current storage state below reflects the
verified archive/lifecycle batch.

The initial audit measured 7.22 GiB in the working tree and 2.80 GiB of Git
objects. It found exact duplicate file groups, an abandoned graph staging
directory, repeated graph rollback artifacts and 3,008 raw source page caches.
The earlier audit measured approximately 7,299 non-Git files and 3.359 GiB of
logical path bytes; the inode-based physical estimate is approximately 3.176
GiB after scoped hard-link deduplication (latest values are recorded in
`reports/storage_audit.json`). No
canonical corpus, registry, graph, evidence or review record was deleted.

The implementation includes a policy-driven storage manager, a verified
extracted source archive (`data/source_archive/`), archive-only fetch replay,
guarded raw HTML removal, snapshot/staging retention, immutable ChatGPT batch
receipts and a persistent SQLite artifact/dependency catalog. The earlier
milestone values in this paragraph are retained as historical evidence; the
current values are in the verified-state section above.

The ChatGPT archive contains 38 deterministic batch bundles (76 compressed
manifest/reading files) with zero source-hash, row-count or receipt-reference
failures. The 76 redundant working manifest/reading copies were then removed,
reclaiming 121,863,294 bytes; the receipt builder now reconstructs reports from
the archive when those working files are absent.

Validator timing and resource telemetry are recorded in the graph report. The
latest publication reused 15 byte-identical artifacts and hard-linked all 23
rollback files. Its validation checked 126,401 passages and 257,485 assertions
with zero failures; peak build RSS was 3,315.77 MB.

The overall project remains incomplete: the refreshed goals audit has 7
complete and 3 incomplete gates (strict catalog/denominator closure, qualified
semantic evaluation and the final definition-of-done gate). Exact original
HTML-byte replay is not retained; the archive is an extracted replay layer and
its raw-page hash is preserved for provenance.

The live inventory metadata has also been reconciled with the acquisition
queue: 25 works are imported with complete-candidate local coverage, two are
partial and still pending (`sb` and `cc`), and two catalog entries are
explicitly unavailable locally (`transcripts` and `letters`). This is a status
correction only; it does not claim full catalog completion or alter source
content.

Before hard-link deduplication, the refreshed content-hash audit found 18
duplicate file groups across 46 logical paths, with 197,873,451 bytes of
logical duplication. A guarded graph/report/registry/derived-cache-compatible
hard-link pass covered 17 groups and reclaimed 197,873,021 physical bytes without removing any
logical path or changing content. This includes the exact compatibility pair
`registry/candidates.jsonl` and `registry/normalized_candidates.jsonl`; the
registry writer relinks that pair automatically after matching atomic writes.
Two explicitly allowlisted immutable recovery/result cache pairs and the
duplicate Batch 13 provenance report pair are also covered, and future atomic
writes detach safely. The remaining zero-byte duplicate group has no physical
deduplication potential. The latest audit
is approximately 3.607 billion logical bytes and 3.411 billion estimated
physical bytes (3.359 GiB and 3.176 GiB respectively; exact values are in
`reports/storage_audit.json`).

The normalized SQLite migration candidate was also evaluated rather than
retained blindly. It passed exact row-digest and foreign-key parity for
125,761 passages, 125,931 entities, 256,205 assertions, 130,444 evidence
records, 256,205 provenance rows and 337,854 mentions. The candidate occupied
1,048,518,656 bytes, took 173.354 seconds to build and 77.239 seconds to
verify, and was removed through guarded cleanup because it increased storage
without a measured runtime advantage. See `reports/normalized_store.json` and
`reports/normalized_store_verification.json`; `normalized_store.py` can
reproduce it when a future migration has a clear benefit.

The retention workflow is intentionally two-layered. Acquisition metadata and
the verified extracted archive are retained as the durable local source layer;
raw HTML is removable only after archive verification and raw-hash checks. A
later parser or validator can load the archive by URL, render a parser-
compatible local representation, and validate exact canonical evidence hashes
without downloading the page again. This is reproducible extracted replay,
not a claim that the original HTML bytes are still available.

The source-aware overlap policy now classifies 4,226 exact-text groups without
destructive merging. Sixteen same-source/same-locator groups produce 25
deterministic passage aliases used by incremental extraction; all other groups
remain provenance-visible. This prevents duplicate rescans where identity is
provably equivalent without collapsing distinct scriptural locations or source
representations.

Repository migration is now reviewable without mutation: the read-only guard
and `reports/repository_migration_manifest.jsonl` cover all 7,463 tracked paths,
including Git blob IDs, working-tree presence, roles and sizes. The manifest
confirms 7,328 generated/local tracked paths and 3,848 missing working-tree
copies (2,957,881,881 present generated bytes); an owner-approved history migration is still required before those Git
objects can be addressed.
