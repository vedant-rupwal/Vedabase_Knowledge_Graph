import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from phase5b_visvarupa import (  # noqa: E402
    Phase5BConfig,
    Phase5BEngine,
    SOURCE_DB,
    VisvarupaSQLiteAdapter,
)


def test_phase5b_config_fingerprint_is_dependency_aware():
    isolated = Phase5BConfig(context_mode="isolated")
    chapter = Phase5BConfig(context_mode="chapter_aware")
    assert isolated.fingerprint != chapter.fingerprint
    assert isolated.as_dict()["extraction_rule_version"]


def test_phase5b_read_only_adapter_builds_context_window():
    adapter = VisvarupaSQLiteAdapter(SOURCE_DB, context_token_budget=300)
    selected = adapter.representative_ids(per_category=1)["bhagavad_gita"]
    assert selected
    window = adapter.build_window(selected[0], config=Phase5BConfig(context_mode="chapter_aware", context_token_budget=300))
    assert window and window["target"]["passage_id"] == selected[0]
    assert window["source_hash"] == window["target"]["source_hash"]
    assert "predicate_vocabulary" in window


def test_phase5b_claim_completion_requires_hash_and_fences_lease(tmp_path: Path):
    adapter = VisvarupaSQLiteAdapter(SOURCE_DB)
    ids = [item for values in adapter.representative_ids(per_category=2).values() for item in values][:2]
    assert len(ids) == 2
    engine = Phase5BEngine(tmp_path / "phase5b.sqlite3")
    batch = engine.prepare(ids, batch_id="batch:test-phase5b")
    claimed = engine.claim(batch_id=batch["batch_id"], limit=1, owner="test-agent")
    assert len(claimed) == 1
    row = claimed[0]
    passage = adapter.get_passages([row["passage_id"]])[row["passage_id"]]
    output = engine._deterministic_result(passage, adapter.build_window(row["passage_id"], config=engine.config))
    assert engine.complete(row, output, owner="other-agent", claim_token=row["claim_token"])["reason"] == "lease_fence_failed"
    accepted = engine.complete(row, output, owner="test-agent", claim_token=row["claim_token"])
    assert accepted["status"] == "accepted"
    assert engine.complete(row, output, owner="test-agent", claim_token=row["claim_token"])["idempotent"] is True
    next_claim = engine.claim(batch_id=batch["batch_id"], limit=1, owner="test-agent")
    assert next_claim
    no_hash = {"passage_id": next_claim[0]["passage_id"], "extraction": output["extraction"]}
    assert engine.complete(next_claim[0], no_hash, owner="test-agent", claim_token=next_claim[0]["claim_token"])["reason"] == "source_hash_missing"
