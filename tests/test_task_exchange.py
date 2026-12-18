import unittest
from unittest.mock import patch

from pipeline import sha
from task_exchange import (_historical_completed_sources, _upstream_hint_index,
                           compiler_integration_status, validate_result)


class TaskExchangeValidationTests(unittest.TestCase):
    def setUp(self):
        self.content = "Brahma is the father of Narada."
        self.passage = {
            "id": "passage:test:exchange",
            "content": self.content,
            "text_sha256": sha(self.content),
            "section_type": "synthetic",
        }
        self.task = {
            "task_id": "task:portable:test",
            "passage_id": self.passage["id"],
            "source_hash": self.passage["text_sha256"],
            "schema_version": "portable-semantic-extraction-v1",
            "prompt_version": "test-prompt",
        }

    def _result(self, **overrides):
        result = {
            "task_id": self.task["task_id"],
            "passage_id": self.task["passage_id"],
            "source_hash": self.task["source_hash"],
            "schema_version": self.task["schema_version"],
            "prompt_version": self.task["prompt_version"],
            "model_id": "test-model",
            "execution_status": "completed",
            "candidates": {
                "entities": [],
                "relationships": [{
                    "predicate": "PARENT_OF",
                    "subject_surface": "Brahma",
                    "object_surface": "Narada",
                    "evidence_quote": self.content,
                    "evidence_span": [0, len(self.content)],
                }],
                "events": [],
            },
        }
        result.update(overrides)
        return result

    def test_exact_evidence_and_versions_are_accepted(self):
        valid, errors, normalized = validate_result(self._result(), self.task, self.passage)
        self.assertTrue(valid)
        self.assertEqual(errors, [])
        self.assertEqual(normalized["relationships"][0]["evidence_span"], [0, len(self.content)])

    def test_hash_mismatch_is_rejected(self):
        valid, errors, _ = validate_result(self._result(source_hash="wrong"), self.task, self.passage)
        self.assertFalse(valid)
        self.assertIn("source_hash_mismatch", errors)

    def test_task_hash_is_checked_against_current_passage(self):
        changed_content = self.content + " Krishna is present."
        changed_passage = dict(self.passage, content=changed_content,
                               text_sha256=sha(changed_content))
        valid, errors, _ = validate_result(self._result(), self.task, changed_passage)
        self.assertFalse(valid)
        self.assertIn("task_source_hash_stale", errors)
        self.assertIn("result_source_hash_stale", errors)

    def test_completed_result_requires_all_extraction_arrays(self):
        result = self._result()
        del result["candidates"]["events"]
        valid, errors, _ = validate_result(result, self.task, self.passage)
        self.assertFalse(valid)
        self.assertIn("events_array_missing", errors)

    def test_unsupported_evidence_is_rejected(self):
        result = self._result()
        result["candidates"]["relationships"][0]["evidence_quote"] = "not in the passage"
        valid, errors, _ = validate_result(result, self.task, self.passage)
        self.assertFalse(valid)
        self.assertIn("relationship_evidence_unsupported", errors)

    def test_historical_pilot_rows_bind_to_source_identity(self):
        rows = [
            {
                "status": "request_complete",
                "parse_status": "structured_json",
                "passage_id": "passage:pilot:1",
                "source_text_sha256": "hash-1",
            },
            {
                "status": "request_complete",
                "parse_status": "missing_passage_result",
                "passage_id": "passage:pilot:2",
                "source_text_sha256": "hash-2",
            },
        ]
        with patch("task_exchange._iter_jsonl", return_value=rows):
            self.assertEqual(_historical_completed_sources(), {("passage:pilot:1", "hash-1")})

    def test_upstream_hints_are_candidate_only_and_passage_bound(self):
        rows = [{
            "id": "candidate:visvarupa:one",
            "canonical_name": "Vyāsa",
            "type": "Personality",
            "aliases": ["Vyāsa"],
            "upstream_provenance": [{"pack": "mahabharata"}],
            "upstream_entity_ids": ["mbh:person/vyasa"],
            "matched_accepted_ids": [],
            "ambiguity_status": "upstream_candidate",
            "evidence_count": 2,
            "supporting_source_mentions": [{"passage_id": "passage:test:exchange"}],
        }]
        with patch("task_exchange._iter_jsonl", return_value=rows):
            hints = _upstream_hint_index()
        self.assertEqual(hints["passage:test:exchange"][0]["candidate_only"], True)
        self.assertEqual(hints["passage:test:exchange"][0]["upstream_packs"], ["mahabharata"])

    def test_compiler_status_keeps_empty_exchange_candidate_only(self):
        report = compiler_integration_status()
        self.assertTrue(report["candidate_only_boundary"])
        self.assertFalse(report["accepted_graph_modified"])
        self.assertEqual(report["imported_candidate_counts"], {"relationships": 0, "entities": 0, "events": 0})


if __name__ == "__main__":
    unittest.main()
