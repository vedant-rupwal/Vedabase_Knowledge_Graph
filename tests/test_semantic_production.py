import unittest

from pipeline import sha
from semantic_production import (_evidence_valid, _find_local_hypothesis_evidence,
                                 _fold, _infer_entity_type, _unknown_entity_candidates)


class SemanticProductionHelpersTests(unittest.TestCase):
    def test_fold_is_diacritic_and_case_insensitive(self):
        self.assertEqual(_fold("Śrī Kṛṣṇa"), "sri krsna")

    def test_evidence_requires_exact_quote_and_hash(self):
        content = "Arjuna, the son of Pāṇḍu"
        passage = {"content": content, "text_sha256": sha(content)}
        mention = {"span": [0, len(content)], "quote": content, "text_sha256": passage["text_sha256"]}
        self.assertEqual(_evidence_valid(mention, passage), (True, "exact_span_and_hash"))
        mention["quote"] = "Arjuna"
        self.assertEqual(_evidence_valid(mention, passage), (False, "quote_mismatch"))
        mention["quote"] = ""
        self.assertEqual(_evidence_valid(mention, passage), (False, "quote_empty"))
        mention["quote"] = content
        mention.pop("text_sha256")
        self.assertEqual(_evidence_valid(mention, passage), (False, "source_hash_missing"))

    def test_personality_location_context_is_not_person_identity(self):
        evidence = {"quote": "Goloka", "context_excerpt": "Goloka is the spiritual planet, the highest realm."}
        self.assertEqual(_infer_entity_type({"target_entity_type": "Personality", "canonical_name": "Goloka"}, evidence)[0], "Place")
        unrelated = {"quote": "Arjuna", "context_excerpt": "Arjuna went to a forest to meet his companions."}
        self.assertEqual(_infer_entity_type({"target_entity_type": "Personality", "canonical_name": "Arjuna"}, unrelated)[0], "Personality")

    def test_hypothesis_does_not_reverse_asymmetric_parent_relation(self):
        content = "Arjuna is the son of Pāṇḍu."
        passage = {"id": "p1", "content": content, "text_sha256": sha(content), "section_type": "translation"}
        span = [0, len(content)]
        candidate = {
            "id": "candidate:child",
            "predicate": "PARENT_OF",
            "source_passage_id": "p1",
            "evidence": {"span": span, "quote": content, "text_sha256": passage["text_sha256"]},
            "qualifiers": {"subject_surface": "Arjuna", "object_surface": "Pāṇḍu"},
        }
        edge = {"subject": "P", "predicate": "PARENT_OF", "object": "A"}
        labels = {"P": {"label": "Pāṇḍu", "aliases": []}, "A": {"label": "Arjuna", "aliases": []}}
        status, evidence = _find_local_hypothesis_evidence(
            edge, labels, {"P": {"canonical_name": "Pāṇḍu"}, "A": {"canonical_name": "Arjuna"}},
            {"pandu": {"p1"}, "arjuna": {"p1"}}, {"p1": passage},
            {("arjuna", "PARENT_OF", "pandu"): [candidate]},
        )
        self.assertNotEqual(status, "supported_candidate")
        self.assertEqual(evidence[0]["local_evidence_status"], "cooccurrence_only")

    def test_hypothesis_rejects_candidate_evidence_from_another_passage(self):
        content_one = "Arjuna is the son of Pāṇḍu."
        content_two = "Arjuna met Pāṇḍu at the camp."
        p1 = {"id": "p1", "content": content_one, "text_sha256": sha(content_one), "section_type": "translation"}
        p2 = {"id": "p2", "content": content_two, "text_sha256": sha(content_two), "section_type": "translation"}
        candidate = {
            "id": "candidate:wrong-passage",
            "predicate": "PARENT_OF",
            "source_passage_id": "p1",
            "evidence": {"span": [0, len(content_one)], "quote": content_one, "text_sha256": p1["text_sha256"]},
            "qualifiers": {"subject_surface": "Pāṇḍu", "object_surface": "Arjuna"},
        }
        edge = {"subject": "P", "predicate": "PARENT_OF", "object": "A"}
        labels = {"P": {"label": "Pāṇḍu", "aliases": []}, "A": {"label": "Arjuna", "aliases": []}}
        status, evidence = _find_local_hypothesis_evidence(
            edge, labels, {"P": {"canonical_name": "Pāṇḍu"}, "A": {"canonical_name": "Arjuna"}},
            {"pandu": {"p2"}, "arjuna": {"p2"}}, {"p2": p2},
            {("pandu", "PARENT_OF", "arjuna"): [candidate]},
        )
        self.assertEqual(status, "ambiguous_cooccurrence")
        self.assertNotIn("candidate_exact_pattern", {row.get("local_evidence_status") for row in evidence})

    def test_unknown_appositive_rejects_lowercase_prose(self):
        passage = {
            "id": "passage:test",
            "url": "https://vedabase.io/en/library/bg/1/1/",
            "section_type": "translation",
            "text_sha256": "hash",
            "content": "When the son of Kuntī, Arjuna, spoke, the son of Manu was mentioned.",
        }
        rows = _unknown_entity_candidates(passage, [], {"kunti", "arjuna", "manu"})
        self.assertEqual(rows, [])


if __name__ == "__main__":
    unittest.main()
