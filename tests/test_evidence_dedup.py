import unittest

from contextual_candidate_review import _evidence_rows, _normalize, _risk_for
from evidence_dedup import _canonical_without_method, _same_except_method


class EvidenceDedupTests(unittest.TestCase):
    def test_method_variants_share_canonical_payload(self):
        first = {"id": "e1", "candidate_id": "c1", "method": "synonym_term",
                 "passage_id": "p1", "span": [1, 3], "quote": "ab"}
        variant = dict(first, method="capitalized_phrase")
        self.assertTrue(_same_except_method(first, variant))
        self.assertEqual(_canonical_without_method(first), _canonical_without_method(variant))

    def test_method_change_is_not_a_payload_conflict(self):
        first = {"id": "e1", "candidate_id": "c1", "method": "synonym_term",
                 "quote": "ab"}
        changed = dict(first, quote="ac", method="capitalized_phrase")
        self.assertFalse(_same_except_method(first, changed))


class ContextualReviewTests(unittest.TestCase):
    def test_normalization_and_goloka_risk_rule(self):
        self.assertEqual(_normalize("Vedāṃtas"), "vedamtas")
        rule = _risk_for({"canonical_name": "Goloka", "type": "Personality"})
        self.assertEqual(rule["proposed_entity_type"], "Place")

    def test_evidence_rows_keep_exact_persisted_span_identity(self):
        candidate = {"id": "candidate:test", "supporting_source_mentions": [{
            "passage_id": "p1", "span": [2, 4], "quote": "ab", "text_sha256": "h",
            "section_type": "purport", "source_url": "https://example.test/p"}]}
        evidence_index = {("candidate:test", "p1", (2, 4), "ab", "h"): "evidence:test"}
        valid, invalid = _evidence_rows(candidate, evidence_index)
        self.assertEqual(len(valid), 1)
        self.assertEqual(valid[0]["evidence_id"], "evidence:test")
        self.assertEqual(invalid, [])


if __name__ == "__main__":
    unittest.main()
