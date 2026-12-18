import unittest
from unittest.mock import patch

from ontology_engine import OntologyValidationError, validate_assertion
from pipeline import _speaker_formula_candidates, sha
from semantic_engine import DeterministicContextualProvider, _event_records


class OntologyEngineTests(unittest.TestCase):
    def _passage(self, content="Abhimanyu was the son of Subhadrā."):
        return {"id": "passage:test:semantic", "content": content,
                "section_type": "translation", "url": "https://example.test/p",
                "edition_id": "edition:test", "anchor": "a", "text_sha256": sha(content)}

    def test_unknown_predicate_is_rejected(self):
        with self.assertRaises(OntologyValidationError):
            validate_assertion({"predicate": "MADE_UP", "subject": "a", "object": "b"},
                               {"a": "Personality", "b": "Personality"}, lambda _: self._passage())

    def test_parent_endpoint_and_evidence_are_ontology_valid(self):
        passage = self._passage()
        assertion = {"id": "candidate:test", "subject": "parent", "predicate": "PARENT_OF", "object": "child",
                     "source_passage_id": passage["id"], "review_status": "pending_review",
                     "evidence_class": "reported_speech", "qualifiers": {"relation_rule": "child_expression"},
                     "evidence": {"passage_id": passage["id"], "section_type": passage["section_type"],
                                  "source_url": passage["url"], "text_sha256": passage["text_sha256"],
                                  "span": [0, len(passage["content"])], "quote": passage["content"]}}
        result = validate_assertion(assertion, {"parent": "Personality", "child": "Personality"}, lambda _: passage)
        self.assertTrue(result["valid"])


class SpeakerAndProviderTests(unittest.TestCase):
    def test_remote_provider_configuration_is_forwarded_without_bypassing_gate(self):
        import semantic_engine
        expected = {"status": "blocked_remote_processing_not_authorized"}
        with patch("groq_semantic.run_semantic_batch", return_value=expected) as mocked:
            result = semantic_engine.run(
                pilot_size=2, provider_name="groq", allow_remote_corpus=True,
                zero_cost_confirmed=True, batch_size=3, max_tokens=77,
                model="test-model", reasoning_effort="medium", processing_limit=2)
        self.assertEqual(result, expected)
        kwargs = mocked.call_args.kwargs
        self.assertEqual(kwargs["max_passages"], 2)
        self.assertEqual(kwargs["batch_size"], 3)
        self.assertEqual(kwargs["max_tokens"], 77)
        self.assertTrue(kwargs["allow_remote_corpus"])
        self.assertTrue(kwargs["zero_cost_confirmed"])
        self.assertEqual(kwargs["model"], "test-model")
        self.assertEqual(kwargs["reasoning_effort"], "medium")

    def test_speaker_scope_and_ambiguous_divine_title(self):
        purport = {"id": "p:purport", "section_type": "purport", "content": "Kṛṣṇa said: do not infer authorship.",
                   "url": "https://example.test/p", "edition_id": "edition:test", "text_sha256": sha("Kṛṣṇa said: do not infer authorship.")}
        accepted, candidates, _ = _speaker_formula_candidates(purport)
        self.assertEqual(accepted, [])
        self.assertEqual(candidates, [])
        translation_content = "The Supreme Personality of Godhead said: begin."
        translation = {"id": "p:translation", "section_type": "translation",
                       "content": translation_content, "url": "https://example.test/p2", "edition_id": "edition:test",
                       "text_sha256": sha(translation_content)}
        accepted, candidates, _ = _speaker_formula_candidates(translation)
        self.assertEqual(len(accepted), 0)
        self.assertEqual(len(candidates), 1)
        self.assertIsNone(candidates[0]["object"])

    def test_negated_speaker_formula_is_not_accepted(self):
        passage = {"id": "p:negated", "section_type": "translation",
                   "content": "It is not that Arjuna said: this is reported."}
        accepted, candidates, stats = _speaker_formula_candidates(passage)
        self.assertEqual(accepted, [])
        self.assertEqual(candidates, [])
        self.assertGreaterEqual(stats["rejected_negated_or_reported"], 1)

    def test_reported_speaker_formula_is_not_direct_attribution(self):
        content = "It was reported that Arjuna said: this is quoted speech."
        passage = {"id": "p:reported", "section_type": "translation",
                   "content": content, "url": "https://example.test/reported",
                   "edition_id": "edition:test", "text_sha256": sha(content)}
        accepted, candidates, stats = _speaker_formula_candidates(passage)
        self.assertEqual(accepted, [])
        self.assertEqual(candidates, [])
        self.assertGreaterEqual(stats["rejected_negated_or_reported"], 1)

    def test_provider_extracts_evidence_backed_child_relation(self):
        content = "Abhimanyu was the son of Subhadrā."
        passage = {"id": "p:relation", "content": content, "section_type": "translation",
                   "url": "https://example.test/p", "edition_id": "edition:test", "text_sha256": sha(content)}
        mentions = [{"entity_id": "child", "status": "resolved", "surface": "Abhimanyu", "span": [0, 9]},
                    {"entity_id": "parent", "status": "resolved", "surface": "Subhadrā", "span": [25, 33]}]
        rows = DeterministicContextualProvider().extract(
            passage, mentions, {"child": "Personality", "parent": "Personality"}, [])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["predicate"], "CHILD_OF")
        self.assertEqual(rows[0]["evidence"]["quote"], content[:-1])

    def test_event_extraction_is_functional_and_candidate_only(self):
        content = "The battle occurred at Kurukṣetra."
        passage = {"id": "p:event", "content": content, "section_type": "translation",
                   "url": "https://example.test/p", "edition_id": "edition:test", "text_sha256": sha(content),
                   "reference": "TEST 1", "source_order": 1}
        events = _event_records([passage], {})
        self.assertTrue(events)
        self.assertTrue(all(event["review_status"] == "pending_review" for event in events))

    def test_event_location_uses_explicit_occurred_at_and_place_type(self):
        content = "The battle occurred at Kurukṣetra."
        passage = {"id": "p:event-location", "section_type": "translation", "content": content,
                   "url": "https://example.test/location", "edition_id": "edition:test",
                   "text_sha256": sha(content), "reference": "TEST 2"}
        events = _event_records([passage], {})
        place_start = content.index("Kurukṣetra")
        mentions = [{"entity_id": "place", "status": "resolved", "surface": "Kurukṣetra",
                     "span": [place_start, place_start + len("Kurukṣetra")]}]
        rows = DeterministicContextualProvider().extract(
            passage, mentions, {"place": "Place", events[0]["id"]: "Event"}, events)
        location_rows = [row for row in rows if row["predicate"] == "OCCURRED_AT"]
        self.assertTrue(location_rows)
        self.assertEqual(location_rows[0]["subject"], events[0]["id"])
        self.assertEqual(location_rows[0]["object"], "place")

    def test_concept_explanation_uses_passage_level_subject(self):
        content = "Meditation means steady remembrance."
        passage = {"id": "p:concept", "section_type": "purport", "content": content,
                   "url": "https://example.test/concept", "edition_id": "edition:test",
                   "text_sha256": sha(content), "reference": "TEST 3"}
        start = content.index("Meditation")
        mentions = [{"entity_id": "meditation", "status": "resolved", "surface": "Meditation",
                     "span": [start, start + len("Meditation")]}]
        rows = DeterministicContextualProvider().extract(
            passage, mentions, {"meditation": "PhilosophicalConcept"}, [])
        concept_rows = [row for row in rows if row["predicate"] == "EXPLAINS_CONCEPT"]
        self.assertTrue(concept_rows)
        self.assertEqual(concept_rows[0]["subject"], passage["id"])
        self.assertEqual(concept_rows[0]["object"], "meditation")


if __name__ == "__main__":
    unittest.main()
