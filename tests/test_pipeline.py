import unittest
import json
import unicodedata
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pipeline
import storage_manager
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
        # The source catalog is authoritative and can grow as newly acquired
        # works are reconciled; assert against the current inventory rather
        # than a historical 27-work pilot denominator.
        inventory = json.loads((pipeline.ROOT / "inventory.json").read_text(encoding="utf-8"))
        self.assertEqual(report["catalog_works"], len(inventory.get("works", [])))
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


    def test_graph_publication_prefers_hardlinked_rollback(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            graph = root / "graph"
            stage = graph / ".staging" / "build-test"
            stage.mkdir(parents=True)
            (graph / "entities.jsonl").write_bytes(b"old graph\n")
            (stage / "entities.jsonl").write_bytes(b"new graph\n")
            with patch.object(pipeline, "ROOT", root), patch.object(storage_manager, "ROOT", root):
                result = pipeline._publish_graph_stage(stage, graph)
            rollback = graph / ".previous" / "build-test" / "entities.jsonl"
            self.assertTrue(rollback.exists())
            self.assertEqual(rollback.read_bytes(), b"old graph\n")
            self.assertEqual((graph / "entities.jsonl").read_bytes(), b"new graph\n")
            self.assertEqual(result["rollback_storage"]["hardlinked_files"], 1)
            self.assertEqual(result["rollback_storage"]["copied_files"], 0)

    def test_graph_publication_reuses_byte_identical_artifact(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            graph = root / "graph"
            stage = graph / ".staging" / "build-test"
            stage.mkdir(parents=True)
            (graph / "entities.jsonl").write_bytes(b"same graph\n")
            (stage / "entities.jsonl").write_bytes(b"same graph\n")
            with patch.object(pipeline, "ROOT", root), patch.object(storage_manager, "ROOT", root):
                result = pipeline._publish_graph_stage(stage, graph)
            self.assertEqual(result["reused_file_count"], 1)
            self.assertEqual((graph / "entities.jsonl").read_bytes(), b"same graph\n")
            self.assertFalse(stage.exists())

    def test_resource_monitor_reports_peak_fields(self):
        monitor = pipeline._ResourceMonitor(interval_seconds=0.001)
        monitor.start()
        usage = monitor.stop()
        self.assertIn("peak_rss_mb", usage)
        self.assertIn("rss_before_mb", usage)
        self.assertIn("rss_after_mb", usage)

    def test_unpublished_build_does_not_mutate_current_validation_report(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            reports = root / "reports"
            reports.mkdir(parents=True)
            report_path = reports / "graph_validation.json"
            report_path.write_text('{"status":"current"}\n', encoding="utf-8")
            with patch.object(pipeline, "ROOT", root), \
                 patch.object(pipeline, "_build_impl", return_value={}) as build_impl:
                result = pipeline.build(publish=False, auto_source_cleanup=False)
            build_impl.assert_called_once_with(use_extraction_cache=False,
                                               force_extraction=False,
                                               auto_source_cleanup=False,
                                               publish=False)
            self.assertEqual(json.loads(report_path.read_text(encoding="utf-8"))["status"], "current")
            self.assertIn("resource_usage", result)

    def test_clean_compare_restores_incremental_checkpoint_without_publishing(self):
        import incremental_extraction

        with TemporaryDirectory() as directory:
            root = Path(directory)
            graph = root / "graph"
            (graph / "candidates").mkdir(parents=True)
            (graph / "review").mkdir(parents=True)
            (root / "reports").mkdir()
            names = (
                "entities.jsonl", "assertions.jsonl", "mentions.jsonl", "references.jsonl",
                "provenance.jsonl", "events.jsonl", "candidates/assertions.jsonl",
                "candidates/events.jsonl", "candidates/open_world_relationships.jsonl",
                "candidates/open_world_entities.jsonl", "review/unresolved_mentions.jsonl",
                "review/relationship_review_decisions.jsonl", "review/accepted_relationships.jsonl",
            )
            for index, name in enumerate(names):
                path = graph / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(f"artifact-{index}\n", encoding="utf-8")
            (graph / "manifest.json").write_text(json.dumps({"entity_count": 1}), encoding="utf-8")

            def fake_build(**kwargs):
                self.assertFalse(kwargs["publish"])
                stage = graph / ".staging" / "build-clean-test"
                for name in names:
                    target = stage / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes((graph / name).read_bytes())
                return {"publication": {"status": "validated_unpublished_stage"},
                        "staging_path": str(stage), "source_cleanup": {"status": "skipped"}}

            with patch.object(pipeline, "ROOT", root), \
                 patch.object(pipeline, "build", side_effect=fake_build) as build_mock, \
                 patch.object(incremental_extraction, "run", return_value={
                     "status": "incremental_extraction_complete", "reused_passages": 10,
                     "alias_reused_passages": 0, "reprocessed_passages": 0,
                     "runtime_seconds": 0.1}):
                result = pipeline.build_clean_compare()

            self.assertTrue(result["equivalent"])
            self.assertEqual(result["extraction_restore"]["reused_passages"], 10)
            self.assertEqual(build_mock.call_count, 1)
            self.assertFalse((graph / ".staging" / "build-clean-test").exists())

    def test_post_publication_cleanup_archives_then_purges_raw_payloads(self):
        import source_archive

        with TemporaryDirectory() as directory:
            root = Path(directory)
            cache = root / "cache"
            cache.mkdir(parents=True)
            raw = cache / "page.html"
            raw.write_bytes(b"raw html")

            def fake_cleanup(**kwargs):
                self.assertTrue(kwargs["execute"])
                self.assertTrue(kwargs["purge_source_cache"])
                raw.unlink()
                return {
                    "status": "cleanup_complete",
                    "actions": {"source_purge": [{"status": "removed_after_archive_verification"}]},
                    "reclaimed_bytes": 8,
                    "source_cache_verification": {"status": "passed", "failures": []},
                }

            with patch.object(pipeline, "ROOT", root), \
                 patch.object(source_archive, "build_archive", return_value={
                     "metadata_pages_seen": 1, "archived_pages": 1, "total_sections": 1,
                     "reused_pages": 0, "missing_payloads": [], "runtime_seconds": 0.01}), \
                 patch.object(source_archive, "verify_archive", return_value={
                     "status": "passed", "index_rows": 1, "corpus_correspondence_checked": 1,
                     "failure_count": 0, "runtime_seconds": 0.01}), \
                 patch("storage_manager._policy", return_value={
                     "source_cache": {"purge_raw_after_archive_verification": True}}), \
                 patch("storage_manager.cleanup", side_effect=fake_cleanup):
                result = pipeline._post_publication_source_cleanup()

            self.assertEqual(result["status"], "cleanup_complete")
            self.assertEqual(result["raw_payload_count_before"], 1)
            self.assertEqual(result["raw_payload_count_after"], 0)
            self.assertEqual(result["purged_payload_count"], 1)
            self.assertFalse(raw.exists())
            receipt = json.loads((root / "reports" / "storage_cleanup.json").read_text(encoding="utf-8"))
            self.assertEqual(receipt["status"], "cleanup_complete")
            self.assertEqual(receipt["reclaimed_bytes"], 8)

    def test_post_publication_cleanup_defers_when_archive_verification_fails(self):
        import source_archive

        with TemporaryDirectory() as directory:
            root = Path(directory)
            cache = root / "cache"
            cache.mkdir(parents=True)
            raw = cache / "page.html"
            raw.write_bytes(b"raw html")
            with patch.object(pipeline, "ROOT", root), \
                 patch.object(source_archive, "build_archive", return_value={"missing_payloads": []}), \
                 patch.object(source_archive, "verify_archive", return_value={
                     "status": "failed", "index_rows": 1, "corpus_correspondence_checked": 0,
                     "failure_count": 1, "runtime_seconds": 0.01}), \
                 patch("storage_manager._policy", return_value={
                     "source_cache": {"purge_raw_after_archive_verification": True}}), \
                 patch("storage_manager.cleanup") as cleanup_mock:
                result = pipeline._post_publication_source_cleanup()

            self.assertEqual(result["status"], "deferred")
            self.assertEqual(result["reason"], "source_archive_verification_failed")
            self.assertTrue(raw.exists())
            cleanup_mock.assert_not_called()

if __name__ == "__main__":
    unittest.main()
