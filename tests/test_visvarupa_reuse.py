import unittest

import visvarupa_reuse as reuse


class VisvarupaReuseTests(unittest.TestCase):
    def test_match_key_preserves_collisions_as_comparison_only(self):
        self.assertEqual(reuse.upstream_match_key("Bhīṣma"), reuse.upstream_match_key("Bhishma"))
        self.assertEqual(reuse.upstream_match_key("Kṛṣṇa"), reuse.upstream_match_key("Krishna"))
        self.assertTrue(reuse.upstream_match_key("Kṛṣṇa"))

    def test_source_inventory_records_licenses_and_non_import_policy(self):
        inventory = reuse.source_inventory()
        self.assertGreaterEqual(inventory["pack_count"], 9)
        self.assertEqual(inventory["code_license"]["license"], "MIT")
        self.assertGreater(inventory["totals"]["alias_entities_examined"], 3000)
        self.assertGreater(inventory["totals"]["edge_records_examined_for_inventory_only"], 0)
        self.assertFalse(inventory["relationship_import_policy"].startswith("Import"))

    def test_crosswalk_does_not_claim_unmapped_predicates_are_accepted(self):
        crosswalk = reuse.ontology_crosswalk()
        rows = {row["upstream"]: row for row in crosswalk["predicates"]}
        self.assertEqual(rows["ADDRESSED_TO"]["status"], "candidate-only")
        self.assertEqual(rows["VOW_TAKEN"]["status"], "candidate-only")
        self.assertIn("OCCURRED_AT", rows["OCCURS_AT"]["target"])

    def test_reconciliation_artifact_is_provenance_bound(self):
        report = reuse._read_json(reuse.REPORTS_ROOT / "visvarupa_entity_reconciliation.json", {}) or {}
        self.assertEqual(report.get("upstream_relationships_imported"), False)
        self.assertTrue((reuse.REGISTRY_ROOT / "upstream_reconciliation.jsonl").exists())
        self.assertGreater(report.get("counts", {}).get("upstream_entities_examined", 0), 3000)
        checkpoint = reuse._read_json(reuse.REPORTS_ROOT / "visvarupa_reuse_checkpoint.json", {}) or {}
        self.assertEqual(checkpoint.get("upstream_modified"), False)
        self.assertEqual(checkpoint.get("promotion_performed"), False)


if __name__ == "__main__":
    unittest.main()
