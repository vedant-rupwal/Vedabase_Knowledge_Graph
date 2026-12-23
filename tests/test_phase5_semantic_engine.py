import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from phase5_semantic_engine import Phase5SemanticEngine, SCHEMA_VERSION, _task_id


def test_phase5_task_identity_is_deterministic():
    first = _task_id("passage:test", "a" * 64, "input-key")
    second = _task_id("passage:test", "a" * 64, "input-key")
    assert first == second
    assert first.startswith("task:phase5:")


def test_phase5_schema_and_evidence_validation(tmp_path: Path):
    engine = Phase5SemanticEngine(tmp_path / "phase5.sqlite3")
    connection = engine._connect()
    engine._schema(connection)
    connection.close()
    passage = {
        "id": "passage:test",
        "content": "Krsna",
        "text_sha256": __import__("hashlib").sha256(b"Krsna").hexdigest(),
        "section_type": "translation",
        "url": "https://example.invalid/test",
    }
    valid, errors, _, _ = engine._validate_extraction(
        passage,
        {"entities": [{"entity_type": "Unresolved", "evidence_quote": "Krsna", "evidence_span": [0, 5]}], "relationships": [], "events": []},
    )
    assert valid, errors
    invalid, errors, _, _ = engine._validate_extraction(
        passage,
        {"entities": [{"entity_type": "InvalidType", "evidence_quote": "wrong", "evidence_span": [0, 5]}], "relationships": [], "events": []},
    )
    assert not invalid
    assert "invalid_entity_type" in errors
    assert SCHEMA_VERSION == "phase5-semantic-ledger-v1"


def test_phase5_teaching_clause_preserves_exact_evidence():
    import hashlib

    engine = Phase5SemanticEngine.__new__(Phase5SemanticEngine)
    text = "One must practice devotion."
    passage = {
        "id": "passage:teaching-test",
        "content": text,
        "text_sha256": hashlib.sha256(text.encode()).hexdigest(),
        "section_type": "purport",
        "url": "https://example.invalid/teaching",
    }
    teachings = engine._teaching_records(passage, [])
    assert teachings and teachings[0]["evidence"]["quote"] == text
    valid, errors, _, _ = engine._validate_extraction(
        passage, {"entities": [], "relationships": [], "events": [], "teachings": teachings}
    )
    assert valid, errors


def test_phase5_external_result_requires_exact_source_hash(tmp_path: Path):
    engine = Phase5SemanticEngine(tmp_path / "phase5.sqlite3")
    connection = engine._connect()
    engine._schema(connection)
    connection.close()
    valid, _ = engine._external_insert(
        "test.jsonl", "provider", {"passage_id": "passage:test"}, {"passage:test": "a" * 64}
    )
    assert not valid
