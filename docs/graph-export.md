# Local graph export

The validated graph snapshot is a set of JSONL files under `graph/`.  JSONL is
the canonical portable representation used by the compiler, validators and
local traversal commands.  `python export_graph.py` writes
`reports/graph_export_manifest.json`, recording the snapshot hashes, source
corpus and ontology fingerprints, rights policy, and every accepted/candidate
artifact hash.  It is a manifest-only operation: it never copies canonical
source text or sends data to a provider.

The export is usable without a database or model:

```powershell
python export_graph.py
python pipeline.py neighbors --node entity:vedabase:personality/krishna --limit 20
python pipeline.py evidence --assertion assertion:...
```

For an authorized local conversion, treat each JSONL row as an immutable record
and preserve its stable ID, predicate, qualifiers, evidence passage IDs and
provenance.  A simple RDF mapping uses entities as subjects/objects and typed
predicates as properties; an equivalent GraphML mapping uses entity nodes and
assertion edges with `assertion_id`, `evidence_ids`, `review_status` and
`provenance` edge attributes.  Candidate and review files must remain separate
from `assertions.jsonl`; conversion must not promote them.  Do not redistribute
the export until the edition and BBT permission scope in `config/source_policy.json`
has been confirmed.
