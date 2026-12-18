# Artifact schemas

The JSON Schema files define the stable interchange contracts for canonical
passages, entities, mentions, accepted assertions, events, references and the
versioned ontology.  The runtime validators in `pipeline.py`,
`ontology_engine.py` and `task_exchange.py` perform semantic checks that JSON
Schema alone cannot express, including source-hash/span validation, endpoint
type constraints, review boundaries and candidate-only publication.

Schemas are intentionally permissive about extension fields so that provenance
and contextual qualifiers can grow without rewriting historical records.  The
required fields are not optional in accepted graph artifacts.
