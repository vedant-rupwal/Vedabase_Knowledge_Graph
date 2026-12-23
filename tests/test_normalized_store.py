import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import normalized_store


class NormalizedStoreTests(unittest.TestCase):
    def test_build_verify_preserves_rows_and_deduplicates_text(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for relative in ("corpus", "graph", "cache", "reports"):
                (root / relative).mkdir()
            content = "Kṛṣṇa is the Supreme Personality of Godhead."
            text_sha = hashlib.sha256(content.encode("utf-8")).hexdigest()
            passages = [
                {"id": "p1", "content": content, "text_sha256": text_sha, "section_type": "prose"},
                {"id": "p2", "content": content, "text_sha256": text_sha, "section_type": "prose"},
            ]
            entities = [
                {"id": "e1", "label": "Kṛṣṇa", "type": "Personality"},
                {"id": "e2", "label": "Godhead", "type": "PhilosophicalConcept"},
            ]
            evidence = {"passage_id": "p1", "text_sha256": text_sha, "quote": content}
            assertions = [{
                "id": "a1", "subject": "e1", "predicate": "IS", "object": "e2",
                "source_passage_id": "p1", "evidence": evidence,
            }]
            provenance = [{"id": "prov1", "assertion_id": "a1", "passage_id": "p1"}]
            mentions = [{"id": "m1", "entity_id": "e1", "passage_id": "p1", "surface": "Kṛṣṇa"}]
            rows = {"corpus/passages.jsonl": passages, "graph/entities.jsonl": entities,
                    "graph/assertions.jsonl": assertions, "graph/provenance.jsonl": provenance,
                    "graph/mentions.jsonl": mentions}
            for relative, values in rows.items():
                path = root / relative
                path.write_text("\n".join(json.dumps(value, ensure_ascii=False) for value in values) + "\n", encoding="utf-8")
            db = root / "cache" / "normalized_graph.sqlite3"
            report = root / "reports" / "normalized_store.json"
            verification = root / "reports" / "normalized_store_verification.json"
            with patch.object(normalized_store, "ROOT", root), \
                 patch.object(normalized_store, "DB_PATH", db), \
                 patch.object(normalized_store, "REPORT_PATH", report), \
                 patch.object(normalized_store, "VERIFY_REPORT_PATH", verification):
                built = normalized_store.build(output=db)
                checked = normalized_store.verify(database=db)
            self.assertEqual(checked["status"], "passed")
            self.assertEqual(built["stats"]["passages"]["unique_texts"], 1)
            self.assertEqual(checked["database_counts"]["passages"], 2)
            connection = sqlite3.connect(str(db))
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM texts").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM evidence").fetchone()[0], 1)
            connection.close()


if __name__ == "__main__":
    unittest.main()
