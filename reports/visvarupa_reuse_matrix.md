# Viśvarūpa reuse matrix

Generated from the local read-only audit. Upstream files are not modified.

| Component | Decision | Source/functions | Target treatment |
|---|---|---|---|
| Deterministic transliteration and matching | **adapt-modify** | `visvarupa/pipeline/visvarupa/translit.py`; `readable_fold`, `slugify`, `match_key`, `sa_norm`, `english_variants` | upstream_match_key is used for spelling comparison in reconciliation; identity collisions remain ambiguous |
| Source parser, spine and deterministic hub tagging | **adapt** | `visvarupa/pipeline/visvarupa/newtext.py`; `parse_source`, `parse_text`, `build_spine`, `speaker_name`, `tag_hubs`, `speaker_turns` | parser and speaker heuristics are a reference for future Vedabase source adapters; existing canonical corpus is not reacquired |
| Inflection-aware alias matcher and discourse segments | **adapt-modify** | `visvarupa/pipeline/visvarupa/itihasa/tag.py`; `inflect`, `Matcher`, `english_index`, `build_segments`, `_refine_addressees` | local MultiPatternMatcher/Aho–Corasick and speaker/addressee candidate lifecycle; no pack-handle imports |
| Bounded in-agent extraction queue | **adapt** | `visvarupa/pipeline/visvarupa/itihasa/workqueue.py + visvarupa/workqueue/EXTRACTION_SPEC.md`; `build_queues`, `claim`, `complete`, `batch_handles`, `_render` | task_exchange.py, portable_worker.py and groq_semantic.py; source_hash/schema/prompt checkpoints remain authoritative |
| Pack contract, provenance and aliases | **adapt** | `visvarupa/pipeline/visvarupa/contract.py + visvarupa/pipeline/visvarupa/schemas/*.json`; `Prov`, `Node`, `Edge`, `AliasRegistry`, `load_pack` | evidence/identity/review principles crosswalk to ontology_engine.py; no direct pack loader replacement |
| Validation gates and quote grounding | **adapt-modify** | `visvarupa/pipeline/visvarupa/gates.py`; `SpineIndex`, `run_gates`, `validate_path`, `_passage_text` | ontology_engine.py, graph validation and evidence validators already enforce target hashes/spans |
| Compile/layout/topology and web bridge builders | **unsuitable-for-current-scope** | `visvarupa/pipeline/visvarupa/compile.py, bridges.py, topology_metrics.py`; `compile_pack`, `build_bridges`, `validate_bridges`, `topology` | audit/reference only; frontend, visualization and unrelated deployment are explicitly out of scope |
| Cross-text parallel finder | **reference-only** | `visvarupa/pipeline/visvarupa/parallels.py`; `load_corpora`, `find_parallels`, `run` | possible future REFERENCES_VERSE/REFERS_TO candidate generation after source authorization |
| Alias registries and upstream pack metadata | **reusable-as-candidates** | `visvarupa/packs/*/alias_registry.json + manifest.json`; `AliasEntity/aliases metadata; manifest.sources licence declarations` | registry/upstream_candidates.jsonl and registry/upstream_reconciliation.jsonl with upstream_provenance |

License rule: MIT code is reused with attribution; graph/source data keeps the original licence and redistribute flag.
