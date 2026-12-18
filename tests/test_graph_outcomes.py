import unittest

from graph_outcomes import _classify_predicate, _traversal_demo


class GraphOutcomeTests(unittest.TestCase):
    def test_relationship_classes_do_not_call_structure_semantic(self):
        self.assertEqual(_classify_predicate("PART_OF"), "structural")
        self.assertEqual(_classify_predicate("REFERS_TO"), "bibliographic")
        self.assertEqual(_classify_predicate("SPOKEN_BY"), "mention_attribution")
        self.assertEqual(_classify_predicate("DISCIPLE_OF"), "substantive_semantic")

    def test_traversal_preserves_candidate_evidence_and_prefers_personalities(self):
        rows = [
            {
                "id": "candidate:lineage",
                "subject": "entity:vedabase:lineage/group",
                "predicate": "CHILD_OF",
                "object": "entity:vedabase:personality/person",
                "review_status": "pending_review",
                "evidence": {"relation_phrase": "son of", "quote": "sons of a, son of b"},
                "source_passage_id": "passage:lineage",
                "verification_status": "candidate_evidence_and_ontology_valid",
            },
            {
                "id": "candidate:disciple",
                "subject": "entity:vedabase:personality/narada",
                "predicate": "DISCIPLE_OF",
                "object": "entity:vedabase:personality/krishna",
                "review_status": "pending_review",
                "evidence": {"relation_phrase": "disciple of", "quote": "Narada is the direct disciple of Krishna"},
                "source_passage_id": "passage:disciple",
                "verification_status": "candidate_evidence_and_ontology_valid",
            },
            {
                "id": "candidate:teacher",
                "subject": "entity:vedabase:personality/krishna",
                "predicate": "TEACHER_OF",
                "object": "entity:vedabase:personality/vedavyasa",
                "review_status": "pending_review",
                "evidence": {"relation_phrase": "spiritual master of", "quote": "Krishna is the spiritual master of Vyasa"},
                "source_passage_id": "passage:teacher",
                "verification_status": "candidate_evidence_and_ontology_valid",
            },
        ]
        report = _traversal_demo(rows)
        self.assertEqual(report["status"], "candidate_path_found")
        self.assertEqual([hop["predicate"] for hop in report["path"]["hops"]], ["DISCIPLE_OF", "TEACHER_OF"])
        self.assertTrue(all(hop["review_status"] == "pending_review" for hop in report["path"]["hops"]))
        self.assertEqual(report["path"]["hops"][0]["source_passage_id"], "passage:disciple")


if __name__ == "__main__":
    unittest.main()
