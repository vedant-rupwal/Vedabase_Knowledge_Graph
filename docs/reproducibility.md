# Reproducible local build

Run commands from the repository root with Python dependencies installed from
`requirements.txt`.

```powershell
$env:PYTHONIOENCODING = 'utf-8'
python pipeline.py inventory
python pipeline.py crawl --max-pages 100 --persist-interval 20
python reconcile_inventory.py
python pipeline.py discover-seeds-incremental
python pipeline.py discover-seeds-incremental --merge-existing-delta
python pipeline.py classify-seeds
python pipeline.py validate-registry
python pipeline.py build-incremental
python pipeline.py validate
python pipeline.py coverage
python goals_compliance_audit.py
```

The crawl queue and `.crawl_delta.jsonl` are restart-safe. A process may be
interrupted between page fetch and snapshot compaction; the next crawl replays
the append-only delta before selecting new work. The queue, passage hashes,
ontology fingerprint, extraction cache and graph manifest bind each output to
its inputs.

For a fixed corpus and fixed cached extraction artifacts, compilation is
deterministic. Fresh stochastic provider calls are not claimed to be bitwise
reproducible; provider ID, model, prompt, schema, ontology, source hash and
task IDs are persisted with candidate results. Use `reports/graph_clean_compare.json`
and `reports/goals_compliance_audit.json` as release gates.

The final graph can be inspected without an LLM:

```powershell
python pipeline.py neighbors --node entity:vedabase:personality/krishna --limit 20
python pipeline.py traverse --node entity:vedabase:personality/krishna --depth 2 --limit 100
python pipeline.py evidence --assertion assertion:...
```
