import json
from pathlib import Path
import unittest

from relationship_reconciliation import CLASSIFICATIONS, _evidence_check


class HistoricalRelationshipReconciliationTests(unittest.TestCase):
    def test_classification_vocabulary_is_closed(self):
        self.assertEqual(
            CLASSIFICATIONS,
            {
                "supported_eligible",
                "evidence_changed",
                "endpoint_changed",
                "ontology_invalid",
                "missing_current_candidate",
                "publication_or_migration_defect",
            },
        )

    def test_exact_source_locator_is_required(self):
        passage = {
            "id": "p1",
            "content": "A is the father of B.",
            "text_sha256": "hash-p1",
        }
        candidate = {
            "source_passage_id": "p1",
            "evidence": {
                "passage_id": "p1",
                "text_sha256": "hash-p1",
                "span": [0, 21],
                "quote": "A is the father of B.",
            },
        }
        self.assertEqual(_evidence_check(candidate, {"p1": passage}), (True, None))
        changed = {**candidate, "evidence": {**candidate["evidence"], "quote": "A is not the father of B."}}
        valid, reason = _evidence_check(changed, {"p1": passage})
        self.assertFalse(valid)
        self.assertEqual(reason, "evidence_span_mismatch")

    def test_published_reconciliation_report_records_all_historical_rows(self):
        report_path = Path("reports/historical_relationship_reconciliation.json")
        if not report_path.exists():
            self.skipTest("reconciliation has not been run in this checkout")
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(report.get("historical_rows"), 29)
        self.assertEqual(report.get("classification_counts", {}).get("supported_eligible"), 29)
        self.assertTrue(report.get("unrelated_additions_do_not_remove_valid_approvals"))


if __name__ == "__main__":
    unittest.main()
