# Published generated data

The large generated cache, registry, corpus, graph, source-store and report tree is
preserved in `published_bundles/generated-data.tar.gz.part000` through `part010`.
The parts are below GitHub's per-file limit. Their SHA-256 and source byte count are
recorded in `PUBLISH_DATA_MANIFEST.json`; the prior file-level inventory is retained
as `PUBLISH_DATA_MANIFEST.v3.json`.

Restore the original paths with:

```powershell
python restore_published_bundle.py
```

The restore script verifies the concatenated archive hash before extraction.
