# Architecture and trust boundaries

The local graph is built in independent stages:

1. `pipeline.py` inventories Vedabase, crawls authorized book pages, parses
   canonical source sections and maintains restart-safe queue checkpoints.
2. `chroma_adapter.py` imports the existing Chroma-derived corpus read-only;
   its records remain provenance-labelled and are not silently treated as a
   complete official export.
3. `registry_expansion.py` and `incremental_seed_discovery.py` extract
   deterministic aliases and source-backed candidate entities. Candidates,
   unresolved identities and accepted seeds are separate registries.
4. `semantic_relationships.py`, `semantic_production.py`,
   `in_agent_semantic_production.py` and the provider adapters produce
   candidate-only contextual assertions, events and teachings.
5. `pipeline.py build-incremental` compiles accepted graph artifacts and
   `pipeline.py validate` applies ontology, endpoint, evidence and hash gates.

The authoritative graph is local JSONL. `graph/assertions.jsonl` is the
accepted layer; `graph/candidates/` and `graph/review/` cannot silently enter
it. `corpus/passages.jsonl` is canonical source text and is not sent to a
remote model unless the explicit provider and rights gates are satisfied.
`config/source_policy.json` records that boundary.

The current repository may contain a newer acquisition checkpoint than the
last published graph snapshot. `reports/goals_compliance_audit.json` compares
those hashes and must be reviewed before a new compilation is called valid.
