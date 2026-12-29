import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import registry_expansion


class RegistryCompatibilityLinkTests(unittest.TestCase):
    def test_matching_candidate_snapshots_share_inode_after_atomic_writes(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            candidates = root / "registry" / "candidates.jsonl"
            normalized = root / "registry" / "normalized_candidates.jsonl"
            files = dict(registry_expansion.REGISTRY_FILES)
            files["candidates"] = candidates
            files["normalized_candidates"] = normalized
            rows = [{"id": "candidate:1", "name": "Nārada"}]
            with patch.object(registry_expansion, "REGISTRY_FILES", files):
                registry_expansion.write_jsonl(candidates, rows)
                registry_expansion.write_jsonl(normalized, rows)
                self.assertEqual(candidates.stat().st_ino, normalized.stat().st_ino)
                registry_expansion.write_jsonl(candidates, [{"id": "candidate:2", "name": "Vyāsa"}])
                self.assertNotEqual(candidates.stat().st_ino, normalized.stat().st_ino)
                self.assertIn("candidate:1", normalized.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
