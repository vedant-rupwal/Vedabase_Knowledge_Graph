import json
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import storage_catalog


class StorageCatalogTests(unittest.TestCase):
    def test_build_and_verify_catalog(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "corpus").mkdir()
            (root / "graph").mkdir()
            (root / "registry").mkdir()
            (root / "ontology.json").write_text("{}\n", encoding="utf-8")
            (root / "corpus" / "passages.jsonl").write_text("{}\n", encoding="utf-8")
            (root / "registry" / "accepted.jsonl").write_text("{}\n", encoding="utf-8")
            (root / "registry" / "candidates.jsonl").write_text("{}\n", encoding="utf-8")
            (root / "graph" / "manifest.json").write_text(json.dumps({"ok": True}), encoding="utf-8")
            (root / "graph" / "entities.jsonl").write_text("{}\n", encoding="utf-8")
            (root / "graph" / "assertions.jsonl").write_text("{}\n", encoding="utf-8")
            cache = root / "cache"
            cache.mkdir()
            validation = cache / "validation"
            validation.mkdir()
            view = sqlite3.connect(str(validation / "passages.sqlite3"))
            view.execute("CREATE TABLE passages(id TEXT)")
            view.execute("CREATE TABLE metadata(key TEXT, value TEXT)")
            source_hash = __import__("hashlib").sha256((root / "corpus" / "passages.jsonl").read_bytes()).hexdigest()
            view.execute("INSERT INTO passages VALUES ('p')")
            view.execute("INSERT INTO metadata VALUES ('source_sha256', ?)", (source_hash,))
            view.commit()
            view.close()
            with patch.object(storage_catalog, "ROOT", root), \
                 patch.object(storage_catalog, "CATALOG_PATH", cache / "storage_catalog.sqlite3"), \
                 patch.object(storage_catalog, "REPORT_PATH", root / "reports" / "storage_catalog.json"):
                built = storage_catalog.build(hash_mode="all")
                self.assertGreaterEqual(built["artifact_count"], 7)
                self.assertGreaterEqual(built["dependency_count"], 1)
                self.assertEqual(built["sqlite_views"][0]["status"], "passed")
                checked = storage_catalog.verify()
                self.assertEqual(checked["status"], "passed")
                self.assertEqual(checked["sqlite_views"][0]["row_count"], 1)
                connection = sqlite3.connect(str(cache / "storage_catalog.sqlite3"))
                self.assertGreater(connection.execute("SELECT COUNT(*) FROM dependencies").fetchone()[0], 0)
                connection.close()
                (root / "ontology.json").write_text("{\"changed\":true}\n", encoding="utf-8")
                changed = storage_catalog.verify()
                self.assertEqual(changed["status"], "changed")
                self.assertIn("ontology.json", changed["changed"])


if __name__ == "__main__":
    unittest.main()
