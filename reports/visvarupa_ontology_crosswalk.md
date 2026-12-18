# Viśvarūpa → Vedabase ontology crosswalk

Mappings are candidate interpretations, not assertions.

## Entity kinds

| Upstream | Target | Status | Guard |
|---|---|---|---|
| `person` | `Personality` | direct-with-context | Preserve deity, sage, devotee and teacher subclasses in qualifiers; do not merge homonyms. |
| `group` | `Lineage` | direct-with-context | A group is not a person; retain group/dynasty/parampara distinction. |
| `lineage` | `Lineage` | direct | Use only when the source names a lineage/succession. |
| `place` | `Place` | direct-with-context | Keep geography separate from event/battle identities. |
| `concept` | `PhilosophicalConcept` | direct-with-context | Do not equate related theological concepts without explicit source evidence. |
| `practice` | `SpiritualPractice` | direct | Keep practice distinct from the broader philosophical discipline. |
| `object` | `SacredObject` | direct-with-context | Require named-object evidence; do not infer from co-occurrence. |
| `text` | `Work` | direct | Keep scriptural work identity distinct from a section or reference. |
| `event/story` | `Event` | adapt | Story spans remain candidate events until exact Vedabase evidence and event type are reviewed. |
| `curse/boon/vow/conflict/prophecy` | `no current direct type` | candidate-only | Require a local ontology extension; never silently collapse mechanics into Event or Concept. |
| `emotion/meter/ascription` | `Term or PhilosophicalConcept` | review | Classification depends on section context; not an automatic personality/entity. |

## Predicates

| Upstream | Target | Status | Guard |
|---|---|---|---|
| `FATHER_OF` | `PARENT_OF` | adapt-with-qualifier | Store parent_relation=father; DIVINE_FATHER_OF and LEGAL_FATHER_OF remain distinct candidate extensions. |
| `MOTHER_OF` | `PARENT_OF` | adapt-with-qualifier | Store parent_relation=mother; do not merge with generic parent evidence. |
| `SPOUSE_OF` | `SPOUSE_OF` | direct | Symmetry and exact evidence are preserved. |
| `SIBLING_OF` | `SIBLING_OF` | direct | Symmetry and exact evidence are preserved. |
| `TEACHER_OF` | `TEACHER_OF` | direct | Enduring teacher-disciple relation requires explicit expression; an instruction alone is not enough. |
| `DISCIPLE_OF` | `DISCIPLE_OF` | direct | Inverse is preserved; reported speech and identity resolution required. |
| `PARTICIPATES_IN` | `PARTICIPATES_IN` | direct | Event endpoint must be an evidence-backed candidate. |
| `OCCURS_AT` | `OCCURRED_AT` | predicate-alias | Target ontology uses OCCURRED_AT; source predicate is not copied verbatim. |
| `TEACHES` | `INSTRUCTS or EXPLAINS_CONCEPT` | contextual | Choose by endpoint and explicit instruction/definition; keep verse attribution and listener qualifiers. |
| `DEFINES_CONCEPT` | `EXPLAINS_CONCEPT` | contextual | Only explicit definitions; explanations do not become definitions automatically. |
| `MANIFESTS_AS` | `MANIFESTATION_OF` | inverse-and-theology-review | Only with explicit theological attribution; preserve manifestation versus personality distinctions. |
| `ADDRESSED_TO` | `no direct target predicate` | candidate-only | Speaker/addressee is discourse context, not a teacher-disciple assertion. |
| `MENTIONS` | `no direct semantic equivalent` | derived-reference-only | Lexical mention does not imply REFERS_TO without explicit textual reference evidence. |
| `CAUSES` | `CAUSES` | direct-with-causal-qualifier | Require explicit causal marker, modality and negation handling. |
| `ENABLES/PREVENTS/MOTIVATES` | `no current direct predicate` | candidate-only | Propose ontology extension only after local evidence review. |
| `CURSED_BY` | `RECEIVES_CURSE` | inverse-and-qualifier | Target subject is recipient; preserve curser identity in qualifier. |
| `BOON_GRANTED` | `RECEIVES_BOON` | inverse-and-qualifier | Target subject is recipient; preserve giver identity in qualifier. |
| `VOW_TAKEN` | `no current direct predicate` | candidate-only | Keep vow as a reified mechanic if the local ontology is extended. |
| `TRIGGERED_BY/FULFILLED_IN/etc.` | `no current direct predicate` | candidate-only | Causal-chain predicates require props.causal explicit|implied and exact evidence. |

This crosswalk changes interpretation only; it never promotes upstream assertions. Every target candidate still requires local exact evidence, resolved endpoints, ontology validation and review.
