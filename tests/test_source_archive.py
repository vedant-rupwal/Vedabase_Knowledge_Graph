import json
import hashlib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import pipeline
import source_archive


class SourceArchiveTests(unittest.TestCase):
    def test_archive_verifies_and_replays_without_raw_html(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            cache = root / "cache"
            cache.mkdir()
            corpus = root / "corpus"
            corpus.mkdir()
            archive = root / "data" / "source_archive"
            pages = archive / "pages"
            key = source_archive.archive_key("https://vedabase.io/en/library/bg/2/13/")
            raw = b"<html><main><h1>Bhagavad-gita 2.13</h1></main></html>"
            raw_hash = hashlib.sha256(raw).hexdigest()
            (cache / f"{key}.html").write_bytes(raw)
            (cache / f"{key}.json").write_text(json.dumps({
                "url": "https://vedabase.io/en/library/bg/2/13/",
                "sha256": raw_hash,
                "retrieved_at": "2026-01-01T00:00:00+00:00",
            }), encoding="utf-8")
            text = "As the embodied soul continuously passes..."
            row = {
                "id": "passage:vedabase:bg:bg.2.13:translation",
                "url": "https://vedabase.io/en/library/bg/2/13/",
                "source_kind": "direct_vedabase",
                "source_order": 1,
                "work_id": "work:vedabase:bg",
                "edition_id": "edition:vedabase:bg:unknown",
                "title": "Bhagavad-gita 2.13",
                "section_type": "translation",
                "anchor": "translation",
                "content": text,
                "text_sha256": hashlib.sha256(text.encode()).hexdigest(),
                "raw_sha256": raw_hash,
                "parser_version": "test",
            }
            (corpus / "passages.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
            with patch.object(source_archive, "ROOT", root), \
                 patch.object(source_archive, "ARCHIVE_ROOT", archive), \
                 patch.object(source_archive, "PAGES_ROOT", pages), \
                 patch.object(source_archive, "INDEX_PATH", archive / "index.jsonl"), \
                 patch.object(source_archive, "MANIFEST_PATH", archive / "manifest.json"):
                built = source_archive.build_archive()
                self.assertEqual(built["archived_pages"], 1)
                verified = source_archive.verify_archive()
                self.assertEqual(verified["status"], "passed")
                self.assertEqual(verified["unique_raw_payloads"], 1)
                self.assertEqual(verified["duplicate_raw_payload_groups"], 0)
                self.assertEqual(verified["unique_extracted_payloads"], 1)
                self.assertEqual(verified["duplicate_extracted_payload_groups"], 0)
                payload = source_archive.load_archived_page(row["url"])
                self.assertIsNotNone(payload)
                self.assertIn(text, source_archive.render_archived_html(payload).decode())
                (cache / f"{key}.html").unlink()
                self.assertIsNotNone(source_archive.load_archived_page(row["url"]))
                fetcher = pipeline.Fetcher(archive_only=True)
                with patch.object(pipeline, "ROOT", root):
                    replayed, info = fetcher.get(row["url"])
                self.assertEqual(info["storage_format"], "extracted_archive")
                self.assertIn(text, replayed.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
