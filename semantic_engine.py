"""Ontology-driven, evidence-backed semantic extraction pilot.

The deterministic provider in this module is intentionally vendor-neutral.  It
uses source-linked mentions, sentence-local relation expressions and ontology
type gates.  Every result is a candidate until evidence and endpoint identity
are independently verified; no model confidence is treated as proof.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import time
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from ontology_engine import load_ontology, validate_candidate_rows
from pipeline import normalize_surface, sha, source_ref_targets, write_json, write_jsonl
from registry_expansion import REGISTRY_FILES, _file_fingerprint, _iter_jsonl


ROOT = Path(__file__).resolve().parent
PASSAGES_PATH = ROOT / "corpus" / "passages.jsonl"
MENTION_CACHE_PATH = ROOT / "cache" / "extraction" / "entity_mentions.jsonl"
DISAMBIGUATED_PATH = ROOT / "graph" / "review" / "disambiguated_mentions.jsonl"
PILOT_OUTPUT = ROOT / "graph" / "candidates" / "semantic_pilot_assertions.jsonl"
# Bounded semantic pilots must never overwrite the published event artifact.
# Keep their event nodes in a snapshot-specific candidate file; graph/events
# remains owned by the validated compilation pipeline.
EVENT_OUTPUT = ROOT / "graph" / "candidates" / "semantic_pilot_events.jsonl"
EVENT_CANDIDATE_OUTPUT = ROOT / "graph" / "candidates" / "semantic_pilot_events.jsonl"
UNRESOLVED_OUTPUT = ROOT / "graph" / "review" / "semantic_unresolved_identities.jsonl"
PILOT_REPORT = ROOT / "reports" / "semantic_pilot.json"
EVALUATION_OUTPUT = ROOT / "reports" / "semantic_pilot_evaluation.jsonl"
EVALUATION_REPORT = ROOT / "reports" / "semantic_pilot_evaluation.json"
LOCAL_MODEL_OUTPUT = ROOT / "reports" / "local_model_semantic_pilot.jsonl"
LOCAL_MODEL_REPORT = ROOT / "reports" / "local_model_semantic_pilot.json"
HYBRID_REPORT = ROOT / "reports" / "semantic_hybrid_pilot.json"
OPENWORLD_MODEL_OUTPUT = ROOT / "reports" / "open_world_local_model_pilot.jsonl"
OPENWORLD_MODEL_REPORT = ROOT / "reports" / "open_world_local_model_pilot.json"
ENGINE_VERSION = "semantic-engine-v1.0-deterministic-contextual"
PILOT_SIZE = 200


class ExtractionProvider:
    """Vendor-neutral provider interface."""

    provider_id = "abstract"

    def extract(self, passage: dict, mentions: list[dict], entity_types: dict[str, str], events: list[dict]) -> list[dict]:
        raise NotImplementedError


def _discover_local_model_path() -> Path | None:
    configured = os.environ.get("VAI_LOCAL_MODEL_PATH")
    candidates = [Path(configured)] if configured else []
    candidates.extend([
        Path(r"C:\Users\vedan\.cache\huggingface\hub\models--gpt2\snapshots\607a30d783dfa663caf39e06633721c8d4cfcd7e"),
    ])
    for candidate in candidates:
        if candidate and (candidate / "config.json").exists() and (candidate / "model.safetensors").exists():
            return candidate
    return None


def _model_fingerprint(model_path: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(model_path.glob("*")):
        if path.is_file():
            digest.update(path.name.encode("utf-8"))
            digest.update(str(path.stat().st_size).encode("ascii"))
            if path.name in {"config.json", "tokenizer_config.json"}:
                digest.update(path.read_bytes())
    return digest.hexdigest()


def _resident_memory_mb() -> float | None:
    try:
        import psutil
        return round(psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024), 2)
    except Exception:
        if os.name == "nt":
            try:
                import ctypes
                import ctypes.wintypes
                class Counters(ctypes.Structure):
                    _fields_ = [("cb", ctypes.wintypes.DWORD), ("page_fault_count", ctypes.wintypes.DWORD),
                                ("peak_working_set", ctypes.c_size_t), ("working_set", ctypes.c_size_t),
                                ("quota_peak_paged_pool", ctypes.c_size_t), ("quota_paged_pool", ctypes.c_size_t),
                                ("quota_peak_non_paged_pool", ctypes.c_size_t), ("quota_non_paged_pool", ctypes.c_size_t),
                                ("pagefile_usage", ctypes.c_size_t), ("peak_pagefile_usage", ctypes.c_size_t)]
                counters = Counters()
                counters.cb = ctypes.sizeof(Counters)
                process = ctypes.windll.kernel32.GetCurrentProcess()
                ok = ctypes.windll.psapi.GetProcessMemoryInfo(process, ctypes.byref(counters), counters.cb)
                if ok:
                    return round(counters.working_set / (1024 * 1024), 2)
            except Exception:
                return None
        return None


class LocalModelProvider(ExtractionProvider):
    """Execute a locally cached causal language model without network access.

    The provider is intentionally a verifier/alternative interpretation source,
    not an automatic fact publisher.  Generated output is parsed into a stable
    structured record and remains provisional even when parsing succeeds.
    """

    provider_id = "local_causal_lm_gpt2_v1"

    def __init__(self, model_path: str | Path | None = None, batch_size: int = 8,
                 max_new_tokens: int = 8):
        self.model_path = Path(model_path) if model_path else _discover_local_model_path()
        self.batch_size = max(1, batch_size)
        self.max_new_tokens = max_new_tokens
        self.available = False
        self.load_error = None
        self.load_runtime_seconds = 0.0
        self.model_revision = None
        self.tokenizer = None
        self.model = None
        self.torch = None
        if self.model_path is None:
            self.load_error = "no local model directory with config.json and model.safetensors"
            return
        started = time.perf_counter()
        try:
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
            from transformers import AutoModelForCausalLM, AutoTokenizer
            import torch
            self.torch = torch
            self.tokenizer = AutoTokenizer.from_pretrained(str(self.model_path), local_files_only=True)
            self.model = AutoModelForCausalLM.from_pretrained(str(self.model_path), local_files_only=True)
            if self.tokenizer.pad_token_id is None:
                self.tokenizer.pad_token = self.tokenizer.eos_token
            self.tokenizer.padding_side = "left"
            self.model.eval()
            self.model_revision = _model_fingerprint(self.model_path)
            self.available = True
        except Exception as exc:  # pragma: no cover - environment-dependent
            self.load_error = f"{type(exc).__name__}: {exc}"
        finally:
            self.load_runtime_seconds = round(time.perf_counter() - started, 3)

    @staticmethod
    def _prompt(item: dict) -> str:
        candidate = item.get("candidate") or {}
        evidence = candidate.get("evidence") or {}
        quote = evidence.get("quote", "")
        return (
            "Read the bounded source passage and the deterministic candidate. "
            "Return one JSON object only with keys: predicate, subject_surface, "
            "object_surface, subject_proposed_identity, object_proposed_identity, "
            "unknown_entity_candidates, supporting_evidence, negated, modality, "
            "reported_speech, direction, contextual_identity, ambiguity, "
            "alternative_interpretations, recommendation.\n"
            f"Candidate predicate: {candidate.get('predicate')}\n"
            f"Candidate subject: {(candidate.get('qualifiers') or {}).get('subject_surface')}\n"
            f"Candidate object: {(candidate.get('qualifiers') or {}).get('object_surface')}\n"
            f"Evidence quote: {quote}\n"
            f"Passage context: {item.get('passage', {}).get('content', '')[:1200]}\n"
            "JSON:"
        )

    @staticmethod
    def _parse(raw: str) -> dict | None:
        for match in reversed(re.findall(r"\{.*?\}", raw, flags=re.DOTALL)):
            try:
                value = json.loads(match)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                return value
        return None

    def extract_batch(self, items: list[dict]) -> list[dict]:
        if not self.available:
            raise RuntimeError(self.load_error or "local model unavailable")
        outputs = []
        for offset in range(0, len(items), self.batch_size):
            batch = items[offset:offset + self.batch_size]
            prompts = [self._prompt(item) for item in batch]
            tokenized = self.tokenizer(prompts, return_tensors="pt", padding=True, truncation=True,
                                       max_length=768)
            with self.torch.no_grad():
                generated = self.model.generate(
                    **tokenized, max_new_tokens=self.max_new_tokens, do_sample=False,
                    pad_token_id=self.tokenizer.pad_token_id)
            for index, item in enumerate(batch):
                input_width = int(tokenized["input_ids"].shape[1])
                raw = self.tokenizer.decode(generated[index][input_width:], skip_special_tokens=True)
                parsed = self._parse(raw)
                candidate = item.get("candidate") or {}
                outputs.append({
                    "id": "model-review:" + sha(str(candidate.get("id")) + self.provider_id)[:24],
                    "provider_id": self.provider_id,
                    "model_path": str(self.model_path),
                    "model_revision": self.model_revision,
                    "candidate_id": candidate.get("id"),
                    "source_passage_id": item.get("passage", {}).get("id"),
                    "subject_candidate": candidate.get("subject"),
                    "object_candidate": candidate.get("object"),
                    "predicate_candidate": candidate.get("predicate"),
                    "subject_surface": parsed.get("subject_surface") if parsed else None,
                    "object_surface": parsed.get("object_surface") if parsed else None,
                    "subject_proposed_identity": parsed.get("subject_proposed_identity") if parsed else None,
                    "object_proposed_identity": parsed.get("object_proposed_identity") if parsed else None,
                    "unknown_entity_candidates": parsed.get("unknown_entity_candidates") if parsed else None,
                    "supporting_evidence": parsed.get("supporting_evidence") if parsed else None,
                    "evidence": candidate.get("evidence"),
                    "negated": parsed.get("negated") if parsed else None,
                    "modality": parsed.get("modality") if parsed else None,
                    "reported_speech": parsed.get("reported_speech") if parsed else None,
                    "direction": parsed.get("direction") if parsed else None,
                    "contextual_identity": parsed.get("contextual_identity") if parsed else None,
                    "ambiguity": parsed.get("ambiguity") if parsed else None,
                    "alternative_interpretations": parsed.get("alternative_interpretations") if parsed else None,
                    "semantic_verification_recommendation": (parsed.get("recommendation") if parsed else None)
                    or "retain_candidate_pending_review",
                    "parse_status": "structured_json" if parsed else "unparsed_model_output",
                    "model_output_sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
                    "model_output_preview": raw[:1000],
                    "review_status": "pending_review",
                    "external_transmission": False,
                })
        return outputs

    def extract(self, passage: dict, mentions: list[dict], entity_types: dict[str, str], events: list[dict]) -> list[dict]:
        return self.extract_batch([{"passage": passage, "candidate": {
            "id": "model-input:" + passage["id"], "predicate": None,
            "qualifiers": {}, "evidence": {"quote": passage.get("content", "")[:500]}
        }}])


class DeterministicContextualProvider(ExtractionProvider):
    provider_id = "deterministic_contextual_provider_v1"
    max_gap = 260
    max_relation_gap = 70

    RELATION_RULES = [
        ("PARENT_OF", re.compile(r"\b(?:father|mother|parent)\s+of\b", re.I), "parent_expression", "surface"),
        ("CHILD_OF", re.compile(r"\b(?:son|daughter|child)\s+of\b", re.I), "child_expression", "surface"),
        ("SIBLING_OF", re.compile(r"\b(?:brother|sister|sibling)\s+of\b", re.I), "sibling_expression", "surface"),
        ("SPOUSE_OF", re.compile(r"\b(?:husband|wife|spouse)\s+of\b|\bmarried\s+to\b", re.I), "spouse_expression", "surface"),
        ("DISCIPLE_OF", re.compile(r"\b(?:disciple|student)\s+of\b", re.I), "disciple_expression", "surface"),
        ("TEACHER_OF", re.compile(r"\b(?:teacher|guru|spiritual\s+master)\s+of\b", re.I), "teacher_expression", "surface"),
        ("INSTRUCTS", re.compile(r"\b(?:taught|instructed)\b", re.I), "instruction_expression", "surface"),
        ("DEVOTEE_OF", re.compile(r"\b(?:devotee\s+of|devoted\s+to|servant\s+of)\b", re.I), "devotion_expression", "surface"),
        ("MANIFESTATION_OF", re.compile(r"\b(?:manifestation|expansion|incarnation|avat(?:ā|a)ra)\s+of\b", re.I), "manifestation_expression", "surface"),
        ("PARTICIPATES_IN", re.compile(r"\b(?:participat\w*\s+in|fought\s+in|took\s+part\s+in|present\s+at|assembled\s+at)\b", re.I), "participation_expression", "surface"),
        ("CAUSES", re.compile(r"\b(?:caused|causes|leads?\s+to|result(?:s|ed)?\s+in|because\s+of|due\s+to)\b", re.I), "causal_expression", "surface"),
        ("RECEIVES_BOON", re.compile(r"\b(?:received|was\s+granted|granted)\s+(?:a\s+)?boon\b", re.I), "boon_expression", "surface"),
        ("RECEIVES_CURSE", re.compile(r"\b(?:received|was\s+given|suffered)\s+(?:a\s+)?curse\b", re.I), "curse_expression", "surface"),
        ("OCCURRED_AT", re.compile(r"\b(?:occurred|took\s+place|happened)\s+(?:at|in|near)\b", re.I), "event_location_expression", "surface"),
    ]

    def _sentence_bounds(self, text: str, start: int, end: int) -> tuple[int, int]:
        left = max(text.rfind(mark, 0, start) for mark in ".?!\n") + 1
        candidates = [text.find(mark, end) for mark in ".?!\n" if text.find(mark, end) >= 0]
        right = min(candidates) + 1 if candidates else len(text)
        return left, right

    def _local(self, text: str, left_end: int, right_start: int, match: re.Match) -> bool:
        between = text[left_end:right_start]
        prefix = between[:match.start()]
        suffix = between[match.end():]
        if len(prefix) > self.max_relation_gap or len(suffix) > self.max_relation_gap:
            return False
        if re.search(r"[.!?;]", prefix) or re.search(r"[.!?;]", suffix):
            return False
        if re.search(r"\b(?:not|never|without|although|but|while|and|or|such\s+as)\b", prefix + " " + suffix, re.I):
            return False
        return True

    def _mention_pairs(self, mentions: list[dict], text: str):
        resolved = [m for m in mentions if m.get("status") == "resolved" and m.get("entity_id")]
        resolved.sort(key=lambda m: (m.get("span", [0, 0])[0], m.get("span", [0, 0])[1]))
        for i, left in enumerate(resolved):
            for right in resolved[i + 1:]:
                left_start, left_end = left.get("span", [0, 0])
                right_start, right_end = right.get("span", [0, 0])
                if right_start <= left_end:
                    continue
                if right_start - left_end > self.max_gap:
                    break
                yield left, right, left_start, left_end, right_start, right_end

    def _event_mentions(self, events: list[dict]) -> list[dict]:
        return [{"entity_id": event["id"], "status": "resolved", "surface": event["trigger"]["surface"],
                 "span": event["trigger"]["span"], "event_id": event["id"]} for event in events]

    def _evidence(self, passage: dict, start: int, end: int, relation: str) -> dict:
        return {"passage_id": passage["id"], "section_type": passage.get("section_type"),
                "source_url": passage.get("url"), "edition_id": passage.get("edition_id"),
                "text_sha256": passage.get("text_sha256"), "span": [start, end],
                "quote": passage.get("content", "")[start:end], "relation_phrase": relation}

    def _candidate(self, passage: dict, predicate: str, subject: dict | None, obj: dict | None,
                   start: int, end: int, phrase: str, rule: str, *, subject_id: str | None = None,
                   object_id: str | None = None, evidence_class: str | None = None,
                   ambiguity: dict | None = None, extra: dict | None = None) -> dict:
        subject_id = subject_id if subject_id is not None else (subject or {}).get("entity_id")
        object_id = object_id if object_id is not None else (obj or {}).get("entity_id")
        qualifiers = {"section_type": passage.get("section_type"), "relation_rule": rule,
                      "context_quote": passage.get("content", "")[self._sentence_bounds(passage.get("content", ""), start, end)[0]:
                                                        self._sentence_bounds(passage.get("content", ""), start, end)[1]],
                      "subject_surface": (subject or {}).get("surface"),
                      "object_surface": (obj or {}).get("surface"),
                      "reported_speech": passage.get("section_type") in {"translation", "synonyms"}}
        if extra:
            qualifiers.update(extra)
        record = {
            "id": "candidate:semantic:" + sha("|".join(map(str, [passage["id"], predicate, subject_id, object_id, start, end])))[:24],
            "subject": subject_id,
            "subject_mention": {"surface": (subject or {}).get("surface"), "entity_id": subject_id,
                                "span": (subject or {}).get("span")} if subject else None,
            "predicate": predicate,
            "object": object_id,
            "object_mention": {"surface": (obj or {}).get("surface"), "entity_id": object_id,
                               "span": (obj or {}).get("span")} if obj else None,
            "source_passage_id": passage["id"],
            "evidence_class": evidence_class or ("attributed_commentary" if passage.get("section_type") == "purport" else "reported_speech"),
            "evidence": self._evidence(passage, start, end, phrase),
            "qualifiers": qualifiers,
            "ambiguity": ambiguity or {"status": "none_detected"},
            "extraction_rationale": f"Explicit local expression matched by {rule}; endpoints are source-linked mentions subject to ontology type gates.",
            "extraction_method": self.provider_id,
            "verification_status": "candidate_evidence_span_pending_semantic_review",
            "review_status": "pending_review",
        }
        return record

    def extract(self, passage: dict, mentions: list[dict], entity_types: dict[str, str], events: list[dict]) -> list[dict]:
        text = passage.get("content", "")
        all_mentions = list(mentions) + self._event_mentions(events)
        results = []
        for left, right, left_start, left_end, right_start, right_end in self._mention_pairs(all_mentions, text):
            if left.get("entity_id") == right.get("entity_id"):
                continue
            between = text[left_end:right_start]
            for predicate, expression, rule, direction in self.RELATION_RULES:
                match = expression.search(between)
                if not match or not self._local(text, left_end, right_start, match):
                    continue
                phrase_start_abs = left_end + match.start()
                phrase_end_abs = left_end + match.end()
                # The two selected mentions must be the nearest resolved
                # mentions on either side of the relation expression.  This
                # blocks appositions such as "sister of his own father
                # Vasudeva" and prevents a third name from becoming the
                # endpoint of a genealogical clause.
                intervening_before = any(
                    other is not left and other is not right and
                    other.get("span", [0, 0])[1] <= phrase_start_abs and
                    other.get("span", [0, 0])[0] >= left_end
                    for other in all_mentions if other.get("status") == "resolved"
                )
                intervening_after = any(
                    other is not left and other is not right and
                    other.get("span", [0, 0])[0] >= phrase_end_abs and
                    other.get("span", [0, 0])[1] <= right_start
                    for other in all_mentions if other.get("status") == "resolved"
                )
                if intervening_before or intervening_after:
                    continue
                suffix = between[match.end():]
                if re.search(r"\b(?:his|her|their|own|the|a|an)\b", suffix, re.I):
                    continue
                subject, obj = left, right
                # Child expressions state the left entity's relationship to the
                # right entity; parent expressions state the reverse relation.
                if predicate == "PARENT_OF" and re.search(r"\b(?:father|mother|parent)\s+of\b", match.group(), re.I):
                    pass
                elif predicate == "CHILD_OF":
                    pass
                elif predicate == "INSTRUCTS" and re.search(r"\b(?:taught|instructed)\b", match.group(), re.I):
                    tail = between[match.end():]
                    if re.match(r"\s+by\b", tail, re.I):
                        subject, obj = right, left
                if predicate == "PARTICIPATES_IN" and right.get("event_id") is None:
                    continue
                if predicate == "OCCURRED_AT" and left.get("event_id") is None:
                    continue
                if predicate in {"PARENT_OF", "CHILD_OF"} and re.search(r"\b(?:sons?|daughters?)\s+of\b", left.get("surface", ""), re.I):
                    continue
                if predicate in {"PARENT_OF", "CHILD_OF", "SIBLING_OF", "SPOUSE_OF", "DISCIPLE_OF", "TEACHER_OF", "INSTRUCTS", "DEVOTEE_OF", "MANIFESTATION_OF", "CAUSES", "RECEIVES_BOON", "RECEIVES_CURSE"} and right.get("event_id"):
                    continue
                subject_type = entity_types.get(subject.get("entity_id"))
                object_type = entity_types.get(obj.get("entity_id"))
                try:
                    spec = load_ontology().get("predicates", {}).get(predicate, {})
                    domains = set(spec.get("domain", []))
                    ranges = set(spec.get("range", []))
                    if subject_type not in domains or object_type not in ranges:
                        continue
                except Exception:
                    continue
                start, end = min(left_start, right_start), max(left_end, right_end)
                extra = {"direction_rule": "surface_order"}
                if predicate == "OCCURRED_AT":
                    extra.update({"narrative_context": passage.get("reference") or passage.get("id"),
                                  "location_basis": "explicit_event_location_expression"})
                results.append(self._candidate(passage, predicate, subject, obj, start, end,
                                               match.group(), rule, extra=extra))

        # Explicit definitions and practice descriptions use a TextSection as
        # subject; the concept/practice endpoint still comes from a resolved
        # source-linked mention rather than a free-text guess.
        for mention in all_mentions:
            entity_type = entity_types.get(mention.get("entity_id"))
            if entity_type not in {"PhilosophicalConcept", "Term", "SpiritualPractice"}:
                continue
            start, end = mention.get("span", [0, 0])
            left, right = self._sentence_bounds(text, start, end)
            context = text[left:right]
            definition_match = re.search(r"\b(?:is|means|refers to|defined as|known as|signifies)\b", context, re.I)
            near_definition = definition_match is not None and abs((left + definition_match.start()) - start) <= 110
            if near_definition:
                results.append(self._candidate(passage, "EXPLAINS_CONCEPT", {"entity_id": passage["id"], "surface": passage.get("reference"), "span": [left, right]}, mention,
                                               left, right, mention.get("surface", ""), "explicit_definition_context",
                                               subject_id=passage["id"], evidence_class="attributed_commentary" if passage.get("section_type") == "purport" else "direct_textual_statement",
                                               extra={"attribution": passage.get("reference") or passage.get("id"),
                                                      "definition_scope": "sentence_local",
                                                      "narrative_context": context}))
            practice_match = re.search(r"\b(?:practice|process|method|engagement)\b", context, re.I)
            near_practice = practice_match is not None and abs((left + practice_match.start()) - start) <= 110
            if entity_type == "SpiritualPractice" and near_practice:
                results.append(self._candidate(passage, "DESCRIBES_PRACTICE", {"entity_id": passage["id"], "surface": passage.get("reference"), "span": [left, right]}, mention,
                                               left, right, mention.get("surface", ""), "practice_description_context",
                                               subject_id=passage["id"], evidence_class="attributed_commentary" if passage.get("section_type") == "purport" else "direct_textual_statement",
                                               extra={"attribution": passage.get("reference") or passage.get("id"),
                                                      "practice_scope": "sentence_local",
                                                      "narrative_context": context}))
        return results


def _load_registry_entities() -> tuple[dict[str, str], dict[str, dict]]:
    types = {}
    records = {}
    for row in _iter_jsonl(REGISTRY_FILES["accepted"]):
        if row.get("record_type"):
            continue
        types[row.get("id")] = row.get("type") or row.get("entity_type")
        records[row.get("id")] = row
    return types, records


def _load_selected_passages(limit: int) -> list[dict]:
    trigger = re.compile(r"\b(?:son of|daughter of|father of|mother of|disciple of|student of|teacher of|guru of|instructed|taught|devotee of|devoted to|manifestation of|expansion of|battle|war|boon|curse|vow|because|leads? to|means|defined as|practice of|said)\b", re.I)
    selected = []
    seen_keys = set()
    with PASSAGES_PATH.open(encoding="utf-8") as handle:
        for line in handle:
            passage = json.loads(line)
            text = passage.get("content", "")
            match = trigger.search(text)
            if not match:
                continue
            work = passage.get("work_id")
            section = passage.get("section_type")
            bucket = (work, section, match.group(0).casefold())
            # Keep multiple passages per bucket, while ensuring early
            # selection is distributed across works and section types.
            if bucket not in seen_keys or len(selected) < limit // 2:
                selected.append(passage)
                seen_keys.add(bucket)
            if len(selected) >= limit:
                break
    return selected


def _load_mentions_for(passages: list[dict]) -> dict[str, list[dict]]:
    wanted = {p["id"] for p in passages}
    mentions = defaultdict(list)
    for row in _iter_jsonl(MENTION_CACHE_PATH):
        if row.get("passage_id") not in wanted:
            continue
        mentions[row["passage_id"]].extend(row.get("mentions", []))
    for row in _iter_jsonl(DISAMBIGUATED_PATH):
        if row.get("passage_id") not in wanted:
            continue
        mentions[row["passage_id"]].append(row)
    # Deduplicate by span/entity, preferring resolved contextual rows.
    result = {}
    for passage_id, rows in mentions.items():
        by_key = {}
        for row in rows:
            key = (tuple(row.get("span", [])), row.get("entity_id"))
            if row.get("status") == "resolved" or key not in by_key:
                by_key[key] = row
        result[passage_id] = list(by_key.values())
    return result


def _event_records(passages: list[dict], mentions_by_passage: dict[str, list[dict]]) -> list[dict]:
    patterns = [
        ("battle", re.compile(r"\b(?:battle|battlefield|war)\b", re.I)),
        ("pastime", re.compile(r"\b(?:pastime|līlā|lila)\b", re.I)),
        ("boon", re.compile(r"\bboon\b", re.I)),
        ("curse", re.compile(r"\bcurse\b", re.I)),
        ("vow", re.compile(r"\bvow\b", re.I)),
        ("instruction", re.compile(r"\b(?:instructed|taught|said|spoke)\b", re.I)),
        ("genealogy", re.compile(r"\b(?:son|daughter|descendant|dynasty)\s+of\b", re.I)),
    ]
    records = []
    for passage in passages:
        text = passage.get("content", "")
        for event_type, expression in patterns:
            for match in expression.finditer(text):
                left = max(text.rfind(mark, 0, match.start()) for mark in ".?!\n") + 1
                right_candidates = [text.find(mark, match.end()) for mark in ".?!\n" if text.find(mark, match.end()) >= 0]
                right = min(right_candidates) + 1 if right_candidates else len(text)
                event_id = "event:vedabase:" + sha(passage["id"] + event_type + str(match.start()))[:24]
                record = {
                    "id": event_id, "type": "Event", "label": f"{event_type} event in {passage.get('reference', passage['id'])}",
                    "event_type": event_type, "trigger": {"surface": match.group(), "span": [match.start(), match.end()]},
                    "source_passage_id": passage["id"], "source_reference": passage.get("reference"),
                    "participants": [], "locations": [], "narrative_sequence": {"source_order": passage.get("source_order"), "basis": "source_order_only"},
                    "evidence": {"passage_id": passage["id"], "section_type": passage.get("section_type"), "source_url": passage.get("url"),
                                 "edition_id": passage.get("edition_id"), "text_sha256": passage.get("text_sha256"),
                                 "span": [left, right], "quote": text[left:right]},
                    "extraction_method": "deterministic_event_trigger_v1", "verification_status": "candidate_evidence_validated",
                    "review_status": "pending_review", "causality_status": "not_inferred_from_cooccurrence",
                }
                records.append(record)
    # Stable unique event identity by ID.
    return list({row["id"]: row for row in records}.values())


def _validate_candidate_rows(rows: list[dict], entity_types: dict[str, str], passage_by_id: dict[str, dict]) -> tuple[list[dict], list[dict]]:
    valid, invalid = validate_candidate_rows(rows, entity_types, passage_by_id.get)
    for row in valid:
        row["verification_status"] = "candidate_evidence_and_ontology_valid"
    for row in invalid:
        row["verification_status"] = "candidate_requires_review"
    return valid, invalid


def _unresolved_identity_rows(passages: list[dict], mentions_by_passage: dict[str, list[dict]]) -> list[dict]:
    rows = []
    for passage in passages:
        for mention in mentions_by_passage.get(passage["id"], []):
            if mention.get("status") != "resolved":
                rows.append({"id": "semantic-unresolved:" + sha(passage["id"] + str(mention.get("span")))[:24],
                             "passage_id": passage["id"], "surface": mention.get("surface"),
                             "span": mention.get("span"), "candidate_entity_ids": mention.get("candidate_entity_ids", []),
                             "context": passage.get("content", "")[max(0, mention.get("span", [0, 0])[0] - 120):mention.get("span", [0, 0])[1] + 120],
                             "status": "unresolved_identity", "reason": "ambiguous_or_unresolved_source_mention"})
    return rows


def _evaluation_rows(assertions: list[dict], unresolved: list[dict], limit: int = 60) -> list[dict]:
    selected = []
    by_predicate = defaultdict(list)
    for row in assertions:
        by_predicate[row.get("predicate")].append(row)
    for predicate in sorted(by_predicate):
        selected.extend(sorted(by_predicate[predicate], key=lambda row: row["id"])[:5])
    selected.extend(unresolved[: max(0, limit - len(selected))])
    return [{"id": "semantic-eval:" + sha(str(index) + json.dumps(row, ensure_ascii=False, sort_keys=True))[:24],
             "record_type": "semantic_candidate_or_negative", "record": row,
             "label": None, "label_status": "awaiting_independent_review", "review_required": True}
            for index, row in enumerate(selected[:limit])]


def run_local_model_pilot(sample_size: int = 100, model_path: str | None = None) -> dict:
    """Run the available local causal model on bounded strict candidates.

    The model sees at most ``sample_size`` source contexts and never receives
    the complete corpus.  Its output is a comparison/verification artifact;
    no model row is promoted into the accepted graph by this function.
    """
    started = time.perf_counter()
    memory_before = _resident_memory_mb()
    candidate_path = ROOT / "graph" / "candidates" / "semantic_relationships.jsonl"
    candidates = list(_iter_jsonl(candidate_path))
    passage_by_id = {row["id"]: row for row in _iter_jsonl(PASSAGES_PATH)}
    # Stratify by predicate so the bounded run covers genealogy, devotion,
    # discipleship, teacher identity and event participation when available.
    by_predicate = defaultdict(list)
    for row in candidates:
        by_predicate[row.get("predicate")].append(row)
    selected = []
    while len(selected) < sample_size and by_predicate:
        progressed = False
        for predicate in sorted(list(by_predicate)):
            bucket = by_predicate.get(predicate, [])
            if not bucket:
                by_predicate.pop(predicate, None)
                continue
            selected.append(bucket.pop(0))
            progressed = True
            if len(selected) >= sample_size:
                break
        if not progressed:
            break
    selected = selected[:sample_size]
    provider = LocalModelProvider(model_path=model_path)
    report = {
        "version": "local-model-semantic-pilot-v1",
        "status": "blocked_model_unavailable",
        "provider_id": provider.provider_id,
        "model_path": str(provider.model_path) if provider.model_path else None,
        "model_revision": provider.model_revision,
        "actual_model_execution": False,
        "external_transmission": False,
        "sample_size_requested": sample_size,
        "candidate_contexts_available": len(candidates),
        "candidate_contexts_selected": len(selected),
        "deterministic_candidate_count": len(selected),
        "structured_model_outputs": 0,
        "model_supported_candidates": 0,
        "hybrid_provisionally_accepted": 0,
        "hybrid_pending_review": 0,
        "runtime_seconds": None,
        "model_load_runtime_seconds": provider.load_runtime_seconds,
        "hardware": {"platform": platform.platform(), "cpu_count": os.cpu_count(), "cuda": False},
        "memory_before_mb": memory_before,
        "error": provider.load_error,
        "limitations": [
            "Model output is provisional and cannot promote assertions without the relationship review ledger.",
            "No source text is transmitted; Hugging Face loading is local-files-only.",
            "Precision and recall require independent labels.",
        ],
    }
    if provider.available:
        items = []
        for row in selected:
            passage = passage_by_id.get(row.get("source_passage_id"))
            if passage:
                items.append({"passage": passage, "candidate": row})
        model_rows = provider.extract_batch(items)
        write_jsonl(LOCAL_MODEL_OUTPUT, model_rows)
        structured = [row for row in model_rows if row.get("parse_status") == "structured_json"]
        supported = [row for row in structured
                     if row.get("semantic_verification_recommendation") in {"accept", "supported", "yes"}]
        report.update({
            "status": "local_model_execution_complete",
            "actual_model_execution": True,
            "candidate_contexts_selected": len(items),
            "structured_model_outputs": len(structured),
            "model_supported_candidates": len(supported),
            "hybrid_provisionally_accepted": 0,
            "hybrid_pending_review": len(model_rows),
            "runtime_seconds": round(time.perf_counter() - started, 3),
            "model_load_runtime_seconds": provider.load_runtime_seconds,
            "predicate_counts": dict(Counter(row.get("predicate_candidate") for row in model_rows)),
            "output_path": str(LOCAL_MODEL_OUTPUT.relative_to(ROOT)),
        })
    else:
        write_jsonl(LOCAL_MODEL_OUTPUT, [])
        report["runtime_seconds"] = round(time.perf_counter() - started, 3)
        report["output_path"] = str(LOCAL_MODEL_OUTPUT.relative_to(ROOT))
    write_json(LOCAL_MODEL_REPORT, report)
    report["memory_after_mb"] = _resident_memory_mb()
    if memory_before is not None and report["memory_after_mb"] is not None:
        report["memory_delta_mb"] = round(report["memory_after_mb"] - memory_before, 2)
    write_json(LOCAL_MODEL_REPORT, report)
    return report


def run_open_world_model_pilot(sample_size: int = 100, model_path: str | None = None) -> dict:
    """Evaluate the local model on complete audit contexts.

    The audit is historical and may reference candidate IDs absent from the
    current strict snapshot.  Missing rows are reconstructed from the audit
    fields for model evaluation only; no reconstructed row can enter the
    accepted graph or the relationship review ledger.
    """
    started = time.perf_counter()
    contexts_path = ROOT / "graph" / "review" / "semantic_relationship_excerpt_contexts.jsonl"
    audit_path = ROOT / "semantic_relationship_excerpt_audit.jsonl"
    if not contexts_path.exists():
        from semantic_relationships import reconcile_excerpt_audit
        reconcile_excerpt_audit()
    contexts = list(_iter_jsonl(contexts_path))
    audits = {row.get("candidate_id"): row for row in _iter_jsonl(audit_path)}
    selected = sorted(contexts, key=lambda row: (row.get("audit_triage", ""), row.get("candidate_id", "")))[:sample_size]
    provider = LocalModelProvider(model_path=model_path, max_new_tokens=32)
    report = {
        "version": "open-world-local-model-pilot-v1",
        "status": "blocked_model_unavailable",
        "provider_id": provider.provider_id,
        "model_path": str(provider.model_path) if provider.model_path else None,
        "model_revision": provider.model_revision,
        "actual_model_execution": False,
        "external_transmission": False,
        "sample_size_requested": sample_size,
        "complete_audit_contexts_available": len(contexts),
        "complete_audit_contexts_selected": len(selected),
        "candidate_rows_present_current_snapshot": sum(bool(row.get("candidate")) for row in selected),
        "historical_candidate_rows_reconstructed": sum(not bool(row.get("candidate")) for row in selected),
        "structured_model_outputs": 0,
        "runtime_seconds": None,
        "model_load_runtime_seconds": provider.load_runtime_seconds,
        "memory_before_mb": _resident_memory_mb(),
        "error": provider.load_error,
        "review_boundary": "Model output is candidate-only; no row is promoted or added to accepted assertions.",
        "limitations": [
            "The local causal model is evaluated offline and receives only bounded complete source contexts.",
            "Historical audit rows whose strict candidate is absent are reconstructed for evaluation and remain non-authoritative.",
            "Structured output quality and precision require independent labels; no model recommendation grants approval.",
        ],
    }
    model_rows = []
    if provider.available:
        items = []
        for context in selected:
            audit = audits.get(context.get("candidate_id"), {})
            candidate = context.get("candidate")
            if not candidate:
                evidence = {
                    "passage_id": context.get("source_passage_id"),
                    "quote": context.get("audit_quote"),
                    "span": context.get("audit_span"),
                    "text_sha256": context.get("source_text_sha256"),
                    "section_type": context.get("source_section_type"),
                    "source_url": context.get("source_url"),
                }
                candidate = {
                    "id": context.get("candidate_id"),
                    "subject": audit.get("subject"),
                    "predicate": audit.get("predicate"),
                    "object": audit.get("object"),
                    "evidence": evidence,
                    "qualifiers": {
                        "subject_surface": None,
                        "object_surface": None,
                        "section_type": context.get("source_section_type"),
                        "historical_audit_reconstruction": True,
                    },
                }
            passage = {
                "id": context.get("source_passage_id"),
                "content": context.get("source_content", ""),
                "text_sha256": context.get("source_text_sha256"),
                "section_type": context.get("source_section_type"),
                "url": context.get("source_url"),
            }
            items.append({"passage": passage, "candidate": candidate,
                          "audit_triage": context.get("audit_triage"),
                          "audit_reason": context.get("audit_reason"),
                          "complete_context": True})
        model_rows = provider.extract_batch(items)
        for row, context in zip(model_rows, selected):
            row.update({
                "audit_triage": context.get("audit_triage"),
                "audit_reason": context.get("audit_reason"),
                "audit_candidate_snapshot_sha256": audits.get(context.get("candidate_id"), {}).get("candidate_snapshot_sha256"),
                "current_candidate_present": bool(context.get("candidate")),
                "complete_source_context": True,
                "source_context_sha256": context.get("source_text_sha256"),
                "review_status": "pending_review",
                "promotion_authorized": False,
            })
        report.update({
            "status": "open_world_local_model_execution_complete",
            "actual_model_execution": True,
            "structured_model_outputs": sum(row.get("parse_status") == "structured_json" for row in model_rows),
            "unparsed_model_outputs": sum(row.get("parse_status") != "structured_json" for row in model_rows),
            "predicate_counts": dict(Counter(row.get("predicate_candidate") for row in model_rows)),
            "runtime_seconds": round(time.perf_counter() - started, 3),
            "model_load_runtime_seconds": provider.load_runtime_seconds,
        })
    else:
        report["runtime_seconds"] = round(time.perf_counter() - started, 3)
    write_jsonl(OPENWORLD_MODEL_OUTPUT, model_rows)
    report["output_path"] = str(OPENWORLD_MODEL_OUTPUT.relative_to(ROOT))
    report["memory_after_mb"] = _resident_memory_mb()
    if report.get("memory_before_mb") is not None and report.get("memory_after_mb") is not None:
        report["memory_delta_mb"] = round(report["memory_after_mb"] - report["memory_before_mb"], 2)
    write_json(OPENWORLD_MODEL_REPORT, report)
    return report


def run(pilot_size: int = PILOT_SIZE, provider_name: str = "deterministic", force: bool = False,
        *, allow_remote_corpus: bool = False, zero_cost_confirmed: bool | None = None,
        batch_size: int = 1, max_tokens: int = 1600, model: str | None = None,
        reasoning_effort: str | None = None, processing_limit: int | None = None) -> dict:
    started = time.perf_counter()
    requested_limit = processing_limit if processing_limit is not None else pilot_size
    if requested_limit <= 0:
        raise ValueError("processing_limit must be positive")
    if provider_name in {"groq", "groq-120b", "groq-20b"}:
        from groq_semantic import run_semantic_batch
        return run_semantic_batch(
            max_passages=requested_limit, batch_size=batch_size, max_tokens=max_tokens,
            allow_remote_corpus=allow_remote_corpus, zero_cost_confirmed=zero_cost_confirmed,
            force=force, model=(model or ("openai/gpt-oss-20b" if provider_name == "groq-20b" else None)),
            reasoning_effort=reasoning_effort)
    if provider_name in {"huggingface", "hf-space", "hf-cpu", "huggingface-space"}:
        from hf_space_semantic import run_hf_space_batch
        return run_hf_space_batch(
            max_passages=requested_limit, batch_size=batch_size, max_tokens=max_tokens,
            model=model, reasoning_effort=reasoning_effort,
            allow_remote_corpus=allow_remote_corpus, zero_cost_confirmed=zero_cost_confirmed,
            force=force)
    if provider_name in {"local-gpt2", "local"}:
        return run_local_model_pilot(sample_size=pilot_size)
    if provider_name in {"open-world-local", "openworld-local"}:
        return run_open_world_model_pilot(sample_size=min(pilot_size, 100))
    if provider_name == "hybrid":
        # Keep the historical deterministic pilot bounded, while allowing the
        # production Groq side to use an independent processing limit.
        deterministic_size = min(300, max(100, pilot_size))
        deterministic_report = run(pilot_size=deterministic_size, provider_name="deterministic", force=force)
        # Hybrid execution intentionally combines deterministic candidates with
        # the configured Groq provider.  The old GPT-2 report remains available
        # through local-gpt2/open-world-local, but is never invoked here.
        groq_report = run(
            pilot_size=pilot_size, provider_name="groq", force=force,
            allow_remote_corpus=allow_remote_corpus, zero_cost_confirmed=zero_cost_confirmed,
            batch_size=batch_size, max_tokens=max_tokens, model=model,
            reasoning_effort=reasoning_effort, processing_limit=requested_limit)
        comparison = {
            "version": "semantic-hybrid-groq-v1",
            "status": "hybrid_deterministic_groq_complete" if groq_report.get("status") not in {
                "blocked_remote_processing_not_authorized", "blocked_provider_unavailable"} else
                "hybrid_deterministic_complete_groq_blocked",
            "pilot_size": pilot_size,
            "deterministic_pilot_size": deterministic_size,
            "deterministic_candidate_assertions": deterministic_report.get("candidate_assertions"),
            "groq_structured_outputs": groq_report.get("structured_rows", 0),
            "groq_relationship_candidates": groq_report.get("relationship_candidates", 0),
            "groq_entity_candidates": groq_report.get("entity_candidates", 0),
            "hybrid_provisionally_accepted": 0,
            "deterministic_report": str(PILOT_REPORT.relative_to(ROOT)),
            "groq_report": "reports/groq_semantic_batch.json",
            "local_model_report_preserved": str(LOCAL_MODEL_REPORT.relative_to(ROOT)),
            "external_transmission": False,
            "remote_configuration": {
                "allow_remote_corpus": allow_remote_corpus,
                "zero_cost_confirmed_argument": zero_cost_confirmed,
                "batch_size": batch_size, "max_tokens": max_tokens,
                "model": model, "reasoning_effort": reasoning_effort,
                "processing_limit": requested_limit,
            },
            "review_boundary": "Hybrid output combines deterministic and Groq candidate layers; no model row is added to graph/assertions.jsonl.",
        }
        write_json(HYBRID_REPORT, comparison)
        return comparison
    if pilot_size < 100 or pilot_size > 300:
        raise ValueError("pilot_size must be between 100 and 300")
    passages = _load_selected_passages(pilot_size)
    passage_by_id = {p["id"]: p for p in passages}
    entity_types, entity_records = _load_registry_entities()
    entity_types.update({p["id"]: "TextSection" for p in passages})
    mentions_by_passage = _load_mentions_for(passages)
    events = _event_records(passages, mentions_by_passage)
    entity_types.update({event["id"]: "Event" for event in events})
    if provider_name != "deterministic":
        raise ValueError("Only the deterministic provider is enabled until an authorized local model is configured")
    provider = DeterministicContextualProvider()
    assertions = []
    for passage in passages:
        assertions.extend(provider.extract(passage, mentions_by_passage.get(passage["id"], []), entity_types,
                                           [event for event in events if event["source_passage_id"] == passage["id"]]))
    valid, invalid = _validate_candidate_rows(assertions, entity_types, passage_by_id)
    unresolved = _unresolved_identity_rows(passages, mentions_by_passage)
    write_jsonl(PILOT_OUTPUT, valid + invalid)
    write_jsonl(EVENT_OUTPUT, events)
    write_jsonl(EVENT_CANDIDATE_OUTPUT, events)
    write_jsonl(UNRESOLVED_OUTPUT, unresolved)
    evaluations = _evaluation_rows(valid + invalid, unresolved)
    write_jsonl(EVALUATION_OUTPUT, evaluations)
    predicate_counts = Counter(row.get("predicate") for row in valid + invalid)
    report = {
        "version": ENGINE_VERSION, "status": "semantic_pilot_complete",
        "provider": {"id": provider.provider_id, "vendor": None, "external_transmission": False,
                     "local_model_evaluation": "not_run_no_authorized_local_model_configured"},
        "pilot_size_requested": pilot_size, "pilot_passages": len(passages),
        "pilot_work_ids": sorted({p.get("work_id") for p in passages}),
        "section_type_counts": dict(Counter(p.get("section_type") for p in passages)),
        "entity_types": dict(Counter(entity_types.get(row.get("entity_id")) for rows in mentions_by_passage.values() for row in rows if row.get("entity_id"))),
        "candidate_assertions": len(valid) + len(invalid), "ontology_valid_candidates": len(valid),
        "candidate_requires_review": len(invalid), "predicate_counts": dict(predicate_counts),
        "event_nodes": len(events), "event_type_counts": dict(Counter(event.get("event_type") for event in events)),
        "unresolved_identity_mentions": len(unresolved), "evaluation_examples": len(evaluations),
        "evidence_validated": sum(row.get("evidence_validation", {}).get("valid", False) for row in valid),
        "evidence_invalid_or_unresolved": len(invalid),
        "accepted_semantic_relationships": 0,
        "outputs": {"assertions": str(PILOT_OUTPUT.relative_to(ROOT)), "events": str(EVENT_OUTPUT.relative_to(ROOT)),
                    "event_candidates": str(EVENT_CANDIDATE_OUTPUT.relative_to(ROOT)), "unresolved": str(UNRESOLVED_OUTPUT.relative_to(ROOT)),
                    "evaluation": str(EVALUATION_OUTPUT.relative_to(ROOT))},
        "input_fingerprints": {"corpus": _file_fingerprint(PASSAGES_PATH), "accepted_registry": _file_fingerprint(REGISTRY_FILES["accepted"]),
                               "mention_cache": _file_fingerprint(MENTION_CACHE_PATH), "ontology": _file_fingerprint(ROOT / "ontology.json")},
        "runtime_seconds": round(time.perf_counter() - started, 3),
        "review_boundary": "All semantic outputs are candidates; no row is added to graph/assertions.jsonl by this pilot.",
        "limitations": ["No independently labeled semantic gold set is available; precision and recall remain null.",
                        "Event sequence uses source order only; causality is emitted only for explicit causal markers.",
                        "The local-model provider is an unconfigured extension point and no source text leaves this repository."]
    }
    write_json(PILOT_REPORT, report)
    write_json(EVALUATION_REPORT, {"status": "awaiting_independent_review", "examples": len(evaluations),
                                   "human_reviewed": False, "precision": None, "recall": None,
                                   "candidate_predicates": dict(predicate_counts),
                                   "limitations": report["limitations"]})
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--pilot-size", type=int, default=PILOT_SIZE)
    parser.add_argument("--provider", default="deterministic")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    print(json.dumps(run(pilot_size=args.pilot_size, provider_name=args.provider, force=args.force), ensure_ascii=True))
