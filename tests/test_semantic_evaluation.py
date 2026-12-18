import unittest

from semantic_evaluation import _coverage_matrix, evaluate_records, evidence_check


class SemanticEvaluationTests(unittest.TestCase):
    def test_exact_evidence_locator(self):
        passages = {
            "p": {"id": "p", "content": "Brahma, the father of Narada", "text_sha256": ""}
        }
        passages["p"]["text_sha256"] = __import__("hashlib").sha256(
            passages["p"]["content"].encode("utf-8")
        ).hexdigest()
        evidence = {
            "passage_id": "p",
            "span": [0, 28],
            "quote": "Brahma, the father of Narada",
            "text_sha256": passages["p"]["text_sha256"],
        }
        self.assertTrue(evidence_check(evidence, passages)["valid"])

    def test_invalid_quote_is_rejected(self):
        passages = {"p": {"id": "p", "content": "A short passage", "text_sha256": "x"}}
        evidence = {"passage_id": "p", "span": [0, 7], "quote": "different"}
        self.assertFalse(evidence_check(evidence, passages)["valid"])

    def test_metrics_keep_qualified_recall_null(self):
        passages = {"p": {"id": "p", "content": "x", "text_sha256": ""}}
        rows = [
            {"label": "supports_candidate", "label_status": "provisional_source_inspection",
             "record": {"predicate": "PARENT_OF", "evidence": {"passage_id": "p"}}},
            {"label": "reject_as_written", "label_status": "preliminary_excerpt_triage",
             "record": {"predicate": "PARENT_OF", "evidence": {"passage_id": "p"}}},
            {"label": None, "label_status": "awaiting_qualified_review",
             "record": {"predicate": "INSTRUCTS", "evidence": {"passage_id": "p"}}},
        ]
        result = evaluate_records(rows, passages)
        self.assertEqual(result["counts"]["unlabeled"], 1)
        self.assertIsNone(result["qualified_recall"])
        self.assertEqual(result["preliminary_label_agreement"]["precision"], 0.5)

    def test_coverage_matrix_keeps_unlabeled_surfaces_explicit(self):
        passages = {"p": {"id": "p", "content": "x", "work_id": "work:w"}}
        rows = [{"label": None, "record": {"predicate": "PARENT_OF",
                  "evidence": {"passage_id": "p", "section_type": "translation"}}}]
        matrix = _coverage_matrix(rows, passages)
        self.assertEqual(matrix["books"]["source_books_in_intake"], 1)
        self.assertEqual(matrix["section_types"]["translation"]["count"], 1)
        self.assertEqual(matrix["events"]["labeled_in_this_intake"], 0)


if __name__ == "__main__":
    unittest.main()
