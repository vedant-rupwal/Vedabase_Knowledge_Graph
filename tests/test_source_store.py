import hashlib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import source_store


class SourceStoreTests(unittest.TestCase):
    def test_transactional_page_commit_deduplicates_and_searches(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "source.sqlite3"
            content = "Krsna is the source of all spiritual knowledge."
            digest = hashlib.sha256(content.encode()).hexdigest()
            rows = [
                {"id": "passage:one", "url": "https://vedabase.io/en/library/bg/1/1/",
                 "work_id": "work:vedabase:bg", "edition_id": "edition:test",
                 "reference": "BG 1.1", "section_type": "translation", "source_order": 1,
                 "anchor": "translation", "language": "en", "raw_sha256": "raw",
                 "parser_version": "test", "source_kind": "direct_vedabase",
                 "content": content, "text_sha256": digest},
                {"id": "passage:two", "url": "https://vedabase.io/en/library/bg/1/1/",
                 "work_id": "work:vedabase:bg", "edition_id": "edition:test",
                 "reference": "BG 1.1", "section_type": "purport", "source_order": 2,
                 "anchor": "purport", "language": "en", "raw_sha256": "raw",
                 "parser_version": "test", "source_kind": "direct_vedabase",
                 "content": content, "text_sha256": digest},
            ]
            page = {"url": rows[0]["url"], "archive_key": "key", "work_id": "work:vedabase:bg",
                    "title": "BG 1.1", "page_type": "verse", "raw_sha256": "raw",
                    "retrieved_at": "now", "parser_version": "test",
                    "source_kind": "direct_vedabase", "status": "completed"}
            result = source_store.commit_page(page, rows, [{"url": "https://vedabase.io/en/library/bg/1/2/"}], path=path)
            self.assertEqual(result["passages"], 2)
            self.assertEqual(result["unique_content_added"], 1)
            self.assertEqual(result["duplicate_content_avoided"], 1)
            self.assertEqual(source_store.verify(path=path)["status"], "passed")
            self.assertEqual(source_store.get_passage("passage:one", path=path)["content"], content)
            hits = source_store.search("spiritual knowledge", path=path)
            self.assertEqual({hit["record_id"] for hit in hits}, {"passage:one", "passage:two"})


if __name__ == "__main__":
    unittest.main()
