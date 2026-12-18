"""Ontology-driven predicate and evidence validation.

The graph compiler and semantic pilot share this module.  Predicate names are
never accepted merely because they occur in an output file: every assertion is
checked against the versioned ontology, endpoint types, direction/inverse
metadata, and a source-backed evidence contract.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable


ROOT = Path(__file__).resolve().parent
ONTOLOGY_PATH = ROOT / "ontology.json"


class OntologyValidationError(ValueError):
    """Raised when an assertion violates the graph ontology or evidence gate."""


def load_ontology(path: Path = ONTOLOGY_PATH) -> dict:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def predicate_specs(ontology: dict | None = None) -> dict[str, dict]:
    ontology = ontology or load_ontology()
    return ontology.get("predicates", {})


def predicate_spec(predicate: str, ontology: dict | None = None) -> dict:
    specs = predicate_specs(ontology)
    aliases = (ontology or load_ontology()).get("predicate_aliases", {})
    canonical = aliases.get(predicate, predicate)
    spec = specs.get(canonical)
    if not spec:
        raise OntologyValidationError(f"unknown ontology predicate: {predicate}")
    if canonical != predicate:
        spec = {**spec, "canonical_name": canonical, "alias_used": predicate}
    else:
        spec = {**spec, "canonical_name": canonical}
    return spec


def _types(spec: dict, key: str) -> set[str]:
    value = spec.get(key)
    if value is None:
        value = spec.get(f"{key}_types")
    if isinstance(value, str):
        return {value}
    return set(value or [])


def _evidence_dict(assertion: dict) -> dict:
    evidence = assertion.get("evidence")
    if isinstance(evidence, list):
        evidence = evidence[0] if evidence else {}
    return evidence if isinstance(evidence, dict) else {}


def _require_fields(evidence: dict, fields: list[str], predicate: str) -> None:
    missing = []
    for field in fields:
        value = evidence.get(field)
        if value is None or (isinstance(value, str) and not value.strip()):
            missing.append(field)
    if missing:
        raise OntologyValidationError(f"{predicate}: missing required evidence fields: {', '.join(missing)}")


def validate_assertion(
    assertion: dict,
    entity_types: dict[str, str],
    passage_lookup: Callable[[str], dict | None],
    *,
    allow_pending: bool = True,
    allow_provisional: bool = False,
) -> dict:
    """Validate one assertion and return auditable diagnostics.

    ``passage_lookup`` may be a dictionary lookup or a bounded-memory SQLite
    accessor.  The function does not infer missing endpoints and does not use
    confidence as proof.
    """
    predicate = assertion.get("predicate")
    spec = predicate_spec(predicate)
    subject = assertion.get("subject")
    obj = assertion.get("object")
    if not subject or not obj:
        raise OntologyValidationError(f"{predicate}: subject and object are required")
    subject_type = entity_types.get(subject)
    object_type = entity_types.get(obj)
    if subject_type is None or object_type is None:
        raise OntologyValidationError(f"{predicate}: unresolved endpoint ({subject}, {obj})")
    domains = _types(spec, "domain")
    ranges = _types(spec, "range")
    if subject_type not in domains:
        raise OntologyValidationError(f"{predicate}: subject type {subject_type} not in {sorted(domains)}")
    if object_type not in ranges:
        raise OntologyValidationError(f"{predicate}: object type {object_type} not in {sorted(ranges)}")
    if not allow_pending:
        allowed_review_statuses = {"accepted", "verified"}
        # Provisional publication is an explicit compilation exception.  It
        # remains distinguishable from verified/human review in every row.
        if allow_provisional:
            allowed_review_statuses.add("provisionally_accepted")
        if assertion.get("review_status") not in allowed_review_statuses:
            raise OntologyValidationError(f"{predicate}: assertion is not verified")

    evidence = _evidence_dict(assertion)
    required = spec.get("required_evidence_fields") or [
        "passage_id", "text_sha256", "span", "quote", "source_url", "section_type"
    ]
    _require_fields(evidence, required, predicate)
    passage_id = assertion.get("source_passage_id") or evidence.get("passage_id")
    if not passage_id:
        raise OntologyValidationError(f"{predicate}: source_passage_id is required")
    passage = passage_lookup(passage_id)
    if passage is None:
        raise OntologyValidationError(f"{predicate}: source passage not found: {passage_id}")
    if evidence.get("passage_id") != passage_id:
        raise OntologyValidationError(f"{predicate}: evidence passage mismatch")
    if evidence.get("text_sha256") != passage.get("text_sha256"):
        raise OntologyValidationError(f"{predicate}: source text hash mismatch")
    if evidence.get("section_type") and evidence.get("section_type") != passage.get("section_type"):
        raise OntologyValidationError(f"{predicate}: section type mismatch")
    if evidence.get("source_url") and evidence.get("source_url") != passage.get("url"):
        raise OntologyValidationError(f"{predicate}: source URL mismatch")

    locator = evidence.get("locator")
    if locator is not None and locator != passage.get("anchor"):
        raise OntologyValidationError(f"{predicate}: locator does not match passage anchor")
    span = evidence.get("span")
    if span is not None:
        if not isinstance(span, list) or len(span) != 2 or not all(isinstance(value, int) for value in span):
            raise OntologyValidationError(f"{predicate}: invalid evidence span")
        start, end = span
        content = passage.get("content", "")
        source_text = passage.get("source_ref") if evidence.get("metadata_field") == "source_ref" else content
        if not isinstance(source_text, str) or not 0 <= start <= end <= len(source_text):
            raise OntologyValidationError(f"{predicate}: evidence span outside source text")
        if source_text[start:end] != evidence.get("quote"):
            raise OntologyValidationError(f"{predicate}: evidence quote does not match span")
    elif "span" in required:
        raise OntologyValidationError(f"{predicate}: evidence span is required")

    allowed_sections = set(spec.get("allowed_section_types") or [])
    if allowed_sections and passage.get("section_type") not in allowed_sections:
        raise OntologyValidationError(f"{predicate}: section type {passage.get('section_type')} not allowed")
    required_qualifiers = spec.get("required_qualifiers") or []
    qualifiers = assertion.get("qualifiers") or {}
    missing_qualifiers = [key for key in required_qualifiers
                          if qualifiers.get(key) is None or
                          (isinstance(qualifiers.get(key), str) and not qualifiers.get(key).strip())]
    if missing_qualifiers:
        raise OntologyValidationError(f"{predicate}: missing qualifiers: {', '.join(missing_qualifiers)}")
    # Epistemic/context fields have a structural contract even though their
    # values are not treated as semantic proof.  This prevents providers from
    # smuggling strings such as "false" or empty attribution through the
    # candidate boundary.
    for key in ("negated", "reported_speech"):
        if key in qualifiers and not isinstance(qualifiers.get(key), bool):
            raise OntologyValidationError(f"{predicate}: qualifier {key} must be boolean")
    if "modality" in qualifiers:
        modality = qualifiers.get("modality")
        if not isinstance(modality, str) or not modality.strip():
            raise OntologyValidationError(f"{predicate}: modality must be a nonempty string")
    if "attribution" in qualifiers:
        attribution = qualifiers.get("attribution")
        if attribution is not None and (not isinstance(attribution, str) or not attribution.strip()):
            raise OntologyValidationError(f"{predicate}: attribution must be null or a nonempty string")
    if assertion.get("promotion_authorized") is True and assertion.get("review_status") not in {"accepted", "verified", "provisionally_accepted"}:
        raise OntologyValidationError(f"{predicate}: promotion_authorized requires an approved review status")
    return {
        "valid": True,
        "predicate": spec.get("canonical_name", predicate),
        "subject_type": subject_type,
        "object_type": object_type,
        "evidence_class": assertion.get("evidence_class"),
        "review_status": assertion.get("review_status"),
        "directionality": spec.get("directionality", "directed"),
        "inverse": spec.get("inverse"),
        "symmetric": bool(spec.get("symmetric", False)),
    }


def validate_assertions(assertions: list[dict], entity_types: dict[str, str], passage_lookup: Callable[[str], dict | None], *, allow_pending: bool = True, allow_provisional: bool = False) -> dict:
    """Validate a batch without silently skipping failures."""
    failures = []
    valid = 0
    for assertion in assertions:
        try:
            validate_assertion(assertion, entity_types, passage_lookup, allow_pending=allow_pending,
                               allow_provisional=allow_provisional)
            valid += 1
        except OntologyValidationError as exc:
            failures.append({"assertion_id": assertion.get("id"), "error": str(exc)})
    return {"checked": len(assertions), "valid": valid, "invalid": len(failures), "failures": failures}


def validate_candidate_rows(assertions: list[dict], entity_types: dict[str, str],
                           passage_lookup: Callable[[str], dict | None]) -> tuple[list[dict], list[dict]]:
    """Apply the shared structural/evidence contract to candidate rows.

    This helper is intentionally provider-neutral.  It reports ontology and
    evidence validity separately from semantic entailment; callers may retain
    invalid or unresolved rows in a review artifact, but only structurally
    valid rows are eligible for later semantic adjudication.
    """
    valid: list[dict] = []
    invalid: list[dict] = []
    for row in assertions:
        try:
            if row.get("subject") is None or row.get("object") is None:
                raise OntologyValidationError("unresolved endpoint retained as candidate")
            diagnostics = validate_assertion(row, entity_types, passage_lookup, allow_pending=True)
            row["ontology_validation"] = diagnostics
            row["structural_validation"] = diagnostics
            row["evidence_validation"] = {"valid": True, "ontology": diagnostics}
            valid.append(row)
        except OntologyValidationError as exc:
            diagnostics = {"valid": False, "error": str(exc)}
            row["ontology_validation"] = diagnostics
            row["structural_validation"] = diagnostics
            row["evidence_validation"] = diagnostics
            invalid.append(row)
    return valid, invalid
