import unittest
import unicodedata
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pipeline
from pipeline import _evidence_check, coverage, source_ref_targets
from registry_expansion import MultiPatternMatcher, normalize_match_surface


class SourceReferenceTests(unittest.TestCase):
    def test_explicit_source_reference_is_split_and_resolved(self):
        value = "Śrīmad-Bhāgavatam 1.1.10; Bhagavad-gītā 4.3"
        rows = source_ref_targets(value)
        self.assertEqual([row["target_reference"] for row in rows], ["SB 1.1.10", "BG 4.3"])
        self.assertEqual([value[row["span"][0]:row["span"][1]] for row in rows],
                         ["Śrīmad-Bhāgavatam 1.1.10", "Bhagavad-gītā 4.3"])

    def test_unknown_source_reference_does_not_become_edge(self):
        self.assertEqual(source_ref_targets("Unknown Work 1.2"), [])


class EvidenceTests(unittest.TestCase):
    def test_structured_metadata_span_is_validated(self):
        passage = {"id": "p", "section_type": "purport", "url": "https://example.test/p",
                   "edition_id": "edition:x", "text_sha256": "hash",
                   "anchor": "a", "source_ref": "Bhagavad-gītā 3.9", "content": "text"}
        assertion = {"predicate": "REFERS_TO", "evidence": {
            "edition_id": "edition:x", "text_sha256": "hash", "metadata_field": "source_ref",
            "source_ref": "Bhagavad-gītā 3.9", "span": [0, 17],
            "quote": "Bhagavad-gītā 3.9"}}
        result = _evidence_check(assertion, passage)
        self.assertTrue(result["valid"])

    def test_coverage_distinguishes_queue_closure_from_full_completion(self):
        report = coverage()
        self.assertEqual(report["catalog_works"], 27)
        self.assertIn("works_navigation_closed", report)
        self.assertEqual(report["works_fully_processed"], 0)
        self.assertIn("completion_policy", report)
        self.assertTrue(any(row.get("queue_exhausted") for row in report["work_outcomes"]))


class UnicodeMatcherTests(unittest.TestCase):
    def _single_match(self, pattern, text):
        matches = MultiPatternMatcher([(pattern, "test")]).finditer(text)
        self.assertEqual(len(matches), 1)
        return matches[0]

    def test_composed_and_decomposed_iast_share_a_match_key(self):
        composed = "Kṛṣṇa"
        decomposed = unicodedata.normalize("NFD", composed)
        self.assertEqual(normalize_match_surface(composed), "krisna")
        self.assertEqual(normalize_match_surface(decomposed), "krisna")
        for pattern, text in ((composed, decomposed), (decomposed, composed)):
            match = self._single_match(pattern, "xx " + text + " yy")
            self.assertEqual(match["start"], 3)
            self.assertEqual(match["end"], 3 + len(text))

    def test_common_roman_spelling_matches_iast(self):
        text = "Kṛṣṇa"
        for pattern in ("Krishna", "Krsna"):
            match = self._single_match(pattern, "xx " + text + " yy")
            self.assertEqual((match["start"], match["end"]), (3, 3 + len(text)))

    def test_devanagari_and_bengali_offsets_are_preserved(self):
        for value in ("कृष्ण", "কৃষ্ণ"):
            text = "xx " + value + " yy"
            match = self._single_match(value, text)
            self.assertEqual((match["start"], match["end"]), (3, 3 + len(value)))
            self.assertEqual(text[match["start"]:match["end"]], value)


class CrawlCheckpointTests(unittest.TestCase):
    def _single_match(self, pattern, text):
        matches = MultiPatternMatcher([(pattern, "test")]).finditer(text)
        self.assertEqual(len(matches), 1)
        return matches[0]

    def test_append_delta_replays_idempotently(self):
        with TemporaryDirectory() as directory:
            delta = Path(directory) / "crawl_delta.jsonl"
            with patch.object(pipeline, "Crawl_DELTA_PATH", delta):
                pipeline._append_crawl_delta([
                    {"kind": "passage", "record": {"id": "p", "content": "text"}},
                    {"kind": "hierarchy", "record": {"url": "u", "id": "h"}},
                ])
                passages, hierarchy = {}, {}
                with patch.object(pipeline, "write_jsonl"):
                    report = pipeline._recover_crawl_delta(passages, hierarchy)
                self.assertEqual(report["records"], 2)
                self.assertEqual(passages["p"]["content"], "text")
                self.assertEqual(hierarchy["u"]["id"], "h")
                self.assertFalse(delta.exists())

    def test_hyphen_and_space_compounds_match_without_losing_offsets(self):
        pattern = "Śrīla-Prabhupāda"
        text = "xx Śrīla Prabhupāda yy"
        match = self._single_match(pattern, text)
        self.assertEqual((match["start"], match["end"]), (3, 3 + len("Śrīla Prabhupāda")))
        self.assertEqual(text[match["start"]:match["end"]], "Śrīla Prabhupāda")


if __name__ == "__main__":
    unittest.main()
