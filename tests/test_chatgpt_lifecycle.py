import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import chatgpt_lifecycle


class ChatGPTLifecycleTests(unittest.TestCase):
    def test_receipt_is_append_only_and_reconciled(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            chat = root / "data" / "ChatGPT"
            chat.mkdir(parents=True)
            cache = root / "cache" / "task_exchange"
            cache.mkdir(parents=True)
            semantic = root / "cache" / "in_agent_semantic"
            semantic.mkdir(parents=True)
            task_id = "task:test:1"
            text_hash = hashlib.sha256(b"source").hexdigest()
            manifest = {"task_id": task_id, "source_hash": text_hash, "passage_id": "p"}
            reading = {"task_id": task_id, "source_hash": text_hash, "candidate_only": True}
            (chat / "chatgpt_batch1_1_manifest.jsonl").write_text(json.dumps(manifest) + "\n", encoding="utf-8")
            (chat / "chatgpt_batch1_1_readings.jsonl").write_text(json.dumps(reading) + "\n", encoding="utf-8")
            ledger = {"task_id": task_id, "validation_status": "valid", "execution_status": "completed"}
            (cache / "results.jsonl").write_text(json.dumps(ledger) + "\n", encoding="utf-8")
            (semantic / "task_ledger.jsonl").write_text(json.dumps({"task_id": task_id, "status": "completed"}) + "\n", encoding="utf-8")
            with patch.object(chatgpt_lifecycle, "ROOT", root), \
                 patch.object(chatgpt_lifecycle, "CHATGPT_ROOT", chat), \
                 patch.object(chatgpt_lifecycle, "RESULT_LEDGER", cache / "results.jsonl"), \
                 patch.object(chatgpt_lifecycle, "TASK_LEDGER", semantic / "task_ledger.jsonl"), \
                 patch.object(chatgpt_lifecycle, "RECEIPT_PATH", cache / "receipts.jsonl"), \
                 patch.object(chatgpt_lifecycle, "REPORT_PATH", root / "reports" / "report.json"):
                report = chatgpt_lifecycle.build_receipts()
                self.assertEqual(report["receipts_appended"], 1)
                self.assertEqual(report["state_counts"], {"RECONCILED": 1})
                second = chatgpt_lifecycle.build_receipts()
                self.assertEqual(second["receipts_appended"], 0)
                self.assertEqual(len((cache / "receipts.jsonl").read_text().splitlines()), 1)

    def test_archive_preserves_bundle_hashes_without_cleaning_sources(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            chat = root / "data" / "ChatGPT"
            chat.mkdir(parents=True)
            manifest = chat / "chatgpt_batch2_1_manifest.jsonl"
            readings = chat / "chatgpt_batch2_1_readings.jsonl"
            manifest.write_text('{"task_id":"t","source_hash":"h"}\n', encoding="utf-8")
            readings.write_text('{"task_id":"t","source_hash":"h","candidate_only":true}\n', encoding="utf-8")
            with patch.object(chatgpt_lifecycle, "ROOT", root), \
                 patch.object(chatgpt_lifecycle, "CHATGPT_ROOT", chat), \
                 patch.object(chatgpt_lifecycle, "ARCHIVE_ROOT", chat / "archive"), \
                 patch.object(chatgpt_lifecycle, "ARCHIVE_INDEX", chat / "archive" / "index.jsonl"):
                report = chatgpt_lifecycle.archive_batches()
                self.assertEqual(report["archived_batches"], 1)
                self.assertEqual(report["failure_count"], 0)
                self.assertTrue(manifest.exists())
                self.assertTrue(readings.exists())

    def test_receipt_builder_reconstructs_from_cleaned_archive(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            chat = root / "data" / "ChatGPT"
            chat.mkdir(parents=True)
            archive = chat / "archive"
            cache = root / "cache" / "task_exchange"
            cache.mkdir(parents=True)
            semantic = root / "cache" / "in_agent_semantic"
            semantic.mkdir(parents=True)
            task_id = "task:test:archived"
            source_hash = hashlib.sha256(b"source").hexdigest()
            manifest = chat / "chatgpt_batch3_1_manifest.jsonl"
            readings = chat / "chatgpt_batch3_1_readings.jsonl"
            manifest.write_text(json.dumps({"task_id": task_id, "source_hash": source_hash, "passage_id": "p"}) + "\n", encoding="utf-8")
            readings.write_text(json.dumps({"task_id": task_id, "source_hash": source_hash, "candidate_only": True}) + "\n", encoding="utf-8")
            (cache / "results.jsonl").write_text(json.dumps({"task_id": task_id, "validation_status": "valid", "execution_status": "completed"}) + "\n", encoding="utf-8")
            (semantic / "task_ledger.jsonl").write_text(json.dumps({"task_id": task_id, "status": "completed"}) + "\n", encoding="utf-8")
            receipt_path = cache / "receipts.jsonl"
            report_path = root / "reports" / "report.json"
            with patch.object(chatgpt_lifecycle, "ROOT", root), \
                 patch.object(chatgpt_lifecycle, "CHATGPT_ROOT", chat), \
                 patch.object(chatgpt_lifecycle, "RESULT_LEDGER", cache / "results.jsonl"), \
                 patch.object(chatgpt_lifecycle, "TASK_LEDGER", semantic / "task_ledger.jsonl"), \
                 patch.object(chatgpt_lifecycle, "RECEIPT_PATH", receipt_path), \
                 patch.object(chatgpt_lifecycle, "REPORT_PATH", report_path), \
                 patch.object(chatgpt_lifecycle, "ARCHIVE_ROOT", archive), \
                 patch.object(chatgpt_lifecycle, "ARCHIVE_INDEX", archive / "index.jsonl"):
                archived = chatgpt_lifecycle.archive_batches(execute=True, clean_working=True)
                self.assertEqual(archived["archived_batches"], 1)
                self.assertFalse(manifest.exists())
                self.assertFalse(readings.exists())
                rebuilt = chatgpt_lifecycle.build_receipts()
                self.assertEqual(rebuilt["state_counts"], {"RECONCILED": 1})
                self.assertEqual(rebuilt["receipts_appended"], 1)
                receipt = json.loads(receipt_path.read_text(encoding="utf-8").splitlines()[0])
                self.assertTrue(receipt["archive_backed"])
                self.assertEqual(receipt["manifest"], "data/ChatGPT/chatgpt_batch3_1_manifest.jsonl")
                rerun = chatgpt_lifecycle.archive_batches(execute=True, clean_working=True)
                self.assertEqual(rerun["archived_batches"], 1)
                self.assertEqual(rerun["retained_existing_batches"], 1)
                self.assertEqual(chatgpt_lifecycle.verify_archive()["status"], "passed")


if __name__ == "__main__":
    unittest.main()
