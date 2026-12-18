import unittest

from incremental_seed_discovery import _merge_records, _select_delta


class IncrementalSeedSelectionTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            {"id": "p:unchanged", "content": "same", "text_sha256": "same-hash"},
            {"id": "p:changed", "content": "new text", "text_sha256": "new-hash"},
            {"id": "p:new", "content": "new passage", "text_sha256": "new-passage-hash"},
        ]
        self.manifest = {
            "p:unchanged": {"passage_id": "p:unchanged", "text_sha256": "same-hash"},
            "p:changed": {"passage_id": "p:changed", "text_sha256": "old-hash"},
        }

    def test_changed_rows_are_blocked_by_default(self):
        result = _select_delta(self.rows, self.manifest, {})
        self.assertEqual([row["id"] for row in result["new"]], ["p:new"])
        self.assertEqual([row["id"] for row in result["changed"]], ["p:changed"])
        self.assertEqual([row["id"] for row in result["selected"]], ["p:new"])
        self.assertTrue(result["blocked_changed"])

    def test_changed_rows_can_be_explicitly_selected(self):
        result = _select_delta(self.rows, self.manifest, {}, allow_changed=True)
        self.assertEqual({row["id"] for row in result["selected"]}, {"p:new", "p:changed"})
        self.assertFalse(result["blocked_changed"])


class IncrementalSeedMergeTests(unittest.TestCase):
    def _delta(self):
        return [{
            "id": "candidate:test:one",
            "canonical_name": "Narada",
            "type": "Personality",
            "evidence_count": 2,
            "distinct_passage_count": 2,
            "book_slugs": ["bg"],
            "book_count": 1,
            "aliases": ["Narada"],
            "original_spellings": ["Narada"],
            "normalized_spellings": ["narada"],
            "discovery_methods": ["capitalized_phrase"],
            "supporting_source_mentions": [
                {"passage_id": "p:1", "span": [0, 6]},
                {"passage_id": "p:2", "span": [0, 6]},
            ],
        }]

    def test_new_record_counts_are_not_doubled(self):
        merged, added = _merge_records([], self._delta(), "run:1", "corpus:1")
        self.assertEqual(added, 1)
        self.assertEqual(merged[0]["evidence_count"], 2)
        self.assertEqual(merged[0]["distinct_passage_count"], 2)
        self.assertEqual(len(merged[0]["discovery_batches"]), 1)

    def test_retry_is_idempotent(self):
        first, _ = _merge_records([], self._delta(), "run:1", "corpus:1")
        second, added = _merge_records(first, self._delta(), "run:1", "corpus:1")
        self.assertEqual(added, 0)
        self.assertEqual(second, first)


if __name__ == "__main__":
    unittest.main()
