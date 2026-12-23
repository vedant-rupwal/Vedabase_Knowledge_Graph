# Source-only acquisition

`source_acquisition.py` is the independent acquisition workflow. It stops at
validated source storage and does not call entity discovery, registry
expansion, semantic extraction, LLM providers, embedding generation, graph
compilation, graph validation, graph publication, snapshot generation or
ChatGPT task preparation.

Run a bounded resumable batch with:

```powershell
python source_acquisition.py acquire --max-pages 50 --persist-interval 10
python source_acquisition.py status
```

Each page is fetched under the existing robots and delay policy, parsed into
meaningful sections and navigation links, written to the content-addressed
archive, committed to the transactional indexed source store, read back and
verified, and only then has its temporary HTML payload removed and queue item
marked `completed`. Parse failures are retried; after three attempts the raw
payload is compressed into `data/source_quarantine/` and the queue item is
marked `quarantined`.

The source checkpoint is independent of the last graph checkpoint:

- `reports/source_acquisition_checkpoint.json`
- `corpus/source_checkpoint.json`
- `discovery_queue.json`
- `data/source_archive/`
- `data/source_store/source_store.sqlite3`

`graph/publication.json` is recorded before and after each run as a guard. A
source-only run must report identical graph snapshot IDs and an empty
`graph_operations`/`semantic_operations` list. It does not rebuild the graph
when the source corpus grows.

The source store preserves canonical passage IDs, all source provenance,
section types/order, raw and extracted hashes, page hierarchy and links. Text
is stored once by content hash while distinct passage IDs remain separate. It
supports indexed lookup and SQLite FTS5 search:

```powershell
python source_store.py stats
python source_store.py verify
python source_store.py search "Krishna consciousness" --limit 20
python source_store.py lookup --book sb --section-type purport --limit 20
python source_store.py export --output corpus/source_store_export.jsonl
```

The source archive remains the page-level replay layer. The SQLite store is
the transactional/indexed source view; the JSONL corpus remains the streaming
compatibility export used by existing downstream components. Neither layer
contains semantic assertions. Original HTML bytes are temporary; the original
raw-page hash is retained, while archive replay is parser-compatible extracted
content rather than byte-for-byte HTML reconstruction.
