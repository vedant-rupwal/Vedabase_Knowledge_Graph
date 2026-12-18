import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import hf_space_semantic as hf_space


class _Response:
    status_code = 200
    headers = {"x-ratelimit-remaining-requests": "9"}

    def raise_for_status(self):
        return None

    def json(self):
        return {
            "choices": [{"message": {"content": json.dumps({"results": [{
                "passage_id": "p1", "relationships": [], "entities": [], "events": []
            }]})}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 12, "total_tokens": 22},
        }


class _Session:
    def __init__(self):
        self.calls = []

    def post(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return _Response()


class HFSpaceProviderTests(unittest.TestCase):
    def test_authenticated_batch_is_cached_and_uses_schema(self):
        content = "Narada spoke to Vyasa, the son of Parashara."
        item = {"passage": {"id": "p1", "content": content,
                             "text_sha256": hf_space.sha(content), "section_type": "translation"},
                "candidate": {"id": "candidate:p1"}}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            session = _Session()
            with patch.dict(os.environ, {
                "HF_SPACE_URL": "https://example-space.hf.space",
                "HF_SPACE_API_KEY": "test-only-placeholder",
            }, clear=False), patch.object(hf_space, "RESPONSE_ROOT", root / "responses"), \
                    patch.object(hf_space, "CHECKPOINT_PATH", root / "checkpoint.json"), \
                    patch.object(hf_space, "LEDGER_PATH", root / "ledger.jsonl"):
                provider = hf_space.HFSpaceProvider(session=session, batch_size=1)
                first = provider.extract_batch([item], remote_authorized=True)
                second = provider.extract_batch([item], remote_authorized=True)
        self.assertEqual(len(session.calls), 1)
        self.assertEqual(first[0]["parse_status"], "structured_json")
        self.assertTrue(second[0]["cache_hit"])
        body = session.calls[0][1]["json"]
        self.assertIn(content, body["messages"][1]["content"])
        self.assertIn("response_format", body)

    def test_default_gate_blocks_without_authorization(self):
        provider = hf_space.HFSpaceProvider(session=_Session())
        row = provider.extract_batch([{"passage": {"id": "p1", "text_sha256": "hash"}}])[0]
        self.assertEqual(row["status"], "blocked_remote_processing_not_authorized")
        self.assertFalse(row["external_transmission"])


if __name__ == "__main__":
    unittest.main()
