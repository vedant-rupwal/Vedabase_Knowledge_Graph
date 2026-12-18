import tempfile
import unittest
from pathlib import Path

from portable_worker import (
    CheckpointMismatch,
    RemoteAuthorizationError,
    TASK_SCHEMA_VERSION,
    PROMPT_VERSION,
    build_task_manifest,
    compact_schema,
    checkpoint_config,
    load_or_create_checkpoint,
    make_synthetic_tasks,
    manifest_fingerprint,
    run_portable_batches,
    schema_fingerprint,
    task_identity,
    validate_batch_response,
    validate_task_manifest,
)


SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "results": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "passage_id": {"type": "string"},
                "entities": {"type": "array"},
                "relationships": {"type": "array"},
                "events": {"type": "array"},
            },
            "required": ["passage_id", "entities", "relationships", "events"],
        }},
    },
    "required": ["results"],
}


class PortableWorkerTests(unittest.TestCase):
    def test_synthetic_tasks_are_available_without_task_file(self):
        tasks = build_task_manifest(None, allow_remote_corpus=False, synthetic_only=True)
        self.assertGreaterEqual(len(tasks), 6)
        self.assertTrue(all(task["source_text_included"] for task in tasks))

    def test_canonical_tasks_require_per_task_authorization(self):
        task = dict(make_synthetic_tasks()[0])
        task.update({"task_id": "task:canonical", "passage_id": "passage:1",
                     "section_type": "translation", "remote_processing_authorized": False})
        with self.assertRaises(RemoteAuthorizationError):
            validate_task_manifest([task], allow_remote_corpus=True)

    def test_hash_mismatch_is_rejected_before_processing(self):
        task = dict(make_synthetic_tasks()[0])
        task["source_hash"] = "wrong"
        with self.assertRaises(ValueError):
            validate_task_manifest([task], allow_remote_corpus=False)

    def test_missing_result_is_incomplete_not_empty(self):
        tasks = make_synthetic_tasks()[:2]
        result = validate_batch_response({"results": [{
            "passage_id": tasks[0]["passage_id"], "entities": [], "relationships": [], "events": [],
        }]}, tasks, schema=SCHEMA)
        self.assertEqual(result[tasks[0]["task_id"]]["execution_status"], "completed")
        self.assertEqual(result[tasks[1]["task_id"]]["execution_status"], "incomplete")
        self.assertEqual(result[tasks[1]["task_id"]]["error"], "missing_result")

    def test_unexpected_passage_result_is_not_accepted(self):
        task = make_synthetic_tasks()[:1]
        result = validate_batch_response({"results": [{
            "passage_id": "unexpected", "entities": [], "relationships": [], "events": [],
        }]}, task, schema=SCHEMA)
        self.assertEqual(result[task[0]["task_id"]]["execution_status"], "incomplete")
        self.assertEqual(result[task[0]["task_id"]]["error"], "unexpected_passage_result")

    def test_checkpoint_binds_manifest_and_generation_config(self):
        tasks = make_synthetic_tasks()[:1]
        config = checkpoint_config(tasks=tasks, model_id="m", batch_size=1,
                                   generation_config={"temperature": 0}, prompt_version=PROMPT_VERSION,
                                   schema_fp=schema_fingerprint(SCHEMA), ontology_fp="o")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "checkpoint.json"
            load_or_create_checkpoint(path, config)
            changed = dict(config)
            changed["batch_size"] = 2
            with self.assertRaises(CheckpointMismatch):
                load_or_create_checkpoint(path, changed)

    def test_batch_size_is_part_of_task_identity(self):
        task = make_synthetic_tasks()[0]
        fp = schema_fingerprint(SCHEMA)
        one = task_identity(task, model_id="m", batch_size=1, generation_config={},
                            prompt_version=PROMPT_VERSION, schema_fp=fp, ontology_fp="o")
        two = task_identity(task, model_id="m", batch_size=2, generation_config={},
                            prompt_version=PROMPT_VERSION, schema_fp=fp, ontology_fp="o")
        self.assertNotEqual(one, two)

    def test_compact_schema_preserves_required_contract(self):
        compact = compact_schema({**SCHEMA, "title": "verbose", "description": "presentation"})
        self.assertEqual(compact["required"], SCHEMA["required"])
        self.assertNotIn("title", compact)
        self.assertNotIn("description", compact)

    def test_failed_worker_rows_remain_retryable(self):
        tasks = make_synthetic_tasks()[:2]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            calls = []

            def fail(_batch, _config):
                calls.append(True)
                raise RuntimeError("synthetic failure")

            report = run_portable_batches(
                tasks, infer=fail, result_file=root / "results.jsonl",
                checkpoint_file=root / "checkpoint.json", model_id="m", batch_size=2,
                schema=SCHEMA, generation_config={}, allow_remote_corpus=False)
            self.assertEqual(report["completed"], 0)
            self.assertEqual(report["retryable"], 2)
            self.assertEqual(len(calls), 1)

    def test_successful_results_are_isolated_and_checkpointed(self):
        tasks = make_synthetic_tasks()[:2]

        def infer(batch, _config):
            return {"results": [{"passage_id": task["passage_id"], "entities": [],
                                  "relationships": [], "events": []} for task in batch]}

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report = run_portable_batches(
                tasks, infer=infer, result_file=root / "results.jsonl",
                checkpoint_file=root / "checkpoint.json", model_id="m", batch_size=2,
                schema=SCHEMA, generation_config={}, allow_remote_corpus=False)
            self.assertEqual(report["completed"], 2)
            rows = [line for line in (root / "results.jsonl").read_text(encoding="utf-8").splitlines() if line]
            self.assertEqual(len(rows), 2)


if __name__ == "__main__":
    unittest.main()
