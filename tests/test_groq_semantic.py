import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import groq_semantic as groq


class _FakeClient:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.calls.append(kwargs)
        message = SimpleNamespace(content=json.dumps(self.payload, ensure_ascii=False))
        usage = SimpleNamespace(prompt_tokens=10, completion_tokens=12, total_tokens=22)
        return SimpleNamespace(id="fake-request-1", choices=[SimpleNamespace(message=message)],
                               usage=usage, headers={"x-ratelimit-remaining-requests": "9"})


class GroqProviderTests(unittest.TestCase):
    def _passage(self, passage_id="p1", content="Brahma is the father of Narada."):
        return {"id": passage_id, "content": content, "text_sha256": groq.sha(content),
                "section_type": "translation", "url": "https://example.test/" + passage_id}

    def _flat(self, passage_id="p1"):
        return {"passage_id": passage_id, "predicate": "PARENT_OF", "subject_surface": "Brahma",
                "object_surface": "Narada", "evidence_quote": "Brahma is the father of Narada."}

    def test_historical_flat_rows_normalize_without_api(self):
        rows = [self._flat(f"p{i}") for i in range(8)]
        normalized = groq.normalize_extraction_response({"results": rows}, [f"p{i}" for i in range(10)])
        self.assertEqual(normalized["status"], "partial")
        self.assertEqual(len(normalized["results"]), 8)
        self.assertEqual(normalized["missing_passage_ids"], ["p8", "p9"])
        self.assertEqual(len(normalized["results"][0]["relationships"]), 1)

    def test_missing_passage_results_are_not_empty(self):
        normalized = groq.normalize_extraction_response({"results": [self._flat("p1")]}, ["p1", "p2"])
        self.assertNotEqual(normalized["status"], "valid")
        self.assertIn("p2", normalized["missing_passage_ids"])
        self.assertNotEqual(normalized["parse_status"], "valid_empty")

    def test_partial_batch_marks_only_missing_passage_incomplete(self):
        fake = _FakeClient({"results": [self._flat("p1")]})
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = [patch.object(groq, "GROQ_RESPONSE_ROOT", root / "responses"),
                     patch.object(groq, "GROQ_LEDGER_PATH", root / "ledger.jsonl"),
                     patch.object(groq, "GROQ_CHECKPOINT_PATH", root / "checkpoint.json"),
                     patch.object(groq, "GROQ_TASK_LEDGER_PATH", root / "tasks.jsonl")]
            with paths[0], paths[1], paths[2], paths[3]:
                provider = groq.GroqProvider(client=fake, batch_size=2)
                items = [{"passage": self._passage("p1"), "candidate": {}},
                         {"passage": self._passage("p2"), "candidate": {}}]
                rows = provider.extract_batch(items, remote_authorized=True)
        statuses = {row["passage_id"]: row["task_status"] for row in rows}
        self.assertEqual(statuses["p1"], "completed_nonempty")
        self.assertEqual(statuses["p2"], "missing_result")

    def test_canonical_nested_response_normalizes(self):
        value = {"results": [{"passage_id": "p1", "entities": [], "relationships": [], "events": []}]}
        normalized = groq.normalize_extraction_response(value, ["p1"])
        self.assertEqual(normalized["status"], "valid")
        self.assertEqual(normalized["parse_status"], "valid_empty")

    def test_valid_empty_response_is_explicit(self):
        value = {"results": [{"passage_id": "p1", "entities": [], "relationships": [], "events": []},
                              {"passage_id": "p2", "entities": [], "relationships": [], "events": []}]}
        normalized = groq.normalize_extraction_response(value, ["p1", "p2"])
        self.assertEqual(normalized["status"], "valid")
        self.assertEqual(normalized["parse_status"], "valid_empty")

    def test_invalid_json_is_not_completed(self):
        normalized = groq.normalize_extraction_response(None, ["p1"])
        self.assertEqual(normalized["status"], "invalid")
        self.assertIn("missing_results_array", normalized["errors"])

    def test_duplicate_and_unexpected_ids_are_rejected(self):
        value = {"results": [self._flat("p1"), self._flat("p1"), self._flat("unexpected")]}
        normalized = groq.normalize_extraction_response(value, ["p1"])
        self.assertEqual(normalized["status"], "invalid")
        self.assertIn("p1", normalized["duplicate_passage_ids"])
        self.assertIn("unexpected", normalized["unexpected_passage_ids"])

    def test_standalone_entities_survive_without_relationships(self):
        passage = self._passage(content="Sage MaitreyaX appeared.")
        row = {"passage_id": "p1", "model_result": {"passage_id": "p1", "entities": [{
            "surface": "MaitreyaX", "entity_type": "Personality", "proposed_identity": None,
            "identity_candidates": [], "evidence_quote": "MaitreyaX", "evidence_span": [5, 14],
            "ambiguity": "none", "aliases": []}], "relationships": [], "events": []}}
        relationships, entities, events = groq.materialize_model_candidates([row], {"p1": passage})
        self.assertEqual(relationships, [])
        self.assertEqual(events, [])
        self.assertEqual(len(entities), 1)
        self.assertEqual(entities[0]["evidence"]["quote"], "MaitreyaX")
        self.assertEqual(entities[0]["evidence"]["span"], [5, 14])

    def test_evidence_offsets_are_not_fabricated(self):
        passage = self._passage(content="A A")
        evidence, valid = groq._evidence_for_relation({"evidence_quote": "A"}, passage)
        self.assertFalse(valid)
        self.assertIsNone(evidence["span"])
        self.assertEqual(evidence["evidence_status"], "evidence_quote_repeated_without_span")

    def test_empty_evidence_quote_with_zero_span_is_invalid(self):
        passage = self._passage(content="Brahma is the father of Narada.")
        evidence, valid = groq._evidence_for_relation(
            {"evidence_quote": "", "evidence_span": [0, 0]}, passage)
        self.assertFalse(valid)
        self.assertIsNone(evidence["span"])
        self.assertEqual(evidence["evidence_status"], "evidence_quote_empty")

    def test_failed_merge_preserves_prior_success(self):
        previous = [{"passage_id": "p1", "task_status": "completed_nonempty", "relationships": [{"x": 1}]}]
        current = [{"passage_id": "p1", "task_status": "invalid_result", "relationships": []}]
        merged = groq._merge_extraction_rows(previous, current)
        self.assertEqual(merged[0]["relationships"], [{"x": 1}])

    def test_empty_merge_does_not_erase_prior_nonempty_success(self):
        previous = [{"passage_id": "p1", "task_status": "completed_nonempty", "relationships": [{"x": 1}]}]
        current = [{"passage_id": "p1", "task_status": "completed_empty", "relationships": []}]
        merged = groq._merge_extraction_rows(previous, current)
        self.assertEqual(merged[0]["relationships"], [{"x": 1}])

    def test_second_successful_batch_adds_without_loss(self):
        previous = [{"passage_id": "p1", "task_status": "completed_nonempty"}]
        current = [{"passage_id": "p2", "task_status": "completed_empty"}]
        merged = groq._merge_extraction_rows(previous, current)
        self.assertEqual({row["passage_id"] for row in merged}, {"p1", "p2"})

    def test_strict_schema_is_sent(self):
        content = "Brahma is the father of Narada."
        fake = _FakeClient({"results": [{"passage_id": "p1", "entities": [], "relationships": [], "events": []}]})
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(groq, "GROQ_RESPONSE_ROOT", root / "responses"), \
                 patch.object(groq, "GROQ_LEDGER_PATH", root / "ledger.jsonl"), \
                 patch.object(groq, "GROQ_CHECKPOINT_PATH", root / "checkpoint.json"), \
                 patch.object(groq, "GROQ_TASK_LEDGER_PATH", root / "tasks.jsonl"):
                provider = groq.GroqProvider(client=fake, batch_size=1)
                provider.extract_batch([{"passage": self._passage(content=content), "candidate": {}}], remote_authorized=True)
        self.assertEqual(fake.calls[0]["response_format"]["type"], "json_schema")
        self.assertTrue(fake.calls[0]["response_format"]["json_schema"]["strict"])

    def test_schema_uses_ontology_semantic_predicates_not_structural_edges(self):
        predicate_enum = groq._structured_response_schema()["properties"]["results"]["items"]["properties"]["relationships"]["items"]["properties"]["predicate"]["enum"]
        self.assertIn("EXPLAINS_CONCEPT", predicate_enum)
        self.assertIn("DESCRIBES_PRACTICE", predicate_enum)
        self.assertIn("OCCURRED_AT", predicate_enum)
        self.assertNotIn("PART_OF", predicate_enum)
        self.assertNotIn("BELONGS_TO_WORK", predicate_enum)

    def test_per_run_limits_do_not_use_lifetime_counters(self):
        with tempfile.TemporaryDirectory() as directory:
            checkpoint = Path(directory) / "checkpoint.json"
            checkpoint.write_text(json.dumps({"request_count": 100, "total_tokens": 100000,
                                              "quota_exhausted": False}), encoding="utf-8")
            with patch.object(groq, "GROQ_CHECKPOINT_PATH", checkpoint), \
                 patch.dict(os.environ, {"GROQ_MAX_REQUESTS_PER_RUN": "1", "GROQ_MAX_TOKENS_PER_RUN": "1000"}, clear=False):
                provider = groq.GroqProvider(client=_FakeClient({"results": []}), max_tokens=64)
                self.assertIsNone(provider._quota_block_reason())

    def test_model_candidates_remain_review_only(self):
        passage = self._passage()
        relation = {"predicate": "PARENT_OF", "subject_surface": "Brahma", "object_surface": "Narada",
                    "evidence_quote": passage["content"], "subject_proposed_identity": None,
                    "object_proposed_identity": None, "subject_entity_type": "Personality",
                    "object_entity_type": "Personality", "negated": False, "modality": "factual"}
        row = {"passage_id": "p1", "model_result": {"passage_id": "p1", "entities": [],
                "relationships": [relation], "events": []}}
        relationships, _, _ = groq.materialize_model_candidates([row], {"p1": passage})
        self.assertIn(relationships[0]["review_status"], {"pending_review", "audit_only"})
        self.assertFalse(relationships[0]["promotion_authorized"])

    def test_historical_flat_relation_materializes_with_explicit_model_ids(self):
        passage = self._passage()
        flat = {
            "passage_id": "p1", "predicate": "PARENT_OF", "subject_surface": "Brahma",
            "object_surface": "Narada", "subject_identity": "entity:vedabase:personality/brahma",
            "object_identity": "entity:vedabase:personality/narada",
            "evidence_quote": passage["content"], "evidence_span": None,
            "negated": False, "modality": "factual", "reported_speech": False,
        }
        rows, _, _ = groq.materialize_model_candidates(
            [{"passage_id": "p1", "model_result": flat}], {"p1": passage})
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["evidence_validation"]["valid"])
        self.assertTrue(rows[0]["ontology_validation"]["valid"])
        self.assertFalse(rows[0]["promotion_authorized"])

    def test_remote_status_requires_explicit_zero_cost_confirmation(self):
        with patch.dict(os.environ, {
            "GROQ_API_KEY": "test-only-placeholder",
            "GROQ_REMOTE_PROCESSING_AUTHORIZED": "true",
            "GROQ_ZERO_COST_CONFIRMED": "false",
            "GROQ_MAX_AUTHORIZED_USD": "0",
        }, clear=False):
            status = groq._env_status()
        self.assertTrue(status["api_key_present"])
        self.assertTrue(status["remote_processing_authorized"])
        self.assertFalse(status["zero_cost_confirmed"])
        self.assertEqual(status["max_authorized_inference_usd"], 0.0)

    def test_openai_compatible_batch_is_cached_and_isolated(self):
        content = "Narada spoke to Vyasa, the son of Parashara."
        quote = "Vyasa, the son of Parashara"
        start = content.index(quote)
        payload = {"results": [{
            "passage_id": "p1",
            "relationships": [{"predicate": "CHILD_OF", "subject_surface": "Vyasa",
                                "object_surface": "Parashara", "evidence_quote": quote,
                                "evidence_span": [start, start + len(quote)], "negated": False}],
            "entities": [], "events": [],
        }]}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fake = _FakeClient(payload)
            with patch.object(groq, "GROQ_RESPONSE_ROOT", root / "responses"), \
                 patch.object(groq, "GROQ_LEDGER_PATH", root / "ledger.jsonl"), \
                 patch.object(groq, "GROQ_CHECKPOINT_PATH", root / "checkpoint.json"), \
                 patch.object(groq, "GROQ_TASK_LEDGER_PATH", root / "tasks.jsonl"):
                provider = groq.GroqProvider(client=fake, batch_size=2)
                item = {"passage": {"id": "p1", "content": content,
                                     "text_sha256": groq.sha(content), "section_type": "translation"},
                        "candidate": {"id": "candidate:p1"}}
                first = provider.extract_batch([item], remote_authorized=True)
                second = provider.extract_batch([item], remote_authorized=True)
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(first[0]["parse_status"], "structured_json")
        self.assertTrue(second[0]["cache_hit"])
        self.assertEqual(first[0]["passage_id"], "p1")
        self.assertEqual(first[0]["source_text_sha256"], groq.sha(content))

    def test_inverse_predicate_normalization_recovers_parent_direction(self):
        predicate, subject, object_, rule = groq._normalise_predicate("CHILD_OF", "Vyasa", "Parashara")
        self.assertEqual((predicate, subject, object_), ("PARENT_OF", "Parashara", "Vyasa"))
        self.assertEqual(rule, "inverse_child_of")

    def test_inverse_normalization_swaps_endpoint_metadata(self):
        normalized, predicate, subject, object_, rule = groq._normalise_relation_fields({
            "predicate": "CHILD_OF", "subject_surface": "Vyasa", "object_surface": "Parashara",
            "subject_entity_type": "Personality", "object_entity_type": "Lineage",
            "subject_identity_candidates": ["vyasa"], "object_identity_candidates": ["parashara"],
            "subject_proposed_identity": "vyasa-id", "object_proposed_identity": "parashara-id",
        })
        self.assertEqual((predicate, subject, object_, rule), ("PARENT_OF", "Parashara", "Vyasa", "inverse_child_of"))
        self.assertEqual(normalized["subject_entity_type"], "Lineage")
        self.assertEqual(normalized["object_entity_type"], "Personality")
        self.assertEqual(normalized["subject_identity_candidates"], ["parashara"])
        self.assertEqual(normalized["object_identity_candidates"], ["vyasa"])
        self.assertEqual(normalized["subject_proposed_identity"], "parashara-id")
        self.assertEqual(normalized["object_proposed_identity"], "vyasa-id")

    def test_invalid_parent_endpoint_type_is_rejected_by_common_validation(self):
        passage = self._passage()
        relation = {"predicate": "PARENT_OF", "subject_surface": "Brahma", "object_surface": "Kurukshetra",
                    "subject_entity_type": "Personality", "object_entity_type": "Place",
                    "evidence_quote": passage["content"], "evidence_span": [0, len(passage["content"])],
                    "negated": False, "modality": "asserted", "reported_speech": True}
        rows, _, _ = groq.materialize_model_candidates(
            [{"passage_id": "p1", "model_result": {"passage_id": "p1", "entities": [],
              "relationships": [relation], "events": []}}], {"p1": passage})
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0]["structural_validation"]["valid"])
        self.assertFalse(rows[0]["assertion_eligible"])

    def test_evidence_validation_requires_exact_source_span_and_hash(self):
        content = "Ravana was a devotee of Lord Siva."
        passage = {"id": "p2", "content": content, "text_sha256": groq.sha(content),
                   "section_type": "translation", "url": "https://example.test/p2"}
        quote = "Ravana was a devotee of Lord Siva"
        evidence, valid = groq._evidence_for_relation(
            {"evidence_quote": quote, "evidence_span": [0, len(quote)]}, passage)
        self.assertTrue(valid)
        self.assertEqual(evidence["quote"], quote)

    def test_compound_quota_durations_are_not_truncated(self):
        self.assertEqual(groq._parse_duration_seconds("500ms"), 0.5)
        self.assertEqual(groq._parse_duration_seconds("31.529s"), 31.529)
        self.assertEqual(groq._parse_duration_seconds("1.5m"), 90.0)
        self.assertEqual(groq._parse_duration_seconds("1h12m0s"), 4320.0)

    def test_request_and_token_windows_are_independent(self):
        with tempfile.TemporaryDirectory() as directory:
            checkpoint = Path(directory) / "checkpoint.json"
            with patch.object(groq, "GROQ_CHECKPOINT_PATH", checkpoint):
                provider = groq.GroqProvider(client=_FakeClient({"results": []}), max_tokens=64)
                provider.checkpoint.setdefault("daily", {})["request_attempts"] = 7
                provider._set_rate_limit_state({
                    "x-ratelimit-limit-requests": "100",
                    "x-ratelimit-remaining-requests": "95",
                    "x-ratelimit-limit-tokens": "8000",
                    "x-ratelimit-remaining-tokens": "3796",
                    "x-ratelimit-reset-requests": "1h12m0s",
                    "x-ratelimit-reset-tokens": "31.529s",
                })
                windows = provider.checkpoint["quota_windows"]
                self.assertEqual(windows["requests"]["remaining"], 95)
                self.assertEqual(windows["tokens"]["remaining"], 3796)
                self.assertEqual(windows["requests"]["reset_seconds"], 4320.0)
                self.assertEqual(windows["tokens"]["reset_seconds"], 31.529)
                provider._refresh_quota_window()
                self.assertEqual(provider.checkpoint["daily"]["request_attempts"], 7)

    def test_historical_v1_survives_later_v2_merge(self):
        p1 = self._passage("p1")
        p2 = self._passage("p2", "Ravana was a devotee of Lord Siva.")
        old = {"passage_id": "p1", "source_text_sha256": p1["text_sha256"],
               "status": "request_complete", "model_result": {
                   "passage_id": "p1", "predicate": "PARENT_OF", "subject_surface": "Brahma",
                   "object_surface": "Narada", "evidence_quote": p1["content"]}}
        new = {"passage_id": "p2", "task_status": "completed_nonempty",
               "source_text_sha256": p2["text_sha256"], "model_result": {
                   "passage_id": "p2", "entities": [], "events": [], "relationships": [{
                       "predicate": "DEVOTEE_OF", "subject_surface": "Ravana", "object_surface": "Lord Siva",
                       "evidence_quote": p2["content"], "evidence_span": [0, len(p2["content"])]}]}}
        merged = groq._merge_extraction_rows([old], [new])
        successful = [row for row in merged if row["task_status"] in {"completed_nonempty", "completed_empty"}]
        relations, _, _ = groq.materialize_model_candidates(successful, {"p1": p1, "p2": p2})
        self.assertEqual({row["source_passage_id"] for row in relations}, {"p1", "p2"})

    def test_bad_request_is_diagnostic_and_releases_reservation(self):
        class BadRequestError(Exception):
            status_code = 400
            response = SimpleNamespace(status_code=400, headers={"request-id": "req-400"})

        class FailingClient(_FakeClient):
            def create(self, **kwargs):
                self.calls.append(kwargs)
                raise BadRequestError("invalid response schema")

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(groq, "GROQ_RESPONSE_ROOT", root / "responses"), \
                 patch.object(groq, "GROQ_LEDGER_PATH", root / "ledger.jsonl"), \
                 patch.object(groq, "GROQ_CHECKPOINT_PATH", root / "checkpoint.json"), \
                 patch.object(groq, "GROQ_TASK_LEDGER_PATH", root / "tasks.jsonl"):
                client = FailingClient({})
                provider = groq.GroqProvider(client=client, max_tokens=64, max_retries=3)
                response = provider._request([{"passage": self._passage("p1"), "candidate": {}}], "bad-request")
                self.assertEqual(len(client.calls), 1)
                self.assertEqual(response["error_category"], "schema_failure")
                self.assertEqual(response["http_status"], 400)
                self.assertEqual(provider.checkpoint["current_run"]["reserved_input_tokens"], 0)
                self.assertEqual(provider.checkpoint["current_run"]["reserved_output_tokens"], 0)
                self.assertNotIn("test-only-placeholder", json.dumps(response))

    def test_rate_limit_is_distinguished_from_malformed_request(self):
        class RateLimitError(Exception):
            status_code = 429
            response = SimpleNamespace(status_code=429, headers={
                "retry-after": "1", "x-ratelimit-remaining-tokens": "0",
                "x-ratelimit-reset-tokens": "31.529s"})

        class FailingClient(_FakeClient):
            def create(self, **kwargs):
                self.calls.append(kwargs)
                raise RateLimitError("rate limit")

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(groq, "GROQ_RESPONSE_ROOT", root / "responses"), \
                 patch.object(groq, "GROQ_LEDGER_PATH", root / "ledger.jsonl"), \
                 patch.object(groq, "GROQ_CHECKPOINT_PATH", root / "checkpoint.json"), \
                 patch.object(groq, "GROQ_TASK_LEDGER_PATH", root / "tasks.jsonl"):
                client = FailingClient({})
                provider = groq.GroqProvider(client=client, max_tokens=64, max_retries=3)
                response = provider._request([{"passage": self._passage("p1"), "candidate": {}}], "rate-limit")
                self.assertEqual(response["error_category"], "rate_limit")
                self.assertEqual(provider.checkpoint["quota_windows"]["tokens"]["remaining"], 0)
                self.assertFalse(provider.checkpoint["current_run"]["reserved_input_tokens"])


if __name__ == "__main__":
    unittest.main()
