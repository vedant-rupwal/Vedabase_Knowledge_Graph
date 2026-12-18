"""Synthetic benchmark for a deployed HF Space inference endpoint.

The benchmark never reads the local corpus. It exits with a checkpointed
blocked report when the Space URL or API key is unavailable.
"""
from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any

import requests

from pipeline import sha, write_json


ROOT = Path(__file__).resolve().parent
REPORT_PATH = ROOT / "reports" / "hf_space_benchmark.json"
MODEL = os.environ.get("HF_SPACE_MODEL", "Qwen/Qwen2.5-3B-Instruct-GGUF:qwen2.5-3b-instruct-q4_k_m.gguf")

CASES = [
    {"id": "parent", "text": "Brahma is the father of Narada.",
     "expected": [["PARENT_OF", "Brahma", "Narada"]]},
    {"id": "unknown", "text": "Atri met an unknown sage named Devala.", "expected": []},
    {"id": "nested_genealogy", "text": "Narada spoke to Vyasa, the son of Parashara.",
     "expected": [["PARENT_OF", "Parashara", "Vyasa"]]},
    {"id": "negation", "text": "Ravana was not a devotee of Lord Siva.", "expected": []},
    {"id": "hypothetical", "text": "If Arjuna were the teacher of Karna, this would be hypothetical.", "expected": []},
    {"id": "reported_speech", "text": "The king said that Narada instructed him.", "expected": [["INSTRUCTS", "Narada", "king"]]},
    {"id": "multiple_entities", "text": "Brahma instructed Narada, and Narada taught Vyasa.",
     "expected": [["INSTRUCTS", "Brahma", "Narada"], ["TEACHER_OF", "Narada", "Vyasa"]]},
    {"id": "structured_json", "text": "Classify Kurukṣetra as a place and extract no unsupported relationship.", "expected": []},
]


def _normalise(value: Any) -> str:
    return str(value or "").strip().casefold()


def _endpoint() -> tuple[str | None, str | None]:
    return os.environ.get("HF_SPACE_URL", "").rstrip("/"), os.environ.get("HF_SPACE_API_KEY")


def run(timeout: float = 900.0) -> dict[str, Any]:
    url, api_key = _endpoint()
    report: dict[str, Any] = {
        "version": "hf-space-benchmark-v1", "model": MODEL, "cases": len(CASES),
        "external_transmission": False, "promotion_authorized": False,
        "comparison": {
            "groq_owner_reported": {"valid_structured_json": 6, "cases": 6,
                                     "correct_outcomes": 5, "expected_relationships": 4,
                                     "expected_relationships_discovered": 3,
                                     "false_positive_relationships": 0, "total_tokens": 2189}
        },
        "results": [], "precision": None, "recall": None,
        "structured_output_success_rate": None, "tokens_per_second": None,
        "latency_seconds": None, "peak_memory_mb": None,
    }
    if not url or not api_key:
        report.update({"status": "blocked_space_not_configured", "reason": "HF_SPACE_URL and HF_SPACE_API_KEY are required"})
        write_json(REPORT_PATH, report)
        return report
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    total_latency = 0.0
    structured = 0
    true_positive = 0
    false_positive = 0
    expected_total = sum(len(case["expected"]) for case in CASES)
    emitted_total = 0
    memories = []
    token_total = 0
    for case in CASES:
        schema = {
            "type": "object", "additionalProperties": False,
            "properties": {"results": {"type": "array", "items": {"type": "object"}}},
            "required": ["results"],
        }
        body = {
            "model": MODEL,
            "messages": [
                {"role": "system", "content": "Extract only explicit relationships. Return JSON only."},
                {"role": "user", "content": json.dumps({"passages": [{"passage_id": case["id"], "content": case["text"], "source_text_sha256": sha(case["text"])}]}, ensure_ascii=False)},
            ],
            "temperature": 0,
            "max_tokens": 512,
            "response_format": {"type": "json_schema", "json_schema": {"name": "benchmark", "strict": True, "schema": schema}},
        }
        started = time.perf_counter()
        try:
            response = requests.post(f"{url}/v1/chat/completions", headers=headers, json=body, timeout=timeout)
            elapsed = time.perf_counter() - started
            total_latency += elapsed
            response.raise_for_status()
            payload = response.json()
            choice = (payload.get("choices") or [{}])[0]
            content = (choice.get("message") or {}).get("content", "")
            parsed = json.loads(content)
            structured += 1
            usage = payload.get("usage") or {}
            token_total += int(usage.get("total_tokens", 0) or 0)
            x_resource = payload.get("x_resource") or {}
            if x_resource.get("rss_mb") is not None:
                memories.append(float(x_resource["rss_mb"]))
            emitted = []
            for row in parsed.get("results", []) if isinstance(parsed, dict) else []:
                for relation in row.get("relationships", []) if isinstance(row, dict) else []:
                    if relation.get("negated") or str(relation.get("modality", "asserted")).casefold() in {"hypothetical", "conditional", "speculative"}:
                        continue
                    emitted.append([
                        str(relation.get("predicate", "")).upper(),
                        str(relation.get("subject_surface", "")),
                        str(relation.get("object_surface", "")),
                    ])
            expected = {tuple([case["id"], *row]) for row in case["expected"]}
            actual = {(case["id"], *row) for row in emitted}
            true_positive += len(actual & expected)
            false_positive += len(actual - expected)
            emitted_total += len(actual)
            report["results"].append({"id": case["id"], "status": "complete", "structured": True,
                                      "latency_seconds": round(elapsed, 3), "usage": usage,
                                      "true_positive": len(actual & expected), "false_positive": len(actual - expected)})
        except Exception as exc:
            elapsed = time.perf_counter() - started
            total_latency += elapsed
            report["results"].append({"id": case["id"], "status": "failed", "structured": False,
                                      "latency_seconds": round(elapsed, 3), "error_type": type(exc).__name__})
    report.update({
        "status": "complete", "external_transmission": True,
        "structured_output_success_rate": round(structured / len(CASES), 6),
        "precision": round(true_positive / emitted_total, 6) if emitted_total else 0.0,
        "recall": round(true_positive / expected_total, 6) if expected_total else 0.0,
        "true_positive_relationships": true_positive, "false_positive_relationships": false_positive,
        "expected_relationships": expected_total, "emitted_relationships": emitted_total,
        "latency_seconds": round(total_latency / len(CASES), 3),
        "tokens_per_second": round(token_total / total_latency, 3) if total_latency and token_total else None,
        "peak_memory_mb": max(memories) if memories else None, "total_tokens": token_total,
        "source_text_policy": "synthetic benchmark only; no canonical corpus text",
    })
    write_json(REPORT_PATH, report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--timeout", type=float, default=900.0)
    print(json.dumps(run(timeout=parser.parse_args().timeout), ensure_ascii=True))
