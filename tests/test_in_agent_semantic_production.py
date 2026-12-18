import unittest

from in_agent_semantic_production import (EXTRACTOR_ID, MODEL_ID,
                                          PROMPT_VERSION, SCHEMA_VERSION,
                                          _build_raw_result, _load_passages,
                                          _passage_hash, _prepare_evidence,
                                          _reading_index, _task_id, _novelty)
from task_exchange import validate_result


class InAgentSemanticProductionTests(unittest.TestCase):
    def test_agent_authored_result_is_source_bound_and_not_deterministic(self):
        passages = _load_passages()
        passage = passages["passage:chroma:bg:bg-2-10:translation:1"]
        task = {
            "task_id": _task_id(passage, "open_world_passage_extraction"),
            "passage_id": passage["id"],
            "source_hash": _passage_hash(passage),
            "schema_version": SCHEMA_VERSION,
            "prompt_version": PROMPT_VERSION,
            "task_kind": "open_world_passage_extraction",
        }
        result = _build_raw_result(task, passage, _reading_index()[passage["id"]])
        self.assertEqual(result["extractor"], EXTRACTOR_ID)
        self.assertEqual(result["model_id"], MODEL_ID)
        self.assertFalse(result["deterministic_extractor_used"])
        self.assertEqual(result["workflow_spec"], "visvarupa/workqueue/EXTRACTION_SPEC.md")
        valid, errors, normalized = validate_result(result, task, passage)
        self.assertTrue(valid, errors)
        self.assertEqual(normalized["passage_id"], passage["id"])
        for row in normalized["entities"] + normalized["relationships"] + normalized["events"]:
            self.assertTrue(row.get("evidence_quote"))
            self.assertIn(row["evidence_quote"], passage["content"])

    def test_empty_evidence_is_rejected(self):
        passages = _load_passages()
        passage = passages["passage:chroma:bg:bg-2-10:translation:1"]
        with self.assertRaises(ValueError):
            _prepare_evidence({"evidence_quote": ""}, passage)

    def test_previous_in_agent_match_is_reuse_not_self_novelty(self):
        raw = [{"passage_id": "p1", "candidates": {"entities": [], "events": [],
            "relationships": [{"subject_surface": "teacher", "predicate": "TEACHER_OF",
                                "object_surface": "disciple"}]}}]
        novelty = _novelty(raw, {"previous_in_agent": {("teacher", "TEACHER_OF", "disciple")}}, set())
        self.assertEqual(novelty["counts"]["reused_interpretations"], 1)
        self.assertEqual(novelty["counts"]["genuinely_new"], 0)
        self.assertEqual(novelty["counts"]["additional_evidence"], 0)


if __name__ == "__main__":
    unittest.main()
