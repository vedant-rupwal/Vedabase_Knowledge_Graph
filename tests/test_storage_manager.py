import gzip
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import storage_manager


class StorageManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "cache").mkdir()
        (self.root / "corpus").mkdir()
        (self.root / "graph" / ".previous").mkdir(parents=True)
        (self.root / "graph" / ".staging").mkdir(parents=True)
        self.root_patch = patch.object(storage_manager, "ROOT", self.root)
        self.policy_patch = patch.object(storage_manager, "POLICY_PATH", self.root / "config" / "storage_policy.json")
        self.history_patch = patch.object(storage_manager, "DEFAULT_CLEANUP_HISTORY_PATH", self.root / "reports" / "storage_cleanup_history.jsonl")
        self.root_patch.start()
        self.policy_patch.start()
        self.history_patch.start()
        (self.root / "config").mkdir()
        (self.root / "config" / "storage_policy.json").write_text(
            json.dumps({"snapshot_retention": {"rollback_snapshots": 1}, "staging_retention": {"max_age_hours": 24}}),
            encoding="utf-8",
        )

    def tearDown(self):
        self.policy_patch.stop()
        self.history_patch.stop()
        self.root_patch.stop()
        self.temp.cleanup()

    def test_lossless_source_compression_and_verification(self):
        raw = "<html>Śrī Kṛṣṇa</html>".encode("utf-8")
        digest = hashlib.sha256(raw).hexdigest()
        key = "a" * 64
        html = self.root / "cache" / f"{key}.html"
        html.write_bytes(raw)
        (self.root / "cache" / f"{key}.json").write_text(
            json.dumps({"url": "https://vedabase.io/en/library/bg/1/", "sha256": digest}),
            encoding="utf-8",
        )
        (self.root / "corpus" / "passages.jsonl").write_text(
            json.dumps({"source_kind": "direct_vedabase", "url": "https://vedabase.io/en/library/bg/1/", "raw_sha256": digest}) + "\n",
            encoding="utf-8",
        )
        entries = storage_manager._source_cache_entries()
        self.assertEqual(len(entries), 1)
        result = storage_manager._compress_entry(entries[0])
        self.assertEqual(result["status"], "compressed")
        self.assertFalse(html.exists())
        self.assertEqual(gzip.decompress((self.root / "cache" / f"{key}.html.gz").read_bytes()), raw)
        self.assertEqual(storage_manager.verify_source_cache()["status"], "passed")

    def test_snapshot_prune_preserves_protected_snapshot(self):
        old = self.root / "graph" / ".previous" / "build-old"
        new = self.root / "graph" / ".previous" / "build-new"
        old.mkdir()
        new.mkdir()
        (old / "x").write_bytes(b"old")
        (new / "x").write_bytes(b"new")
        preview = storage_manager.prune_graph_snapshots(keep=1, dry_run=True, protected=["build-new"])
        self.assertEqual(preview["candidate_bytes"], 3)
        self.assertTrue(old.exists())
        result = storage_manager.prune_graph_snapshots(keep=1, dry_run=False, protected=["build-new"])
        self.assertEqual(result["removed"], ["graph/.previous/build-old"])
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())

    def test_duplicate_report_is_hash_based(self):
        first = self.root / "one.jsonl"
        second = self.root / "two.jsonl"
        first.write_bytes(b"same")
        second.write_bytes(b"same")
        report = storage_manager._duplicate_report([first, second], self.root)
        self.assertEqual(report["duplicate_groups"], 1)
        self.assertEqual(report["reclaimable_bytes_if_one_copy_retained"], 4)

    def test_critical_budget_blocks_ingestion(self):
        critical = {
            "status": "critical",
            "ingestion_allowed": False,
            "project_gib": 12.1,
            "critical_threshold_gib": 12.0,
        }
        with patch.object(storage_manager, "budget_status", return_value=critical):
            with self.assertRaises(RuntimeError):
                storage_manager.assert_ingestion_allowed()

    def test_cleanup_history_receipt_is_append_only(self):
        history = self.root / "reports" / "storage_cleanup_history.jsonl"
        storage_manager._append_jsonl(history, {"generated_at": "a", "reclaimed_bytes": 3})
        storage_manager._append_jsonl(history, {"generated_at": "b", "reclaimed_bytes": 0})
        rows = [json.loads(line) for line in history.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([row["generated_at"] for row in rows], ["a", "b"])

    def test_repository_guard_classifies_generated_paths_without_mutation(self):
        self.assertTrue(storage_manager._is_generated_repository_path("graph/assertions.jsonl"))
        self.assertTrue(storage_manager._is_generated_repository_path("data/source_archive/pages/x.json.gz"))
        self.assertFalse(storage_manager._is_generated_repository_path("storage_manager.py"))
        self.assertTrue(storage_manager._is_generated_repository_path("reports"))
        self.assertFalse(storage_manager._is_generated_repository_path(".gitkeep"))

    def test_rebuildable_index_requires_retained_report(self):
        index = self.root / "cache" / "passage_overlap_audit.sqlite"
        report = self.root / "reports" / "passage_overlap_audit.json"
        report.parent.mkdir(parents=True)
        index.write_bytes(b"derived-index")
        report.write_text(json.dumps({
            "status": "complete",
            "passages_path": "corpus/passages.jsonl",
            "passage_count": 12,
        }), encoding="utf-8")
        rows = [row for row in storage_manager._rebuildable_index_entries() if row["kind"] == "passage_overlap_audit"]
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["eligible"])
        index.unlink()
        rows = [row for row in storage_manager._rebuildable_index_entries() if row["kind"] == "passage_overlap_audit"]
        self.assertFalse(rows[0]["eligible"])

    def test_repository_manifest_preserves_git_identity_and_missing_status(self):
        present = self.root / "graph" / "assertions.jsonl"
        present.write_text("{}\n", encoding="utf-8")
        output = self.root / "reports" / "repository_migration_manifest.jsonl"
        records = [
            {"path": "graph/assertions.jsonl", "mode": "100644", "git_blob_sha1": "abc", "stage": "0"},
            {"path": "cache/removed.html", "mode": "100644", "git_blob_sha1": "def", "stage": "0"},
        ]
        with patch.object(storage_manager, "_git_tracked_records", return_value=(records, None)):
            result = storage_manager.repository_manifest(output=output)
        rows = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(result["tracked_file_count"], 2)
        self.assertEqual(rows[0]["git_blob_sha1"], "abc")
        self.assertEqual(rows[0]["working_tree_status"], "present")
        self.assertEqual(rows[1]["working_tree_status"], "missing")
        self.assertEqual(result["missing_tracked_file_count"], 1)

    def test_exact_dedup_uses_hardlinks_without_removing_paths(self):
        first = self.root / "graph" / "current.jsonl"
        second = self.root / "graph" / ".previous" / "rollback.jsonl"
        second.parent.mkdir(parents=True, exist_ok=True)
        first.write_bytes(b"same graph bytes\n")
        second.write_bytes(first.read_bytes())
        with patch.object(storage_manager, "_integrity_report", return_value={"safe_for_derived_cleanup": True}):
            preview = storage_manager.deduplicate_exact_files()
            self.assertEqual(preview["groups_planned"], 1)
            result = storage_manager.deduplicate_exact_files(execute=True)
        self.assertEqual(result["status"], "deduplication_complete")
        self.assertEqual(first.read_bytes(), second.read_bytes())
        self.assertEqual(storage_manager._file_identity(first), storage_manager._file_identity(second))
        self.assertTrue(first.exists())
        self.assertTrue(second.exists())

    def test_allowlisted_derived_cache_duplicates_use_hardlinks(self):
        first = self.root / "cache" / "in_agent_semantic" / "chatgpt_recovery" / "reconciled_existing_results.jsonl"
        second = self.root / "cache" / "in_agent_semantic" / "chatgpt_recovery" / "results_001.jsonl"
        first.parent.mkdir(parents=True, exist_ok=True)
        first.write_bytes(b"recovered result snapshot\n")
        second.write_bytes(first.read_bytes())
        with patch.object(storage_manager, "_integrity_report", return_value={"safe_for_derived_cleanup": True}):
            preview = storage_manager.deduplicate_exact_files()
            self.assertEqual(preview["groups_planned"], 1)
            result = storage_manager.deduplicate_exact_files(execute=True)
        self.assertEqual(result["status"], "deduplication_complete")
        self.assertEqual(storage_manager._file_identity(first), storage_manager._file_identity(second))
        self.assertTrue(first.exists())
        self.assertTrue(second.exists())

    def test_retained_rollback_snapshot_is_restorable_read_only(self):
        snapshot = self.root / "graph" / ".previous" / "build-test"
        snapshot.mkdir(parents=True)
        for name, content in {
            "manifest.json": {"version": 1, "assertion_count": 0, "entity_count": 0},
            "build_checkpoint.json": {"status": "complete"},
            "entities.jsonl": {},
            "assertions.jsonl": {},
        }.items():
            path = snapshot / name
            path.write_text(json.dumps(content) if path.suffix == ".json" else "{}\n", encoding="utf-8")
        (self.root / "graph" / "publication.json").write_text(json.dumps({
            "status": "published_validated_snapshot",
            "snapshot_id": "build-test",
            "rollback_path": "graph/.previous/build-test",
        }), encoding="utf-8")
        result = storage_manager._rollback_snapshot_verification()
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["file_count"], 4)


if __name__ == "__main__":
    unittest.main()
