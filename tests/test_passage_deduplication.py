import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import passage_deduplication
import incremental_extraction


class PassageDeduplicationTests(unittest.TestCase):
    def _row(self, passage_id, *, source_order=1, source_kind="direct_vedabase"):
        return {
            "id": passage_id,
            "source_kind": source_kind,
            "url": "https://example.test/page",
            "work_id": "work:test",
            "edition_id": "edition:test",
            "language": "en",
            "canonical_ref": "chapter 1",
            "reference": "chapter 1",
            "section_type": "purport",
            "source_order": source_order,
            "title": "Test",
            "text_sha256": "text-hash",
            "raw_sha256": "raw-hash",
            "content": "same text",
        }

    def test_only_identical_source_locator_gets_alias(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            corpus = root / "corpus.jsonl"
            overlap = root / "overlap.json"
            aliases = root / "aliases.jsonl"
            report = root / "report.json"
            rows = [
                self._row("p:b"),
                self._row("p:a"),
                self._row("p:c", source_order=2),
                self._row("p:d", source_kind="existing_chromadb"),
            ]
            corpus.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            overlap.write_text(json.dumps({
                "exact_duplicate_groups": [["p:b", "p:a"], ["p:c", "p:d"]],
            }), encoding="utf-8")
            result = passage_deduplication.build_policy(
                corpus_path=corpus,
                overlap_report_path=overlap,
                alias_path=aliases,
                report_path=report,
            )
            self.assertEqual(result["status"], "passed")
            self.assertEqual(result["safe_alias_group_count"], 1)
            self.assertEqual(result["safe_alias_record_count"], 1)
            self.assertEqual(result["preserved_group_count"], 1)
            alias_rows = [json.loads(line) for line in aliases.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(alias_rows[0]["alias_id"], "p:b")
            self.assertEqual(alias_rows[0]["canonical_id"], "p:a")
            self.assertFalse(result["policy"]["corpus_modified"])
            self.assertFalse(result["policy"]["graph_modified"])

    def test_missing_group_fails_without_partial_aliases(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            corpus = root / "corpus.jsonl"
            overlap = root / "overlap.json"
            aliases = root / "aliases.jsonl"
            report = root / "report.json"
            corpus.write_text(json.dumps(self._row("p:a")) + "\n", encoding="utf-8")
            overlap.write_text(json.dumps({"exact_duplicate_groups": [["p:a", "p:missing"]]}), encoding="utf-8")
            result = passage_deduplication.build_policy(
                corpus_path=corpus,
                overlap_report_path=overlap,
                alias_path=aliases,
                report_path=report,
            )
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["missing_corpus_group_count"], 1)
            self.assertEqual(aliases.read_text(encoding="utf-8"), "")

    def test_alias_reuse_remaps_evidence_to_alias_passage(self):
        class DummyPipeline:
            @staticmethod
            def sha(value):
                return "digest-" + value

        record = {
            "dependencies": {"rule": "v1"},
            "content_sha256": "text-hash",
            "mentions": [{"id": "mention:old", "passage_id": "p:a", "entity_id": "entity:x",
                           "surface": "X", "span": [4, 5], "status": "resolved"}],
            "unresolved": [],
        }
        passage = {"id": "p:b", "text_sha256": "text-hash"}
        cloned = incremental_extraction._remap_reused_record(record, passage, "p:a", DummyPipeline)
        self.assertEqual(cloned["passage_id"], "p:b")
        self.assertEqual(cloned["reused_from_passage_id"], "p:a")
        self.assertEqual(cloned["mentions"][0]["passage_id"], "p:b")
        self.assertNotEqual(cloned["mentions"][0]["id"], "mention:old")
        self.assertEqual(cloned["extraction_status"], "complete_alias_reuse")

    def test_incremental_run_counts_alias_reuse(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            cache_root = root / "cache" / "extraction"
            alias_path = root / "registry" / "passage_aliases.jsonl"
            alias_path.parent.mkdir(parents=True)
            alias_path.write_text(json.dumps({
                "schema_version": "passage-deduplication-v1",
                "resolution": "deterministic_source_identity_alias",
                "alias_id": "p:alias",
                "canonical_id": "p:canonical",
            }) + "\n", encoding="utf-8")
            canonical = {"id": "p:canonical", "text_sha256": "same", "content": "plain", "section_type": "purport"}
            alias = {"id": "p:alias", "text_sha256": "same", "content": "plain", "section_type": "purport"}
            with patch.object(incremental_extraction, "ROOT", root), \
                 patch.object(incremental_extraction, "CACHE_ROOT", cache_root), \
                 patch.object(incremental_extraction, "CACHE_PATH", cache_root / "entity_mentions.jsonl"), \
                 patch.object(incremental_extraction, "MANIFEST_PATH", cache_root / "manifest.json"), \
                 patch.object(incremental_extraction, "PASSAGE_ALIAS_PATH", alias_path), \
                 patch("pipeline.seed_entities", return_value=([], {})):
                result = incremental_extraction.run(passages=[alias, canonical])
            self.assertEqual(result["alias_reused_passages"], 1)
            self.assertEqual(result["reprocessed_passages"], 1)
            self.assertEqual(result["passage_count"], 2)

    def test_unrelated_alias_registry_change_does_not_change_canonical_key(self):
        passage = {"id": "p:canonical", "text_sha256": "same"}
        old = {"ontology_sha256": "ontology", "extraction_rule_version": "v1"}
        new = {**old, "passage_alias_registry_sha256": "new-registry",
               "alias_resolution_version": "source-identity-alias-v1"}
        self.assertEqual(
            incremental_extraction._passage_cache_key(passage, old),
            incremental_extraction._passage_cache_key(passage, new),
        )
        self.assertNotEqual(
            incremental_extraction._passage_cache_key(passage, new, alias_target="p:other"),
            incremental_extraction._passage_cache_key(passage, new),
        )


if __name__ == "__main__":
    unittest.main()
