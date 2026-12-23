"""Small deterministic Vedabase inventory, passage and graph builder.

Run with ``python -m vedabase_kg.pipeline <command>`` from the repository root.
Source HTML and canonical text are local-only until distribution rights are recorded.
"""
from __future__ import annotations

import argparse
import ctypes
import gzip
import hashlib
import json
import os
import re
import sqlite3
import shutil
import threading
import time
import unicodedata
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

from ontology_engine import OntologyValidationError, validate_assertion

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent
BASE = "https://vedabase.io"
CATALOG = BASE + "/en/library/"
PARSER_VERSION = "0.1.0"
AGENT = "VedabaseKnowledgeGraph/0.1 (book inventory; respectful crawl)"
QUEUE_VERSION = 1
Crawl_PERSIST_INTERVAL = 20
Crawl_DELTA_PATH = ROOT / "corpus" / ".crawl_delta.jsonl"
SECTION_TYPES = {"av-devanagari": "original", "av-bengali": "bengali", "av-verse_text": "transliteration",
                 "av-synonyms": "synonyms", "av-translation": "translation", "av-purport": "purport"}
WORK_TITLE_ALIASES = {"bg": ["Bhagavad-gītā"]}
EXCLUDED_PREFIXES = ("/en/library/transcripts/", "/en/library/letters/")


def _resident_memory_mb() -> float | None:
    """Return current process RSS when psutil is available."""
    try:
        import psutil
        return round(psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024), 2)
    except Exception:
        pass
    if os.name == "nt":
        try:
            import ctypes.wintypes
            class _ProcessMemoryCounters(ctypes.Structure):
                _fields_ = [
                    ("cb", ctypes.wintypes.DWORD),
                    ("page_fault_count", ctypes.wintypes.DWORD),
                    ("peak_working_set_size", ctypes.c_size_t),
                    ("working_set_size", ctypes.c_size_t),
                    ("quota_peak_paged_pool_usage", ctypes.c_size_t),
                    ("quota_paged_pool_usage", ctypes.c_size_t),
                    ("quota_peak_non_paged_pool_usage", ctypes.c_size_t),
                    ("quota_non_paged_pool_usage", ctypes.c_size_t),
                    ("pagefile_usage", ctypes.c_size_t),
                    ("peak_pagefile_usage", ctypes.c_size_t),
                ]
            counters = _ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(counters)
            process = ctypes.windll.kernel32.GetCurrentProcess()
            get_memory_info = ctypes.windll.psapi.GetProcessMemoryInfo
            get_memory_info.argtypes = [ctypes.wintypes.HANDLE,
                                        ctypes.POINTER(_ProcessMemoryCounters),
                                        ctypes.wintypes.DWORD]
            get_memory_info.restype = ctypes.wintypes.BOOL
            if get_memory_info(process, ctypes.byref(counters), counters.cb):
                return round(counters.working_set_size / (1024 * 1024), 2)
        except Exception:
            pass
    else:
        try:
            import resource
            value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            # Linux reports KiB; macOS reports bytes.
            return round(value / (1024 * 1024) if value > 1024 * 1024 else value / 1024, 2)
        except Exception:
            pass
    return None


class _ResourceMonitor:
    """Small bounded-overhead RSS sampler for ingestion telemetry."""

    def __init__(self, interval_seconds: float = 1.0):
        self.interval_seconds = interval_seconds
        self.before = None
        self.after = None
        self.peak = None
        self._stop = threading.Event()
        self._thread = None

    def _sample(self) -> None:
        while not self._stop.wait(self.interval_seconds):
            value = _resident_memory_mb()
            if value is not None and (self.peak is None or value > self.peak):
                self.peak = value

    def start(self) -> None:
        self.before = _resident_memory_mb()
        self.peak = self.before
        if self.before is None:
            return
        self._thread = threading.Thread(target=self._sample, name="kg-rss-sampler", daemon=True)
        self._thread.start()

    def stop(self) -> dict:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=max(0.2, self.interval_seconds * 4))
        self.after = _resident_memory_mb()
        if self.after is not None and (self.peak is None or self.after > self.peak):
            self.peak = self.after
        return {
            "rss_before_mb": self.before,
            "rss_after_mb": self.after,
            "peak_rss_mb": self.peak,
            "rss_delta_mb": round(self.after - self.before, 2)
            if self.after is not None and self.before is not None else None,
            "sampling_interval_ms": round(self.interval_seconds * 1000, 1),
            "sampler_available": self.before is not None,
        }

# High-precision aliases. These records are intentionally conservative: a
# surface form is retained as a mention even when it cannot be resolved to one
# canonical entity. The registry is extensible as corpus evidence warrants.
ENTITY_SEEDS = [
    ("personality/krishna", "Personality", "Kṛṣṇa", ["Kṛṣṇa", "Krishna", "Krsna", "Govinda", "Vāsudeva", "Vasudeva"]),
    ("personality/arjuna", "Personality", "Arjuna", ["Arjuna", "Pārtha", "Partha", "Dhanañjaya", "Dhananjaya", "Kaunteya"]),
    ("personality/sanjaya", "Personality", "Sañjaya", ["Sañjaya", "Sanjaya"]),
    ("personality/dhrtarastra", "Personality", "Dhṛtarāṣṭra", ["Dhṛtarāṣṭra", "Dhritarashtra"]),
    ("personality/bhishma", "Personality", "Bhīṣma", ["Bhīṣma", "Bhishma"]),
    ("personality/drona", "Personality", "Droṇa", ["Droṇa", "Drona"]),
    ("personality/vedavyasa", "Personality", "Vyāsadeva", ["Vyāsadeva", "Vyasadeva", "Vyāsa", "Vyasa"]),
    ("personality/kapila", "Personality", "Kapila", ["Kapila", "Lord Kapila"]),
    ("personality/duryodhana", "Personality", "Duryodhana", ["Duryodhana"]),
    ("personality/bhima", "Personality", "Bhīma", ["Bhīma", "Bhima"]),
    ("personality/drupada", "Personality", "Drupada", ["Drupada"]),
    ("personality/dhrstaketu", "Personality", "Dhṛṣṭaketu", ["Dhṛṣṭaketu", "Dhrstaketu"]),
    ("personality/cekitana", "Personality", "Cekitāna", ["Cekitāna", "Cekitana"]),
    ("personality/kasiraja", "Personality", "Kāśirāja", ["Kāśirāja", "Kasiraja"]),
    ("personality/purujit", "Personality", "Purujit", ["Purujit"]),
    ("personality/kuntibhoja", "Personality", "Kuntibhoja", ["Kuntibhoja"]),
    ("personality/saibya", "Personality", "Śaibya", ["Śaibya", "Saibya"]),
    ("personality/yudhamanyu", "Personality", "Yudhāmanyu", ["Yudhāmanyu", "Yudhamanyu"]),
    ("personality/uttamauja", "Personality", "Uttamauja", ["Uttamauja"]),
    ("personality/subhadra", "Personality", "Subhadrā", ["Subhadrā", "Subhadra"]),
    ("personality/draupadi", "Personality", "Draupadī", ["Draupadī", "Draupadi"]),
    ("personality/karna", "Personality", "Karṇa", ["Karṇa", "Karna"]),
    ("personality/kripa", "Personality", "Kṛpa", ["Kṛpa", "Kripa"]),
    ("personality/asvatthama", "Personality", "Aśvatthāmā", ["Aśvatthāmā", "Asvatthama"]),
    ("personality/vikarna", "Personality", "Vikarṇa", ["Vikarṇa", "Vikarna"]),
    ("personality/bhurisrava", "Personality", "Bhūriśravā", ["Bhūriśravā", "Bhurisrava"]),
    ("personality/yuyudhana", "Personality", "Yuyudhāna", ["Yuyudhāna", "Yuyudhana"]),
    ("personality/virata", "Personality", "Virāṭa", ["Virāṭa", "Virata"]),
    ("personality/uttara", "Personality", "Uttara", ["Uttara"]),
    ("personality/yudhisthira", "Personality", "Yudhiṣṭhira", ["Yudhiṣṭhira", "Yudhishthira"]),
    ("personality/nakula", "Personality", "Nakula", ["Nakula"]),
    ("personality/sahadeva", "Personality", "Sahadeva", ["Sahadeva"]),
    ("personality/pandu", "Personality", "Pāṇḍu", ["Pāṇḍu", "Pandu"]),
    ("personality/kunti", "Personality", "Kuntī", ["Kuntī", "Kunti"]),
    ("personality/drona", "Personality", "Droṇa", ["Droṇa", "Drona"]),
    ("personality/hanuman", "Personality", "Hanumān", ["Hanumān", "Hanuman"]),
    ("personality/indra", "Personality", "Indra", ["Indra"]),
    ("personality/surya", "Personality", "Sūrya", ["Sūrya", "Surya"]),
    ("personality/shiva", "Personality", "Śiva", ["Śiva", "Shiva"]),
    ("personality/brahma", "Personality", "Brahmā", ["Brahmā", "Brahma"]),
    ("personality/narada", "Personality", "Nārada", ["Nārada", "Narada"]),
    ("personality/prahlada", "Personality", "Prahlāda", ["Prahlāda", "Prahlada"]),
    ("personality/manu", "Personality", "Manu", ["Manu"]),
    ("personality/rama", "Personality", "Rāma", ["Rāma", "Rama"]),
    ("lineage/pandavas", "Lineage", "Pāṇḍavas", ["Pāṇḍavas", "Pandavas", "sons of Pāṇḍu"]),
    ("lineage/kurus", "Lineage", "Kurus", ["Kurus", "Kuru dynasty", "Kuru"]),
    ("lineage/pandava-dynasty", "Lineage", "Pāṇḍava dynasty", ["Pāṇḍava dynasty", "Pandava dynasty"]),
    ("concept/supreme-personality-of-godhead", "PhilosophicalConcept", "Supreme Personality of Godhead", ["Supreme Personality of Godhead"]),
    ("concept/supersoul", "PhilosophicalConcept", "Supersoul", ["Supersoul", "Paramātmā", "Paramatma"]),
    ("concept/soul", "PhilosophicalConcept", "soul", ["soul", "spirit soul", "living entity"]),
    ("concept/body", "PhilosophicalConcept", "body", ["body", "material body"]),
    ("concept/consciousness", "PhilosophicalConcept", "consciousness", ["consciousness", "Kṛṣṇa consciousness"]),
    ("concept/bhakti", "PhilosophicalConcept", "bhakti", ["bhakti", "devotional service", "devotional love"]),
    ("concept/dharma", "PhilosophicalConcept", "dharma", ["dharma", "religion", "duty"]),
    ("concept/karma", "PhilosophicalConcept", "karma", ["karma", "fruitive action"]),
    ("concept/jnana", "PhilosophicalConcept", "jñāna", ["jñāna", "jnana", "knowledge"]),
    ("concept/yoga", "PhilosophicalConcept", "yoga", ["yoga", "dhyāna-yoga", "meditation"]),
    ("concept/brahman", "PhilosophicalConcept", "Brahman", ["Brahman", "Absolute Truth"]),
    ("concept/maya", "PhilosophicalConcept", "māyā", ["māyā", "maya", "illusion"]),
    ("concept/prakriti", "PhilosophicalConcept", "prakṛti", ["prakṛti", "prakriti", "material nature"]),
    ("concept/mind", "PhilosophicalConcept", "mind", ["mind"]),
    ("concept/intelligence", "PhilosophicalConcept", "intelligence", ["intelligence"]),
    ("concept/senses", "PhilosophicalConcept", "senses", ["senses", "sense gratification"]),
    ("concept/liberation", "PhilosophicalConcept", "liberation", ["liberation", "transcendence"]),
    ("concept/reincarnation", "PhilosophicalConcept", "reincarnation", ["reincarnation", "transmigration"]),
    ("concept/birth-and-death", "PhilosophicalConcept", "birth and death", ["birth", "death", "old age"]),
    ("practice/japa", "SpiritualPractice", "japa", ["japa", "chanting"]),
    ("practice/kirtana", "SpiritualPractice", "kīrtana", ["kīrtana", "kirtana"]),
    ("practice/sadhana", "SpiritualPractice", "sādhana", ["sādhana", "sadhana"]),
    ("practice/renunciation", "SpiritualPractice", "renunciation", ["renunciation", "renounced order"]),
    ("practice/sacrifice", "SpiritualPractice", "sacrifice", ["sacrifice", "yajña", "yajna"]),
    ("practice/meditation", "SpiritualPractice", "meditation", ["meditation", "meditative"]),
    ("concept/atman", "PhilosophicalConcept", "ātman", ["ātman", "atman", "self"]),
    ("concept/bhagavan", "PhilosophicalConcept", "Bhagavān", ["Bhagavān", "Bhagavan"]),
    ("concept/param-brahman", "PhilosophicalConcept", "Param Brahman", ["Param Brahman"]),
    ("concept/three-modes", "PhilosophicalConcept", "modes of material nature", ["modes of material nature", "modes of nature"]),
    ("concept/gunas", "PhilosophicalConcept", "guṇas", ["guṇas", "gunas"]),
    ("concept/false-ego", "PhilosophicalConcept", "false ego", ["false ego"]),
    ("concept/absolute-truth", "PhilosophicalConcept", "Absolute Truth", ["Absolute Truth"]),
    ("concept/transcendental-knowledge", "PhilosophicalConcept", "transcendental knowledge", ["transcendental knowledge"]),
    ("concept/renunciation", "PhilosophicalConcept", "renunciation", ["renunciation"]),
    ("concept/action", "PhilosophicalConcept", "action", ["action", "work"]),
    ("concept/desire", "PhilosophicalConcept", "desire", ["desire", "desires"]),
    ("concept/faith", "PhilosophicalConcept", "faith", ["faith"]),
    ("concept/love-of-godhead", "PhilosophicalConcept", "love of Godhead", ["love of Godhead"]),
    ("concept/perfection-of-life", "PhilosophicalConcept", "perfection of life", ["perfection of life"]),
    ("concept/self-realization", "PhilosophicalConcept", "self-realization", ["self-realization", "self realization"]),
    ("concept/eternal", "PhilosophicalConcept", "eternal", ["eternal"]),
    ("concept/material-world", "PhilosophicalConcept", "material world", ["material world"]),
    ("concept/spiritual-world", "PhilosophicalConcept", "spiritual world", ["spiritual world"]),
    ("concept/field-of-activities", "PhilosophicalConcept", "field of activities", ["field of activities"]),
    ("concept/knower-of-the-field", "PhilosophicalConcept", "knower of the field", ["knower of the field"]),
    ("concept/absolute", "PhilosophicalConcept", "Absolute", ["Absolute"]),
    ("place/vrindavana", "Place", "Vṛndāvana", ["Vṛndāvana", "Vrindavana"]),
    ("place/mathura", "Place", "Mathurā", ["Mathurā", "Mathura"]),
    ("place/dvaraka", "Place", "Dvārakā", ["Dvārakā", "Dvaraka"]),
    ("place/kuruksetra", "Place", "Kurukṣetra", ["Kurukṣetra", "Kurukshetra"]),
    ("place/hastinapura", "Place", "Hastināpura", ["Hastināpura", "Hastinapura"]),
    ("place/india", "Place", "India", ["India"]),
    ("place/america", "Place", "America", ["America"]),
    ("object/pancajanya", "SacredObject", "Pāñcajanya", ["Pāñcajanya", "Pancajanya"]),
    ("object/devadatta", "SacredObject", "Devadatta", ["Devadatta"]),
    ("object/gandiva", "SacredObject", "Gāṇḍīva", ["Gāṇḍīva", "Gandiva"]),
    ("object/conchshell", "SacredObject", "conchshell", ["conchshell", "conchshells"]),
    ("event/battle-of-kuruksetra", "Event", "Battle of Kurukṣetra", ["Kurukṣetra", "Kurukshetra"]),
    ("event/kuruksetra-war", "Event", "Kurukṣetra war", ["Kurukṣetra war", "war of Kurukṣetra"]),
    ("work/bhagavad-gita", "Work", "Bhagavad-gītā", ["Bhagavad-gītā", "Bhagavad-gita"]),
    ("work/srimad-bhagavatam", "Work", "Śrīmad-Bhāgavatam", ["Śrīmad-Bhāgavatam", "Srimad-Bhagavatam", "Bhāgavatam"]),
    ("work/upanishads", "Work", "Upaniṣads", ["Upaniṣads", "Upanishads"]),
]


def sha(data: bytes | str) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def write_jsonl(path: Path, values: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(v, ensure_ascii=False, sort_keys=True) + "\n" for v in
                            sorted(values, key=lambda v: v["id"])), encoding="utf-8")


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def canonical_url(url: str) -> str:
    parsed = urlparse(url)
    path = re.sub(r"/{2,}", "/", parsed.path or "/")
    if not path.endswith("/"):
        path += "/"
    return f"{parsed.scheme.lower() or 'https'}://{parsed.netloc.lower()}{path}"


def url_parts(url: str) -> list[str]:
    return urlparse(canonical_url(url)).path.strip("/").split("/")


def excluded_url(url: str) -> bool:
    path = urlparse(canonical_url(url)).path
    return any(path.startswith(prefix) for prefix in EXCLUDED_PREFIXES)


def normalize_surface(value: str) -> str:
    value = unicodedata.normalize("NFKD", value).casefold()
    value = "".join(c for c in value if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", value).strip()


def entity_id(seed: str) -> str:
    return "entity:vedabase:" + seed


def seed_entities() -> tuple[list[dict], dict[str, list[dict]]]:
    from registry_expansion import normalize_match_surface

    entities = []
    by_id = {}
    aliases: dict[str, list[dict]] = {}
    registry_path = ROOT / "registry" / "accepted.jsonl"
    if registry_path.exists():
        registry_records = read_jsonl(registry_path)
        seed_records = []
        for source in registry_records:
            if source.get("record_type"):
                continue
            forms = set(source.get("aliases", []))
            forms.update(source.get("original_spellings", []))
            forms.update(source.get("alternative_names", []))
            forms.update(source.get("titles_honorifics", []))
            label = source.get("canonical_name") or source.get("label")
            if label:
                forms.add(label)
            seed_records.append((source.get("id"), source.get("type") or source.get("entity_type", "Term"),
                                 label or source.get("id", "unknown"), sorted(forms), source))
    else:
        seed_records = [(entity_id(seed), kind, label, forms, {
            "source": "curated_alias_seed_v1", "status": "candidate"})
                        for seed, kind, label, forms in ENTITY_SEEDS]
    for seed_id, kind, label, forms, source in seed_records:
        if not seed_id:
            continue
        stable_id = seed_id if str(seed_id).startswith("entity:") else entity_id(str(seed_id))
        record = by_id.get(stable_id)
        if record is None:
            record = {"id": stable_id, "type": kind, "label": label,
                      "canonical_name": label, "source": source.get("source", "registry/accepted.jsonl"),
                      "status": source.get("status", "accepted_seed"), "aliases": []}
            by_id[stable_id] = record
            entities.append(record)
        record["aliases"] = sorted(set(record["aliases"]) | set(forms))
        for form in forms:
            bucket = aliases.setdefault(normalize_match_surface(form), [])
            if record not in bucket:
                bucket.append(record)
    return entities, aliases


def evidence_record(passage: dict, start: int, end: int, evidence_class: str) -> dict:
    return {"passage_id": passage["id"], "section_type": passage["section_type"],
            "source_url": passage["url"], "edition_id": passage["edition_id"],
            "text_sha256": passage["text_sha256"], "span": [start, end],
            "quote": passage["content"][start:end], "evidence_class": evidence_class}


def source_ref_targets(value: object) -> list[dict]:
    """Parse only explicit legacy metadata citations into work-level targets.

    The Chroma corpus stores citations such as ``Bhagavad-gītā 7.8`` and
    ``Śrīmad-Bhāgavatam 1.9.6; Bhagavad-gītā 4.3`` in ``source_ref``.  This
    parser deliberately emits a target only when the book label and numeric
    locator are unambiguous; unknown labels remain in the raw metadata and do
    not become graph edges.
    """
    if not isinstance(value, str) or not value.strip():
        return []
    results = []
    for segment_match in re.finditer(r"[^;]+", value):
        segment = segment_match.group(0).strip()
        if not segment:
            continue
        normalized = normalize_surface(segment)
        number = re.search(r"\b\d+(?:\.\d+){1,2}(?:\s*-\s*\d+(?:\.\d+){0,2})?\b", segment)
        if not number:
            continue
        numeric = re.sub(r"\s+", "", number.group(0))
        if normalized.startswith("bhagavad gita") and numeric.count(".") >= 1:
            target_work_id = "work:vedabase:bg"
            target_edition_id = "edition:vedabase:bg:unknown"
            target_reference = "BG " + numeric
        elif normalized.startswith("srimad bhagavatam") and numeric.count(".") >= 2:
            target_work_id = "work:vedabase:sb"
            target_edition_id = "edition:vedabase:sb:unknown"
            target_reference = "SB " + numeric
        elif normalized.startswith("sri isopanisad") and ("mantra" in normalized or numeric):
            target_work_id = "work:vedabase:iso"
            target_edition_id = "edition:vedabase:iso:unknown"
            target_reference = "ISO " + numeric
        else:
            continue
        start = segment_match.start() + len(segment_match.group(0)) - len(segment_match.group(0).lstrip())
        end = start + len(segment)
        results.append({"target_work_id": target_work_id, "target_edition_id": target_edition_id,
                        "target_reference": target_reference, "reference_text": segment,
                        "span": [start, end]})
    return results


def entity_mentions(passages: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    started = time.perf_counter()
    entities, aliases = seed_entities()
    mentions = []
    unresolved = []
    # The registry can contain thousands of aliases. Aho–Corasick scans each
    # passage once and returns all overlapping matches; longest-first ordering
    # below preserves the existing evidence and ambiguity policy.
    from registry_expansion import MultiPatternMatcher

    matcher = MultiPatternMatcher([(normalized, normalized) for normalized in aliases])
    match_count = 0
    for passage in passages:
        occupied: list[tuple[int, int]] = []
        matches = matcher.finditer(passage["content"])
        for match in matches:
            if any(match["start"] < end and match["end"] > start for start, end in occupied):
                continue
            surface = passage["content"][match["start"]:match["end"]]
            candidates = aliases.get(match["normalized"], [])
            start, end = match["start"], match["end"]
            occupied.append((start, end))
            match_count += 1
            if len(candidates) == 1:
                target = candidates[0]
                mentions.append({"id": "mention:" + sha(passage["id"] + str(start) + target["id"])[:24],
                                 "passage_id": passage["id"], "entity_id": target["id"],
                                 "surface": surface, "normalized": normalize_surface(surface),
                                 "span": [start, end], "resolution": "deterministic_alias",
                                 "section_type": passage["section_type"], "status": "resolved"})
            else:
                record = {"id": "mention:" + sha(passage["id"] + str(start) + surface)[:24],
                          "passage_id": passage["id"], "surface": surface,
                          "normalized": normalize_surface(surface), "span": [start, end],
                          "candidate_entity_ids": [x["id"] for x in candidates],
                          "resolution": "ambiguous_alias", "status": "unresolved"}
                unresolved.append(record)
                mentions.append(record)
    write_json(ROOT / "reports" / "entity_extraction_profile.json", {
        "algorithm": "Aho-Corasick",
        "passages": len(passages), "registry_entities": len(entities),
        "normalized_patterns": matcher.patterns, "trie_nodes": len(matcher.nodes),
        "accepted_or_unresolved_matches": match_count,
        "resolved_mentions": sum(row.get("status") == "resolved" for row in mentions),
        "unresolved_mentions": len(unresolved),
        "runtime_seconds": round(time.perf_counter() - started, 3),
        "offset_policy": "original source offsets reconstructed from normalized matcher map",
    })
    return entities, mentions, unresolved


SPEAKER_SECTION_TYPES = {"translation", "synonyms"}
SPEAKER_NAME_MAP = {
    "krishna": entity_id("personality/krishna"),
    "krsna": entity_id("personality/krishna"),
    "arjuna": entity_id("personality/arjuna"),
    "sanjaya": entity_id("personality/sanjaya"),
    "dhrtarastra": entity_id("personality/dhrtarastra"),
}


def _speaker_name_key(value: str) -> str:
    return normalize_surface(value).replace(" ", "")


def _speaker_formula_candidates(passage: dict) -> tuple[list[dict], list[dict], dict]:
    """Extract leading explicit speaker formulas from verse sections only."""
    stats = {"examined": 0, "accepted": 0, "candidate": 0, "rejected_section": 0,
             "rejected_position": 0, "rejected_negated_or_reported": 0,
             "ambiguous_divine_title": 0}
    if passage.get("section_type") not in SPEAKER_SECTION_TYPES:
        stats["rejected_section"] = 1
        return [], [], stats
    text = passage.get("content", "")
    patterns = [
        r"(?P<speaker>Kṛṣṇa|Krishna|Krsna)\s+said\b",
        r"(?P<speaker>Arjuna)\s+said\b",
        r"(?P<speaker>Sañjaya|Sanjaya)\s+said\b",
        r"(?P<speaker>Dhṛtarāṣṭra|Dhritarashtra)\s+said\b",
        r"(?P<speaker>The Supreme Personality of Godhead|Supreme Personality of Godhead)\s+said\b",
        r"(?P<speaker>The Lord|Lord)\s+said\b",
    ]
    accepted, candidates, seen = [], [], set()
    for expression in patterns:
        for match in re.finditer(expression, text, re.IGNORECASE):
            stats["examined"] += 1
            speaker = match.group("speaker")
            if match.start() > 96:
                stats["rejected_position"] += 1
                continue
            prefix = text[:match.start()]
            if prefix.count('"') % 2 or prefix.count("“") != prefix.count("”"):
                stats["rejected_position"] += 1
                continue
            if re.search(r"\b(?:not|never|whether|that|if)\s*$", prefix, re.IGNORECASE):
                stats["rejected_negated_or_reported"] += 1
                continue
            key = (match.start(), match.end(), speaker.casefold())
            if key in seen:
                continue
            seen.add(key)
            speaker_id = SPEAKER_NAME_MAP.get(_speaker_name_key(speaker))
            divine_title = "supreme personality" in speaker.casefold() or speaker.casefold().endswith("lord")
            evidence = evidence_record(passage, match.start(), match.end(), "direct_textual_statement")
            qualifiers = {"section_type": passage.get("section_type"),
                          "speaker_surface": speaker, "quotation_depth": 0,
                          "reported_speech": False,
                          "speaker_resolution": "explicit_named_personality" if speaker_id else "ambiguous_divine_title"}
            base = {"subject": passage["id"], "predicate": "SPOKEN_BY", "object": speaker_id,
                    "source_passage_id": passage["id"], "evidence_class": "direct_textual_statement",
                    "extraction_method": "leading_speaker_formula_v2",
                    "confidence": 1.0 if speaker_id else 0.35, "evidence": evidence,
                    "qualifiers": qualifiers}
            if speaker_id:
                base.update({"id": "assertion:" + sha(passage["id"] + "SPOKEN_BY" + speaker_id)[:24],
                             "review_status": "accepted"})
                accepted.append(base)
                stats["accepted"] += 1
            else:
                base.update({"id": "candidate:" + sha(passage["id"] + "SPOKEN_BY" + speaker)[:24],
                             "review_status": "pending_review",
                             "candidate_reason": "speaker_title_not_contextually_resolved",
                             "ambiguity": {"surface": speaker, "candidate_entity_ids": [],
                                           "reason": "divine title cannot be globally mapped to Kṛṣṇa"}})
                candidates.append(base)
                stats["candidate"] += 1
                if divine_title:
                    stats["ambiguous_divine_title"] += 1
    return accepted, candidates, stats


def semantic_candidates(passages: list[dict], entities: list[dict], mentions: list[dict]) -> tuple[list[dict], list[dict]]:
    entity_lookup = {e["id"]: e for e in entities}
    accepted: list[dict] = []
    candidates: list[dict] = []

    def add(record: dict, accepted_status: bool = False) -> None:
        (accepted if accepted_status else candidates).append(record)

    speaker_stats = Counter()
    for passage in passages:
        text = passage["content"]
        speaker_accepted, speaker_candidates, stats = _speaker_formula_candidates(passage)
        accepted.extend(speaker_accepted)
        candidates.extend(speaker_candidates)
        speaker_stats.update(stats)

        # High-precision relationship phrases. Anything outside these formulas
        # remains a candidate for review rather than being promoted silently.
        phrase_rules = [
            (r"devotee of\s+(Kṛṣṇa|Krishna)", "DEVOTEE_OF", entity_id("personality/krishna")),
            (r"devoted to\s+(Kṛṣṇa|Krishna)", "DEVOTEE_OF", entity_id("personality/krishna")),
            (r"(Kṛṣṇa|Krishna) consciousness", "EXPLAINS_CONCEPT", entity_id("concept/consciousness")),
        ]
        for expression, predicate, object_id in phrase_rules:
            for match in re.finditer(expression, text, re.IGNORECASE):
                # Subject is the containing passage until a contextual resolver
                # identifies a person; this is a candidate, not an asserted person.
                record = {"id": "candidate:" + sha(passage["id"] + predicate + str(match.start()))[:24],
                          "subject": passage["id"], "predicate": predicate, "object": object_id,
                          "source_passage_id": passage["id"],
                          "evidence_class": "attributed_commentary" if passage["section_type"] == "purport" else "direct_textual_statement",
                          "review_status": "pending_review", "extraction_method": "phrase_rule_v1",
                          "confidence": 0.82,
                          "evidence": evidence_record(passage, match.start(), match.end(),
                                                       "attributed_commentary" if passage["section_type"] == "purport" else "direct_textual_statement"),
                          "qualifiers": {"section_type": passage["section_type"], "subject_resolution": "passage_context"}}
                add(record)

        # Definitional and instructional clauses are useful review candidates,
        # but are not accepted without a contextual subject and adjudication.
        for match in re.finditer(r"\b(is called|is known as|means|one must|you should)\b", text, re.IGNORECASE):
            start = max(0, text.rfind(".", 0, match.start()) + 1)
            end = text.find(".", match.end())
            end = len(text) if end < 0 else end + 1
            clause = text[start:end].strip()
            if len(clause) < 25:
                continue
            record = {"id": "candidate:" + sha(passage["id"] + "teaching" + str(start))[:24],
                      "subject": passage["id"], "predicate": "EXPLAINS_CONCEPT",
                      "object": None, "evidence_class": "attributed_commentary" if passage["section_type"] == "purport" else "direct_textual_statement",
                      "source_passage_id": passage["id"],
                      "review_status": "pending_review", "extraction_method": "teaching_clause_rule_v1",
                      "confidence": 0.55,
                      "evidence": evidence_record(passage, start, end,
                                                   "attributed_commentary" if passage["section_type"] == "purport" else "direct_textual_statement"),
                      "qualifiers": {"section_type": passage["section_type"], "requires_entity_linking": True},
                      "text": clause}
            add(record)
    write_json(ROOT / "reports" / "speaker_attribution_audit.json", {
        "version": "speaker-formula-v2-leading-explicit-context",
        "accepted_assertions": sum(1 for row in accepted if row.get("predicate") == "SPOKEN_BY"),
        "candidate_assertions": sum(1 for row in candidates if row.get("predicate") == "SPOKEN_BY"),
        "stats": dict(speaker_stats),
        "rules": [
            "Only translation and synonyms sections are eligible.",
            "Speaker formula must occur in the leading 96 characters outside nested quotation.",
            "Purport authorship and quoted/reporting prose are excluded.",
            "Supreme Personality of Godhead and The Lord remain unresolved titles unless an explicit named speaker formula resolves them."
        ],
        "review_status": "named_formulas_deterministic; ambiguous_titles_pending_review"
    })
    return accepted, candidates


class Fetcher:
    def __init__(self, *, archive_only: bool = False) -> None:
        self.session = requests.Session()
        self.session.headers["User-Agent"] = AGENT
        self.archive_only = archive_only
        if archive_only:
            # Archive-only operations are explicitly local.  The URL safety
            # check in get() still restricts requests to Vedabase, while no
            # robots or page request is made.
            self.robots = RobotFileParser()
            self.robots.parse(["User-agent: *", "Allow: /"])
            self.delay = 0.0
            self.last_request = 0.0
            return
        robots_response = self.session.get(BASE + "/robots.txt", timeout=20)
        robots_response.raise_for_status()
        self.robots = RobotFileParser()
        self.robots.parse(robots_response.text.splitlines())
        self.delay = max(10.0, float(self.robots.crawl_delay(AGENT) or 0))
        self.last_request = 0.0

    def get(self, url: str) -> tuple[bytes, dict]:
        if urlparse(url).netloc != "vedabase.io" or not self.robots.can_fetch(AGENT, url):
            raise ValueError(f"URL outside permitted Vedabase paths: {url}")
        key = sha(url)
        cache = ROOT / "cache" / f"{key}.html"
        compressed_cache = ROOT / "cache" / f"{key}.html.gz"
        meta = ROOT / "cache" / f"{key}.json"
        if cache.exists() and meta.exists():
            return cache.read_bytes(), json.loads(meta.read_text(encoding="utf-8"))
        if compressed_cache.exists() and meta.exists():
            # Source-cache compression is lossless. Keep the original page
            # hash in metadata and transparently restore bytes for the parser
            # without another network request.
            return gzip.decompress(compressed_cache.read_bytes()), json.loads(meta.read_text(encoding="utf-8"))
        # Once the extracted source archive has been verified, the raw HTML
        # payload may be intentionally removed.  Reconstruct a parser-
        # compatible local representation from the archived canonical sections
        # instead of issuing another network request.  The original raw page
        # hash remains in the returned metadata for provenance checks.
        try:
            from source_archive import load_archived_page, render_archived_html
            archived = load_archived_page(url)
        except (ImportError, OSError, ValueError):
            archived = None
        if archived is not None:
            info = {
                "url": url,
                "retrieved_at": archived.get("retrieved_at"),
                "sha256": archived.get("raw_sha256"),
                "etag": archived.get("etag"),
                "last_modified": archived.get("last_modified"),
                "storage_format": "extracted_archive",
                "storage_path": f"data/source_archive/pages/{archived.get('archive_key')}.json.gz",
                "extracted_sha256": archived.get("extracted_sha256"),
            }
            return render_archived_html(archived), info
        if self.archive_only:
            raise FileNotFoundError(f"source is not present in the verified extracted archive: {url}")
        for attempt in range(3):
            wait = self.delay - (time.monotonic() - self.last_request)
            if wait > 0:
                time.sleep(wait)
            self.last_request = time.monotonic()
            try:
                response = self.session.get(url, timeout=30)
                response.raise_for_status()
                if "text/html" not in response.headers.get("Content-Type", ""):
                    raise ValueError(f"Not HTML: {url}")
                data = response.content
                info = {"url": url, "retrieved_at": datetime.now(timezone.utc).isoformat(),
                        "sha256": sha(data), "etag": response.headers.get("ETag"),
                        "last_modified": response.headers.get("Last-Modified")}
                cache.parent.mkdir(parents=True, exist_ok=True)
                cache.write_bytes(data)
                write_json(meta, info)
                return data, info
            except (requests.RequestException, ValueError):
                if attempt == 2:
                    raise
                time.sleep(2 ** attempt)
        raise AssertionError("unreachable")


def inventory(fetcher: Fetcher) -> dict:
    raw, info = fetcher.get(CATALOG)
    soup = BeautifulSoup(raw, "html.parser")
    grid = soup.select_one("main div.grid")
    if grid is None:
        raise ValueError("Book catalog grid missing")
    works = []
    for order, a in enumerate(grid.select('a[href^="/en/library/"]'), 1):
        href = a.get("href", "")
        parts = href.strip("/").split("/")
        if len(parts) != 3:
            continue
        slug = parts[-1]
        works.append({"id": f"work:vedabase:{slug}", "slug": slug,
                      "title": a.get_text(" ", strip=True), "url": urljoin(BASE, href),
                      "source_order": order, "status": "pending",
                      "edition_id": f"edition:vedabase:{slug}:unknown",
                      "edition_note": "Edition not yet verified from title page",
                      "scope": "book"})
    if len(works) < 20 or len({x["slug"] for x in works}) != len(works):
        raise ValueError("Catalog unexpectedly incomplete or duplicate")
    result = {"version": 1, "catalog_url": CATALOG, "catalog_sha256": info["sha256"],
              "discovered_at": info["retrieved_at"], "works": works,
              "excluded_collections": ["/en/library/transcripts/", "/en/library/letters/"]}
    write_json(ROOT / "inventory.json", result)
    return result


def discover(fetcher: Fetcher, urls: list[str]) -> dict:
    """Record immediate children from actual book/chapter navigation pages."""
    inv = json.loads((ROOT / "inventory.json").read_text(encoding="utf-8"))
    works = {w["slug"]: w for w in inv["works"]}
    path = ROOT / "hierarchy.jsonl"
    rows = {r["id"]: r for r in read_jsonl(path)} if path.exists() else {}
    outcomes = []
    for url in urls:
        parts = urlparse(url).path.strip("/").split("/")
        if len(parts) < 3 or parts[:2] != ["en", "library"] or parts[2] not in works:
            raise ValueError(f"Not an inventoried book path: {url}")
        raw, info = fetcher.get(url)
        soup = BeautifulSoup(raw, "html.parser")
        main = soup.find("main")
        if not main or not main.find("h1"):
            raise ValueError(f"No navigation heading: {url}")
        label = main.find("h1").get_text(" ", strip=True)
        prefix = "/" + "/".join(parts) + "/"
        children = []
        seen = set()
        for link in main.find_all("a", href=True):
            if link.find_parent("nav"):
                continue
            href = link["href"]
            child_parts = href.strip("/").split("/")
            if not href.startswith(prefix) or len(child_parts) != len(parts) + 1 or href in seen:
                continue
            seen.add(href)
            children.append({"url": urljoin(BASE, href), "title": link.get_text(" ", strip=True),
                             "source_order": len(children) + 1, "status": "pending"})
        row = {"id": "navigation:vedabase:" + ":".join(parts[2:]),
               "work_id": works[parts[2]]["id"], "url": url, "title": label,
               "raw_sha256": info["sha256"], "retrieved_at": info["retrieved_at"],
               "children": children, "status": "discovered"}
        rows[row["id"]] = row
        outcomes.append({"url": url, "children": len(children)})
        write_jsonl(path, list(rows.values()))
    return {"navigation_pages": len(rows), "outcomes": outcomes}


def navigation_children(soup: BeautifulSoup, url: str) -> list[dict]:
    """Return immediate same-book children in DOM order, preserving combined refs."""
    parts = url_parts(url)
    prefix = "/" + "/".join(parts) + "/"
    children = []
    seen = set()
    for link in soup.find_all("a", href=True):
        if link.find_parent("nav"):
            continue
        href = canonical_url(urljoin(BASE, link["href"]))
        child_parts = url_parts(href)
        if urlparse(href).netloc != "vedabase.io" or excluded_url(href):
            continue
        if not href.startswith(BASE + prefix) or len(child_parts) != len(parts) + 1 or href in seen:
            continue
        seen.add(href)
        children.append({"url": href, "title": link.get_text(" ", strip=True),
                         "source_order": len(children) + 1})
    return children


def page_kind(soup: BeautifulSoup) -> tuple[str, bool]:
    main = soup.find("main")
    if main is None:
        return "failed", False
    has_verse_sections = bool(main.select(".av-devanagari, .av-verse_text, .av-synonyms, .av-translation, .av-purport"))
    has_copy = bool(main.select("div.copy[id]"))
    has_links = bool(main.find_all("a", href=True))
    if has_verse_sections:
        return "verse", has_links
    if has_copy:
        return "prose", has_links
    return "navigation" if has_links else "metadata", has_links


def _load_queue() -> dict:
    path = ROOT / "discovery_queue.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"version": QUEUE_VERSION, "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": None, "items": [], "stats": {}}


def _save_queue(queue: dict) -> None:
    queue["updated_at"] = datetime.now(timezone.utc).isoformat()
    write_json(ROOT / "discovery_queue.json", queue)


def _append_crawl_delta(records: list[dict]) -> None:
    """Durably append page results before advancing the authoritative queue.

    The crawler historically rewrote the complete 100+ MB passage file after
    every page.  A compact append-only delta preserves restart safety while
    allowing bounded snapshot compaction.  Records are keyed by their stable
    URL/id, so replay is idempotent.
    """

    if not records:
        return
    Crawl_DELTA_PATH.parent.mkdir(parents=True, exist_ok=True)
    with Crawl_DELTA_PATH.open("a", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _recover_crawl_delta(passages: dict[str, dict], hierarchy: dict[str, dict]) -> dict:
    """Replay a prior interrupted crawl delta and quarantine malformed lines."""

    if not Crawl_DELTA_PATH.exists():
        return {"records": 0, "passages": 0, "hierarchy": 0, "malformed": 0}
    malformed = []
    passage_count = hierarchy_count = records = 0
    for line_number, line in enumerate(Crawl_DELTA_PATH.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            kind = row.get("kind")
            value = row.get("record") or {}
            if kind == "passage" and value.get("id"):
                passages[str(value["id"])] = value
                passage_count += 1
            elif kind == "hierarchy" and value.get("url"):
                hierarchy[str(value["url"])] = value
                hierarchy_count += 1
            else:
                raise ValueError("unknown delta record kind or missing key")
            records += 1
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            malformed.append({"line": line_number, "error": str(exc), "raw": line[:1000]})
    quarantine_path = None
    if malformed:
        quarantine_path = Crawl_DELTA_PATH.with_suffix(".quarantine.jsonl")
        with quarantine_path.open("a", encoding="utf-8", newline="\n") as handle:
            for row in malformed:
                handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    # Recovered records are now part of the canonical snapshots.  Remove only
    # after both writes succeed; a write failure leaves the delta available for
    # another recovery attempt.
    write_jsonl(ROOT / "hierarchy.jsonl", list(hierarchy.values()))
    write_jsonl(ROOT / "corpus" / "passages.jsonl", list(passages.values()))
    Crawl_DELTA_PATH.unlink()
    return {"records": records, "passages": passage_count, "hierarchy": hierarchy_count,
            "malformed": len(malformed), "quarantine": str(quarantine_path) if quarantine_path else None}


def _compact_crawl_snapshot(passages: dict[str, dict], hierarchy: dict[str, dict],
                            queue: dict, recovered: dict | None = None) -> None:
    """Publish a deterministic canonical snapshot and checkpoint."""

    write_jsonl(ROOT / "hierarchy.jsonl", list(hierarchy.values()))
    write_jsonl(ROOT / "corpus" / "passages.jsonl", list(passages.values()))
    checkpoint = {"parser_version": PARSER_VERSION,
                  "last_crawl": datetime.now(timezone.utc).isoformat(),
                  "passage_count": len(passages), "page_count": len(hierarchy),
                  "queue_stats": queue.get("stats", {}),
                  "crawl_persistence": {"version": "append-delta-v1",
                                         "persist_interval": queue.get("persist_interval"),
                                         "staging_path": str(Crawl_DELTA_PATH.relative_to(ROOT)).replace("\\", "/"),
                                         "recovered_delta": recovered or {}}}
    write_json(ROOT / "corpus" / "checkpoint.json", checkpoint)


def seed_discovery_queue(work_slug: str | None = None) -> dict:
    inv = json.loads((ROOT / "inventory.json").read_text(encoding="utf-8"))
    selected = [w for w in inv["works"] if work_slug is None or w["slug"] == work_slug]
    if not selected:
        raise ValueError(f"Unknown work slug: {work_slug}")
    queue = _load_queue()
    known = {item["url"] for item in queue["items"]}
    for work in selected:
        url = canonical_url(work["url"])
        if url in known:
            continue
        queue["items"].append({"id": "page:" + sha(url)[:24], "url": url,
                               "work_id": work["id"], "depth": 0, "source_order": work["source_order"],
                               "parent_url": None, "status": "pending", "page_type": None,
                               "attempts": 0, "children": 0, "passages": 0})
        known.add(url)
    _save_queue(queue)
    return {"queued_roots": len(selected), "queue_items": len(queue["items"])}


def crawl(max_pages: int = 100, work_slug: str | None = None,
          persist_interval: int = Crawl_PERSIST_INTERVAL) -> dict:
    """Recursively discover and ingest pages with restart-safe queue state."""

    if persist_interval < 1:
        raise ValueError("persist_interval must be positive")
    from storage_manager import assert_ingestion_allowed
    storage_budget = assert_ingestion_allowed()
    seed_discovery_queue(work_slug)
    queue = _load_queue()
    # A process interruption can leave a page marked ``in_progress`` after its
    # last checkpoint.  There is no concurrent crawler in this pipeline, so a
    # new invocation is the recovery boundary: requeue those pages before
    # selecting work.  This preserves resumability and prevents a stranded
    # page from being counted as permanently pending without being retried.
    recovered_in_progress = 0
    for queued_item in queue["items"]:
        if queued_item.get("status") == "in_progress":
            queued_item["status"] = "pending"
            queued_item["last_error"] = "requeued_after_interrupted_crawl"
            recovered_in_progress += 1
    if recovered_in_progress:
        queue.setdefault("stats", {})["recovered_in_progress"] = recovered_in_progress
        _save_queue(queue)
    inv = json.loads((ROOT / "inventory.json").read_text(encoding="utf-8"))
    works = {w["slug"]: w for w in inv["works"]}
    by_url = {item["url"]: item for item in queue["items"]}
    hierarchy_path = ROOT / "hierarchy.jsonl"
    hierarchy = {row["url"]: row for row in read_jsonl(hierarchy_path)} if hierarchy_path.exists() else {}
    passages_path = ROOT / "corpus" / "passages.jsonl"
    passages = {row["id"]: row for row in read_jsonl(passages_path)} if passages_path.exists() else {}
    recovered_delta = _recover_crawl_delta(passages, hierarchy)
    fetcher = Fetcher()
    processed = 0
    discovered = 0
    failed = 0
    passage_added = 0
    pages_since_compaction = 0
    started = time.monotonic()
    queue["persist_interval"] = persist_interval
    while processed < max_pages:
        pending = [x for x in queue["items"] if x["status"] in ("pending", "retry")
                   and (work_slug is None or x["work_id"] == works[work_slug]["id"])]
        if not pending:
            break
        pending.sort(key=lambda x: (x["depth"], x["source_order"], x["url"]))
        item = pending[0]
        item["status"] = "in_progress"
        item["attempts"] += 1
        _save_queue(queue)
        try:
            raw, info = fetcher.get(item["url"])
            soup = BeautifulSoup(raw, "html.parser")
            kind, has_navigation = page_kind(soup)
            work_slug_item = url_parts(item["url"])[2]
            work = works[work_slug_item]
            children = navigation_children(soup, item["url"])
            rows = []
            if kind in ("verse", "prose"):
                rows = parse_page(raw, item["url"], work, info)
                for row in rows:
                    passages[row["id"]] = row
            hierarchy[item["url"]] = {"id": "navigation:vedabase:" + ":".join(url_parts(item["url"])[2:]),
                                       "work_id": work["id"], "url": item["url"],
                                       "title": soup.find("main").find("h1").get_text(" ", strip=True),
                                       "raw_sha256": info["sha256"], "retrieved_at": info["retrieved_at"],
                                       "status": "completed", "page_type": kind,
                                       "has_navigation": has_navigation, "children": [dict(c, status="pending") for c in children]}
            for child in children:
                child_url = child["url"]
                if child_url in by_url:
                    continue
                child_item = {"id": "page:" + sha(child_url)[:24], "url": child_url,
                              "work_id": work["id"], "depth": item["depth"] + 1,
                              "source_order": child["source_order"], "parent_url": item["url"],
                              "status": "pending", "page_type": None, "attempts": 0,
                              "children": 0, "passages": 0}
                queue["items"].append(child_item)
                by_url[child_url] = child_item
                discovered += 1
            item.update({"status": "completed", "page_type": kind, "children": len(children),
                         "passages": len(rows), "raw_sha256": info["sha256"],
                         "completed_at": datetime.now(timezone.utc).isoformat(), "last_error": None})
            # Append the page result before queue advancement.  If the process
            # stops before compaction, the next invocation replays this delta.
            _append_crawl_delta(
                [{"kind": "hierarchy", "record": hierarchy[item["url"]]}] +
                [{"kind": "passage", "record": row} for row in rows]
            )
            passage_added += len(rows)
            processed += 1
            pages_since_compaction += 1
        except Exception as exc:  # bounded retry state, never silent drop
            item["last_error"] = f"{type(exc).__name__}: {exc}"
            if item["attempts"] < 3:
                item["status"] = "retry"
            else:
                item["status"] = "failed"
                failed += 1
            processed += 1
        queue["stats"] = {"completed": sum(x["status"] == "completed" for x in queue["items"]),
                          "pending": sum(x["status"] in ("pending", "retry", "in_progress") for x in queue["items"]),
                          "failed": sum(x["status"] == "failed" for x in queue["items"]),
                          "last_batch_pages": processed}
        if pages_since_compaction >= persist_interval:
            _compact_crawl_snapshot(passages, hierarchy, queue, recovered_delta)
            Crawl_DELTA_PATH.unlink(missing_ok=True)
            pages_since_compaction = 0
        _save_queue(queue)
    if pages_since_compaction:
        _compact_crawl_snapshot(passages, hierarchy, queue, recovered_delta)
        Crawl_DELTA_PATH.unlink(missing_ok=True)
    return {"processed_pages": processed, "new_navigation_items": discovered,
            "passages_added": passage_added, "failed_pages": failed,
            "recovered_in_progress": recovered_in_progress,
            "recovered_delta": recovered_delta, "storage_budget": storage_budget,
            "queue_stats": queue["stats"], "elapsed_seconds": round(time.monotonic() - started, 2)}


def parse_page(raw: bytes, url: str, work: dict, retrieved: dict) -> list[dict]:
    soup = BeautifulSoup(raw, "html.parser")
    main = soup.find("main")
    if not main or not main.find("h1"):
        raise ValueError(f"No canonical heading: {url}")
    title = main.find("h1").get_text(" ", strip=True)
    path = urlparse(url).path.strip("/").split("/")[3:]
    page_key = ".".join(path)
    breadcrumb = [x.get_text(" ", strip=True) for x in main.select('nav[aria-label="Breadcrumb"] a')]
    common = {"work_id": work["id"], "edition_id": work["edition_id"],
              "edition_status": "unknown", "url": url, "title": title,
              "hierarchy": breadcrumb + [title], "reference": title, "language": "en",
              "raw_sha256": retrieved["sha256"], "ingested_at": retrieved["retrieved_at"],
              "parser_version": PARSER_VERSION, "rights_policy": "local_only_scope_unconfirmed",
              "status": "imported", "author_credit": None,
              "source_kind": "direct_vedabase",
              "missing_fields": ["verified_edition", "passage_author_credit"]}
    rows = []
    sections = main.select(".av-devanagari, .av-verse_text, .av-synonyms, .av-translation, .av-purport")
    if sections:
        for order, section in enumerate(sections, 1):
            kind = next((v for k, v in SECTION_TYPES.items() if k in section.get("class", [])), None)
            body = section.select_one("div.copy[id]")
            if not kind or body is None:
                continue
            content = body.get_text("\n", strip=True)
            if not content:
                continue
            row = dict(common, id=f"passage:vedabase:{work['slug']}:{page_key}:{kind}",
                       section_type=kind, source_order=order, anchor=body.get("id"),
                       content=content, text_sha256=sha(content))
            row["language"] = ("sa" if kind in ("original", "transliteration")
                               else "bn" if kind == "bengali" else "en")
            rows.append(row)
    else:
        for order, body in enumerate(main.select("div.copy[id]"), 1):
            if body.find("h1") or body.find_parent("nav"):
                continue
            content = body.get_text("\n", strip=True)
            if not content:
                continue
            # Chapter index pages contain a linked English summary for each
            # verse. Preserve that material as a chapter summary, distinct from
            # prose paragraphs and from the full verse page sections.
            linked_child = any(
                canonical_url(urljoin(BASE, a["href"])).startswith(canonical_url(url).rstrip("/") + "/")
                for a in body.find_all("a", href=True)
            )
            section_type = "chapter_summary" if linked_child else "prose"
            rows.append(dict(common, id=f"passage:vedabase:{work['slug']}:{page_key}:p{order:04d}",
                             section_type=section_type, source_order=order, anchor=body.get("id"),
                             content=content, text_sha256=sha(content)))
    if not rows:
        raise ValueError(f"No passage sections: {url}")
    return rows


def ingest(fetcher: Fetcher, urls: list[str]) -> dict:
    from storage_manager import assert_ingestion_allowed
    storage_budget = assert_ingestion_allowed()
    inv = json.loads((ROOT / "inventory.json").read_text(encoding="utf-8"))
    works = {w["slug"]: w for w in inv["works"]}
    path = ROOT / "corpus" / "passages.jsonl"
    rows = {r["id"]: r for r in read_jsonl(path)} if path.exists() else {}
    outcomes = []
    for url in urls:
        parts = urlparse(url).path.strip("/").split("/")
        if len(parts) < 4 or parts[:2] != ["en", "library"] or parts[2] not in works:
            raise ValueError(f"Not an inventoried book passage: {url}")
        raw, info = fetcher.get(url)
        parsed = parse_page(raw, url, works[parts[2]], info)
        for row in parsed:
            rows[row["id"]] = row
        outcomes.append({"url": url, "passages": len(parsed), "raw_sha256": info["sha256"]})
    write_jsonl(path, list(rows.values()))
    write_json(ROOT / "corpus" / "checkpoint.json", {"parser_version": PARSER_VERSION,
                                                        "outcomes": outcomes, "passage_count": len(rows)})
    return {"passages": len(rows), "outcomes": outcomes, "storage_budget": storage_budget}


def reclassify_summaries() -> dict:
    """Repair records created by the pilot parser before summary typing existed."""
    passage_path = ROOT / "corpus" / "passages.jsonl"
    hierarchy_path = ROOT / "hierarchy.jsonl"
    passages = read_jsonl(passage_path)
    hierarchy = {row["url"]: row for row in read_jsonl(hierarchy_path)}
    changed = 0
    for passage in passages:
        row = hierarchy.get(canonical_url(passage["url"]))
        if (row and row.get("children") and passage["section_type"] == "prose"
                and urlparse(canonical_url(passage["url"])).path.count("/") >= 5):
            passage["section_type"] = "chapter_summary"
            changed += 1
    write_jsonl(passage_path, passages)
    return {"reclassified_chapter_summaries": changed, "passages": len(passages)}


def _publish_graph_stage(stage: Path, graph_root: Path) -> dict:
    """Publish a validated staged snapshot while retaining rollback files."""
    snapshot_id = stage.name
    backup_root = graph_root / ".previous" / snapshot_id
    backup_root.mkdir(parents=True, exist_ok=True)
    staged_files = [path for path in stage.rglob("*") if path.is_file()]
    replaced = []
    reused_files = []
    rollback_hardlinked = 0
    rollback_copied = 0
    try:
        for source in staged_files:
            relative = source.relative_to(stage)
            target = graph_root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                backup = backup_root / relative
                backup.parent.mkdir(parents=True, exist_ok=True)
                # The current graph file is immutable for this publication.
                # Link it into the rollback snapshot when possible; atomic
                # replacement below detaches the new graph path. Fall back to
                # a byte-for-byte copy on filesystems that reject hard links.
                temporary_backup = backup.with_name(backup.name + ".tmp")
                temporary_backup.unlink(missing_ok=True)
                try:
                    os.link(target, temporary_backup)
                    rollback_hardlinked += 1
                except OSError:
                    shutil.copy2(target, temporary_backup)
                    rollback_copied += 1
                os.replace(temporary_backup, backup)
        # Each file replacement is atomic. The validated manifest/checkpoint are
        # replaced last so readers never mistake a failed stage for a snapshot.
        staged_files.sort(key=lambda path: (path.name in {"manifest.json", "build_checkpoint.json"}, str(path)))
        for source in staged_files:
            relative = source.relative_to(stage)
            target = graph_root / relative
            if target.exists() and _file_sha256(source) == _file_sha256(target):
                # The validated staged artifact is byte-identical to the
                # published one.  Keep the existing inode and discard only
                # the temporary copy; this avoids needless writes and keeps
                # downstream mtimes stable for dependency-aware consumers.
                source.unlink()
                reused_files.append(str(relative).replace("\\", "/"))
                continue
            os.replace(source, target)
            replaced.append(relative)
        publication = {
            "status": "published_validated_snapshot", "snapshot_id": snapshot_id,
            "artifact_count": len(staged_files), "rollback_path": str(backup_root.relative_to(ROOT)),
            "reused_files": reused_files,
            "reused_file_count": len(reused_files),
            "rollback_storage": {
                "hardlinked_files": rollback_hardlinked,
                "copied_files": rollback_copied,
                "mode": "hardlink_preferred_copy_fallback",
            },
        }
        # Snapshot retention is deliberately post-publication and bounded. A
        # failure to prune old derived backups must not invalidate the already
        # validated publication; it is reported for the next cleanup run.
        try:
            from storage_manager import _policy, prune_graph_snapshots
            retention = int((_policy().get("snapshot_retention") or {}).get("rollback_snapshots", 1))
            publication["retention"] = prune_graph_snapshots(
                keep=retention, dry_run=False, protected=[snapshot_id]
            )
        except Exception as exc:  # pragma: no cover - defensive cleanup path
            publication["retention"] = {"status": "deferred", "error": str(exc)}
        write_json(graph_root / "publication.json", publication)
        shutil.rmtree(stage, ignore_errors=True)
        return {"status": "published_validated_snapshot", "snapshot_id": snapshot_id,
                "artifact_count": len(staged_files), "rollback_path": str(backup_root.relative_to(ROOT)),
                "reused_files": reused_files,
                "reused_file_count": len(reused_files),
                "rollback_storage": publication.get("rollback_storage"),
                "retention": publication.get("retention")}
    except Exception:
        # Restore every replaced file for which a prior copy exists. Files with
        # no prior copy are removed so a failed first build cannot leave a
        # partial graph that looks valid.
        for relative in reversed(replaced):
            target = graph_root / relative
            backup = backup_root / relative
            if backup.exists():
                os.replace(backup, target)
            elif target.exists():
                target.unlink()
        raise


def _post_publication_source_cleanup() -> dict:
    """Archive and safely remove raw source payloads after graph publication.

    The extracted source archive is the durable source layer.  Raw HTML is
    removed only after the archive has been built and independently verified;
    ``storage_manager.cleanup`` performs the final raw-hash and graph-integrity
    gates before unlinking anything.  Any failure is reported as deferred so a
    valid graph publication is never rolled back merely because disposable
    source-cache cleanup needs a later retry.
    """
    cache_root = ROOT / "cache"
    raw_paths = sorted([*cache_root.glob("*.html"), *cache_root.glob("*.html.gz")])
    result: dict[str, Any] = {
        "version": "post-publication-source-cleanup-v1",
        "raw_payload_count_before": len(raw_paths),
        "raw_payload_bytes_before": sum(path.stat().st_size for path in raw_paths if path.exists()),
    }
    if not raw_paths:
        result.update({"status": "not_needed", "reason": "no_raw_source_payloads"})
        return result

    try:
        from source_archive import build_archive, verify_archive
        from storage_manager import _policy, cleanup

        source_policy = (_policy().get("source_cache") or {})
        if not source_policy.get("purge_raw_after_archive_verification", False):
            result.update({"status": "disabled", "reason": "purge_raw_after_archive_verification_false"})
            return result

        archive_build = build_archive(overwrite=False)
        archive_verification = verify_archive()
        result["archive_build"] = {
            "metadata_pages_seen": archive_build.get("metadata_pages_seen"),
            "archived_pages": archive_build.get("archived_pages"),
            "total_sections": archive_build.get("total_sections"),
            "reused_pages": archive_build.get("reused_pages"),
            "missing_payload_count": len(archive_build.get("missing_payloads") or []),
            "runtime_seconds": archive_build.get("runtime_seconds"),
        }
        result["archive_verification"] = {
            "status": archive_verification.get("status"),
            "index_rows": archive_verification.get("index_rows"),
            "corpus_correspondence_checked": archive_verification.get("corpus_correspondence_checked"),
            "failure_count": archive_verification.get("failure_count"),
            "runtime_seconds": archive_verification.get("runtime_seconds"),
        }
        if archive_verification.get("status") != "passed":
            result.update({"status": "deferred", "reason": "source_archive_verification_failed"})
            return result

        cleanup_report = cleanup(
            execute=True,
            compress_source_cache=False,
            prune_snapshots=False,
            purge_source_cache=True,
        )
        # Keep the standalone cleanup receipt synchronized when publication
        # invokes the storage manager directly (the CLI writes this file in
        # its own command wrapper).  The graph validation report contains the
        # same result, but this path is the canonical operator-facing receipt.
        write_json(ROOT / "reports" / "storage_cleanup.json", cleanup_report)
        remaining = sorted([*cache_root.glob("*.html"), *cache_root.glob("*.html.gz")])
        purge_actions = (cleanup_report.get("actions") or {}).get("source_purge") or []
        result.update({
            "status": cleanup_report.get("status", "cleanup_complete"),
            "raw_payload_count_after": len(remaining),
            "raw_payload_bytes_after": sum(path.stat().st_size for path in remaining if path.exists()),
            "purged_payload_count": sum(row.get("status") == "removed_after_archive_verification" for row in purge_actions),
            "reclaimed_bytes": cleanup_report.get("reclaimed_bytes", 0),
            "cleanup_report": "reports/storage_cleanup.json",
            "source_cache_verification": {
                "status": (cleanup_report.get("source_cache_verification") or {}).get("status"),
                "failure_count": len((cleanup_report.get("source_cache_verification") or {}).get("failures") or []),
            },
        })
        return result
    except Exception as exc:  # pragma: no cover - defensive post-publication path
        result.update({"status": "deferred", "reason": "source_cleanup_error",
                       "error": f"{type(exc).__name__}: {exc}"})
        return result


def _build_impl(use_extraction_cache: bool = False, force_extraction: bool = False,
                auto_source_cleanup: bool = True, publish: bool = True) -> dict:
    passages = read_jsonl(ROOT / "corpus" / "passages.jsonl")
    inv = json.loads((ROOT / "inventory.json").read_text(encoding="utf-8"))
    used = {p["work_id"] for p in passages}
    # Referenced works are nodes even when their own passages are not ingested yet.
    for p in passages:
        if p["section_type"] == "prose":
            for work in inv["works"]:
                if work["id"] != p["work_id"] and any(
                    re.search(re.escape(label), p["content"], re.IGNORECASE)
                    for label in [work["title"], *WORK_TITLE_ALIASES.get(work["slug"], [])]
                ):
                    used.add(work["id"])
        for target in source_ref_targets(p.get("source_ref")):
            used.add(target["target_work_id"])
    entities = []
    assertions = []
    references = []
    extraction_cache_result = None
    if use_extraction_cache:
        from incremental_extraction import load_cached_outputs, run as run_incremental_extraction
        extraction_cache_result = run_incremental_extraction(passages=passages, force=force_extraction)
        semantic_entities, mentions, unresolved_mentions = load_cached_outputs()
    else:
        semantic_entities, mentions, unresolved_mentions = entity_mentions(passages)
    for work in inv["works"]:
        if work["id"] not in used:
            continue
        entities.extend([{"id": work["id"], "type": "Work", "label": work["title"]},
                         {"id": work["edition_id"], "type": "Edition", "label": work["title"],
                          "edition_status": "unknown"}])
    for p in passages:
        entities.append({"id": p["id"], "type": "TextSection", "label": p["reference"],
                         "section_type": p["section_type"], "text_sha256": p["text_sha256"]})
        for pred, target in (("PART_OF", p["edition_id"]), ("BELONGS_TO_WORK", p["work_id"])):
            assertions.append({"id": "assertion:" + sha(p["id"] + pred + target)[:24],
                               "subject": p["id"], "predicate": pred, "object": target,
                               "evidence_class": "deterministic_structure", "review_status": "accepted",
                               "extraction_method": "page_hierarchy_v1", "source_passage_id": p["id"],
                               "evidence": {"passage_id": p["id"], "section_type": p["section_type"],
                                            "edition_id": p["edition_id"], "url": p["url"],
                                            "text_sha256": p["text_sha256"], "locator": p["anchor"]}})
        # Exact catalog titles only. A title mention proves a work reference, not
        # a verse quotation, doctrinal relation, or identity between editions.
        if p["section_type"] == "prose":
            for work in inv["works"]:
                if work["id"] == p["work_id"]:
                    continue
                labels = [work["title"], *WORK_TITLE_ALIASES.get(work["slug"], [])]
                for match in (m for label in labels for m in re.finditer(re.escape(label), p["content"], re.IGNORECASE)):
                    # Include both span endpoints and the matched surface in
                    # the key: catalog titles and aliases can overlap at the
                    # same start offset (for example, a short title inside a
                    # longer edition title).
                    ref_id = "reference:" + sha(p["id"] + work["id"] +
                                                  str(match.start()) + str(match.end()) +
                                                  match.group())[:24]
                    references.append({"id": ref_id, "source_passage_id": p["id"],
                                       "target_work_id": work["id"], "target_edition_id": None,
                                       "reference_text": match.group(), "span": [match.start(), match.end()],
                                       "resolution_status": "work_resolved_edition_unresolved",
                                       "method": "exact_catalog_title_v1"})
                    assertions.append({"id": "assertion:" + sha(ref_id + "REFERS_TO")[:24],
                                       "subject": p["id"], "predicate": "REFERS_TO", "object": work["id"],
                                       "evidence_class": "direct_textual_reference", "review_status": "accepted",
                                       "extraction_method": "exact_catalog_title_v1", "source_passage_id": p["id"],
                                       "evidence": {"passage_id": p["id"], "section_type": p["section_type"],
                                                    "edition_id": p["edition_id"], "source_url": p["url"],
                                                    "text_sha256": p["text_sha256"], "locator": p["anchor"],
                                                    "span": [match.start(), match.end()], "quote": match.group()}})
        # The supplied Chroma metadata contains explicit cross-book citations
        # for a subset of supplementary passages. Preserve those citations as
        # structured, work-resolved references; they are not inferred from
        # nearby prose and therefore use the metadata field as their evidence
        # locator.
        for target in source_ref_targets(p.get("source_ref")):
            ref_id = "reference:" + sha(p["id"] + target["target_work_id"] +
                                         target["target_reference"] + str(target["span"]))[:24]
            references.append({"id": ref_id, "source_passage_id": p["id"],
                               "target_work_id": target["target_work_id"],
                               "target_edition_id": target["target_edition_id"],
                               "target_reference": target["target_reference"],
                               "reference_text": target["reference_text"],
                               "span": target["span"],
                               "resolution_status": "work_and_locator_resolved_edition_unresolved",
                               "method": "legacy_source_ref_v1"})
            assertions.append({"id": "assertion:" + sha(ref_id + "REFERS_TO")[:24],
                               "subject": p["id"], "predicate": "REFERS_TO",
                               "object": target["target_work_id"],
                               "evidence_class": "structured_source_reference",
                               "review_status": "accepted",
                               "extraction_method": "legacy_source_ref_v1",
                               "source_passage_id": p["id"],
                               "evidence": {"passage_id": p["id"], "section_type": p["section_type"],
                                            "edition_id": p["edition_id"], "source_url": p["url"],
                                            "text_sha256": p["text_sha256"], "metadata_field": "source_ref",
                                            "source_ref": p["source_ref"], "span": target["span"],
                                            "quote": target["reference_text"],
                                            "target_reference": target["target_reference"]}})
    observed_entity_ids = {m["entity_id"] for m in mentions if m.get("status") == "resolved"}
    observed_mention_counts = Counter(m["entity_id"] for m in mentions if m.get("status") == "resolved")
    for entity in semantic_entities:
        if entity["id"] in observed_entity_ids:
            # Preserve registry status/provenance.  A corpus observation is not
            # the same thing as scholarly verification or promotion approval.
            entity["observed_in_corpus"] = True
            entity["observed_mention_count"] = observed_mention_counts.get(entity["id"], 0)
            entity["graph_observation_status"] = "observed_resolved_mention"
            entities.append(entity)
    semantic_assertions, candidate_assertions = semantic_candidates(passages, semantic_entities, mentions)
    # The strict contextual relationship extractor is part of compilation, not
    # a disconnected report.  It reuses its per-passage cache and consumes the
    # same registry/disambiguation dependencies as the graph build.
    from semantic_relationships import (load_approved_relationships,
                                        run as run_relationship_extraction)
    relationship_report = run_relationship_extraction(force=force_extraction)
    relationship_candidates = read_jsonl(ROOT / "graph" / "candidates" / "semantic_relationships.jsonl")
    # Open-world endpoint corrections are candidate-only.  They are kept
    # outside the strict snapshot/ledger so unresolved identities cannot be
    # silently promoted by an existing review decision.
    open_world_relationship_path = ROOT / "graph" / "candidates" / "open_world_relationships.jsonl"
    open_world_entity_path = ROOT / "graph" / "candidates" / "open_world_entities.jsonl"
    open_world_relationships = read_jsonl(open_world_relationship_path) if open_world_relationship_path.exists() else []
    open_world_entities = read_jsonl(open_world_entity_path) if open_world_entity_path.exists() else []
    groq_relationship_path = ROOT / "graph" / "candidates" / "groq_semantic_relationships.jsonl"
    groq_entity_path = ROOT / "graph" / "candidates" / "groq_semantic_entities.jsonl"
    groq_event_path = ROOT / "graph" / "candidates" / "groq_semantic_events.jsonl"
    groq_relationships = read_jsonl(groq_relationship_path) if groq_relationship_path.exists() else []
    groq_entities = read_jsonl(groq_entity_path) if groq_entity_path.exists() else []
    groq_events = read_jsonl(groq_event_path) if groq_event_path.exists() else []
    hf_relationship_path = ROOT / "graph" / "candidates" / "hf_space_semantic_relationships.jsonl"
    hf_entity_path = ROOT / "graph" / "candidates" / "hf_space_semantic_entities.jsonl"
    hf_event_path = ROOT / "graph" / "candidates" / "hf_space_semantic_events.jsonl"
    hf_relationships = read_jsonl(hf_relationship_path) if hf_relationship_path.exists() else []
    hf_entities = read_jsonl(hf_entity_path) if hf_entity_path.exists() else []
    hf_events = read_jsonl(hf_event_path) if hf_event_path.exists() else []
    portable_relationship_path = ROOT / "graph" / "candidates" / "portable_cloud_relationships.jsonl"
    portable_entity_path = ROOT / "graph" / "candidates" / "portable_cloud_entities.jsonl"
    portable_event_path = ROOT / "graph" / "candidates" / "portable_cloud_events.jsonl"
    portable_relationships = read_jsonl(portable_relationship_path) if portable_relationship_path.exists() else []
    portable_entities = read_jsonl(portable_entity_path) if portable_entity_path.exists() else []
    portable_events = read_jsonl(portable_event_path) if portable_event_path.exists() else []
    # Semantic production is a local, source-grounded candidate track.  Its
    # rows enter the same candidate lifecycle as Groq/HF/portable workers, but
    # are never promoted by compilation without an explicit review decision.
    semantic_production_relationship_path = ROOT / "graph" / "candidates" / "semantic_production_relationships.jsonl"
    semantic_production_entity_path = ROOT / "graph" / "candidates" / "semantic_production_entities.jsonl"
    semantic_production_relationships = (read_jsonl(semantic_production_relationship_path)
                                         if semantic_production_relationship_path.exists() else [])
    semantic_production_entities = (read_jsonl(semantic_production_entity_path)
                                    if semantic_production_entity_path.exists() else [])
    in_agent_relationship_path = ROOT / "graph" / "candidates" / "in_agent_semantic_relationships.jsonl"
    in_agent_entity_path = ROOT / "graph" / "candidates" / "in_agent_semantic_entities.jsonl"
    in_agent_event_path = ROOT / "graph" / "candidates" / "in_agent_semantic_events.jsonl"
    in_agent_relationships = (read_jsonl(in_agent_relationship_path)
                              if in_agent_relationship_path.exists() else [])
    in_agent_entities = (read_jsonl(in_agent_entity_path)
                         if in_agent_entity_path.exists() else [])
    in_agent_events = (read_jsonl(in_agent_event_path)
                       if in_agent_event_path.exists() else [])
    reviewed_relationships, relationship_review_meta = load_approved_relationships()
    reviewed_by_candidate = {
        (row.get("candidate_id") or row.get("candidate", {}).get("id")): row
        for row in reviewed_relationships
        if row.get("candidate_id") or row.get("candidate", {}).get("id")
    }
    accepted_relationships = []
    for relationship in relationship_candidates:
        candidate_id = relationship.get("id")
        if candidate_id in reviewed_by_candidate:
            decision = reviewed_by_candidate[candidate_id]
            reviewed_candidate = dict(relationship)
            reviewed_candidate.update({
                "review_status": "provisionally_accepted",
                "verification_status": "machine_verified_provisional",
                "review_decision_id": decision.get("review_decision_id", decision.get("id")),
                "human_reviewed": False,
            })
            candidate_assertions.append(reviewed_candidate)
            accepted_relationships.append(decision)
        else:
            candidate_assertions.append(relationship)
    candidate_assertions.extend(open_world_relationships)
    # Groq output is an independently checkpointed model-candidate layer. It
    # is deliberately never matched to the deterministic review ledger.
    candidate_assertions.extend(groq_relationships)
    # Hugging Face Space output is an independently checkpointed model layer
    # and is also never matched to the deterministic review ledger.
    candidate_assertions.extend(hf_relationships)
    # Portable worker output follows the same candidate-only boundary as Groq
    # and the optional HF provider. Imported rows enter this compiler and are
    # still excluded from accepted assertions without an explicit review row.
    candidate_assertions.extend(portable_relationships)
    # Direct coding-agent source review follows the same boundary.  Candidate
    # entities are staged separately below and intentionally do not become
    # graph entities until identity review promotes them.
    candidate_assertions.extend(semantic_production_relationships)
    # Actual coding-agent interpretations are independently validated by the
    # task exchange and remain candidate-only until the normal review ledger
    # authorizes promotion.
    candidate_assertions.extend(in_agent_relationships)
    observed_ids = {entity["id"] for entity in entities}
    unresolved_semantic = []
    valid_semantic = []
    for assertion in semantic_assertions:
        if assertion["object"] not in observed_ids:
            assertion["id"] = "candidate:" + sha(assertion["id"] + ":unresolved-target")[:24]
            assertion["review_status"] = "pending_review"
            assertion["candidate_reason"] = "target_alias_ambiguous_or_unobserved"
            unresolved_semantic.append(assertion)
        else:
            valid_semantic.append(assertion)
    semantic_assertions = valid_semantic
    for reviewed in accepted_relationships:
        assertion = dict(reviewed)
        assertion.pop("candidate", None)
        if assertion.get("subject") in observed_ids and assertion.get("object") in observed_ids:
            semantic_assertions.append(assertion)
        else:
            assertion["review_status"] = "pending_review"
            assertion["candidate_reason"] = "reviewed_endpoint_not_observed_in_current_compile"
            candidate_assertions.append(assertion)
    candidate_assertions.extend(unresolved_semantic)
    assertions.extend(semantic_assertions)
    entities = list({entity["id"]: entity for entity in entities}.values())
    graph_root = ROOT / "graph"
    stage = graph_root / ".staging" / ("build-" + sha(str(time.time_ns()))[:16])
    stage.mkdir(parents=True, exist_ok=False)
    out = stage
    write_jsonl(out / "entities.jsonl", entities)
    write_jsonl(out / "assertions.jsonl", assertions)
    write_jsonl(out / "mentions.jsonl", mentions)
    write_jsonl(out / "references.jsonl", references)
    # Event extraction is intentionally scoped to the deterministic semantic
    # pilot during this milestone.  Event rows remain explicitly pending review
    # and are not flattened into accepted assertions.
    from semantic_engine import _event_records, _load_selected_passages
    pilot_event_passages = _load_selected_passages(200)
    event_records = _event_records(pilot_event_passages, {})
    write_jsonl(out / "events.jsonl", event_records)
    write_jsonl(out / "candidates" / "events.jsonl", event_records)
    write_jsonl(out / "candidates" / "assertions.jsonl", candidate_assertions)
    write_jsonl(out / "candidates" / "open_world_relationships.jsonl", open_world_relationships)
    write_jsonl(out / "candidates" / "open_world_entities.jsonl", open_world_entities)
    if groq_relationship_path.exists():
        write_jsonl(out / "candidates" / "groq_semantic_relationships.jsonl", groq_relationships)
    if groq_entity_path.exists():
        write_jsonl(out / "candidates" / "groq_semantic_entities.jsonl", groq_entities)
    if groq_event_path.exists():
        write_jsonl(out / "candidates" / "groq_semantic_events.jsonl", groq_events)
    if hf_relationship_path.exists():
        write_jsonl(out / "candidates" / "hf_space_semantic_relationships.jsonl", hf_relationships)
    if hf_entity_path.exists():
        write_jsonl(out / "candidates" / "hf_space_semantic_entities.jsonl", hf_entities)
    if hf_event_path.exists():
        write_jsonl(out / "candidates" / "hf_space_semantic_events.jsonl", hf_events)
    if portable_relationship_path.exists():
        write_jsonl(out / "candidates" / "portable_cloud_relationships.jsonl", portable_relationships)
    if portable_entity_path.exists():
        write_jsonl(out / "candidates" / "portable_cloud_entities.jsonl", portable_entities)
    if portable_event_path.exists():
        write_jsonl(out / "candidates" / "portable_cloud_events.jsonl", portable_events)
    if semantic_production_relationship_path.exists():
        write_jsonl(out / "candidates" / "semantic_production_relationships.jsonl",
                    semantic_production_relationships)
    if semantic_production_entity_path.exists():
        write_jsonl(out / "candidates" / "semantic_production_entities.jsonl",
                    semantic_production_entities)
    if in_agent_relationship_path.exists():
        write_jsonl(out / "candidates" / "in_agent_semantic_relationships.jsonl",
                    in_agent_relationships)
    if in_agent_entity_path.exists():
        write_jsonl(out / "candidates" / "in_agent_semantic_entities.jsonl",
                    in_agent_entities)
    if in_agent_event_path.exists():
        write_jsonl(out / "candidates" / "in_agent_semantic_events.jsonl",
                    in_agent_events)
    write_jsonl(out / "review" / "unresolved_mentions.jsonl", unresolved_mentions)
    relationship_decisions_path = ROOT / "graph" / "review" / "relationship_review_decisions.jsonl"
    accepted_relationships_path = ROOT / "graph" / "review" / "accepted_relationships.jsonl"
    write_jsonl(out / "review" / "relationship_review_decisions.jsonl",
                read_jsonl(relationship_decisions_path) if relationship_decisions_path.exists() else [])
    write_jsonl(out / "review" / "accepted_relationships.jsonl",
                read_jsonl(accepted_relationships_path) if accepted_relationships_path.exists() else [])
    write_jsonl(out / "provenance.jsonl", [{"id": "provenance:" + a["id"],
                                            "assertion_id": a["id"], **a["evidence"]}
                                           for a in assertions if "evidence" in a])
    build_manifest = {"version": 1, "parser_version": PARSER_VERSION,
                                        "inventory_sha256": sha((ROOT / "inventory.json").read_bytes()),
                                        "passages_sha256": sha((ROOT / "corpus" / "passages.jsonl").read_bytes()),
                                        "entity_count": len(entities), "assertion_count": len(assertions),
                                        "event_count": len(event_records), "event_scope": "deterministic_semantic_pilot",
                                        "reference_count": len(references),
                                        "semantic_entity_count": len(observed_entity_ids),
                                        "semantic_relationship_candidate_count": len(relationship_candidates),
                                        "semantic_relationship_accepted_count": len(accepted_relationships),
                                        "open_world_relationship_candidate_count": len(open_world_relationships),
                                        "open_world_entity_candidate_count": len(open_world_entities),
                                        "groq_model_relationship_candidate_count": len(groq_relationships),
                                        "groq_model_entity_candidate_count": len(groq_entities),
                                        "groq_model_event_candidate_count": len(groq_events),
                                        "hf_space_model_relationship_candidate_count": len(hf_relationships),
                                        "hf_space_model_entity_candidate_count": len(hf_entities),
                                        "hf_space_model_event_candidate_count": len(hf_events),
                                        "portable_cloud_relationship_candidate_count": len(portable_relationships),
                                        "portable_cloud_entity_candidate_count": len(portable_entities),
                                        "portable_cloud_event_candidate_count": len(portable_events),
                                        "semantic_production_relationship_candidate_count": len(semantic_production_relationships),
                                        "semantic_production_entity_candidate_count": len(semantic_production_entities),
                                        "in_agent_relationship_candidate_count": len(in_agent_relationships),
                                        "in_agent_entity_candidate_count": len(in_agent_entities),
                                        "in_agent_event_candidate_count": len(in_agent_events),
                                        "semantic_relationship_rule_version": relationship_report.get("rule_version"),
                                        "mention_count": len(mentions), "candidate_assertion_count": len(candidate_assertions),
                                        "unresolved_mention_count": len(unresolved_mentions),
                                        "rights_policy": "local_only_scope_unconfirmed",
                                        "compile_mode": "incremental_extraction_cache" if use_extraction_cache else "cold_extraction",
                                        "accepted_registry_sha256": sha((ROOT / "registry" / "accepted.jsonl").read_bytes())
                                        if (ROOT / "registry" / "accepted.jsonl").exists() else None,
                                        "extraction_cache_sha256": extraction_cache_result.get("cache_output_sha256") if extraction_cache_result else None,
                                        "disambiguation_sha256": sha((ROOT / "graph" / "review" / "disambiguated_mentions.jsonl").read_bytes())
                                        if (ROOT / "graph" / "review" / "disambiguated_mentions.jsonl").exists() else None,
                                        "semantic_relationships_sha256": sha((ROOT / "graph" / "candidates" / "semantic_relationships.jsonl").read_bytes())
                                        if (ROOT / "graph" / "candidates" / "semantic_relationships.jsonl").exists() else None,
                                        "open_world_relationships_sha256": sha(open_world_relationship_path.read_bytes())
                                        if open_world_relationship_path.exists() else None,
                                        "open_world_entities_sha256": sha(open_world_entity_path.read_bytes())
                                        if open_world_entity_path.exists() else None,
                                        "groq_model_relationships_sha256": sha(groq_relationship_path.read_bytes())
                                        if groq_relationship_path.exists() else None,
                                        "groq_model_entities_sha256": sha(groq_entity_path.read_bytes())
                                        if groq_entity_path.exists() else None,
                                        "groq_model_events_sha256": sha(groq_event_path.read_bytes())
                                        if groq_event_path.exists() else None,
                                        "hf_space_model_relationships_sha256": sha(hf_relationship_path.read_bytes())
                                        if hf_relationship_path.exists() else None,
                                        "hf_space_model_entities_sha256": sha(hf_entity_path.read_bytes())
                                        if hf_entity_path.exists() else None,
                                        "hf_space_model_events_sha256": sha(hf_event_path.read_bytes())
                                        if hf_event_path.exists() else None,
                                        "portable_cloud_relationships_sha256": sha(portable_relationship_path.read_bytes())
                                        if portable_relationship_path.exists() else None,
                                        "portable_cloud_entities_sha256": sha(portable_entity_path.read_bytes())
                                        if portable_entity_path.exists() else None,
                                        "portable_cloud_events_sha256": sha(portable_event_path.read_bytes())
                                        if portable_event_path.exists() else None,
                                        "semantic_production_relationships_sha256": sha(semantic_production_relationship_path.read_bytes())
                                        if semantic_production_relationship_path.exists() else None,
                                        "semantic_production_entities_sha256": sha(semantic_production_entity_path.read_bytes())
                                        if semantic_production_entity_path.exists() else None,
                                        "in_agent_relationships_sha256": sha(in_agent_relationship_path.read_bytes())
                                        if in_agent_relationship_path.exists() else None,
                                        "in_agent_entities_sha256": sha(in_agent_entity_path.read_bytes())
                                        if in_agent_entity_path.exists() else None,
                                        "in_agent_events_sha256": sha(in_agent_event_path.read_bytes())
                                        if in_agent_event_path.exists() else None,
                                        "relationship_review_sha256": relationship_review_meta.get("review_decisions_sha256"),
                                        "accepted_relationships_sha256": relationship_review_meta.get("approved_relationships_sha256")}
    write_json(out / "manifest.json", build_manifest)
    # Keep the checkpoint inside the stage so it is published atomically with
    # the manifest after validation; a failed stage cannot advance the root
    # checkpoint independently of the graph files.
    write_json(out / "build_checkpoint.json", {
        "checkpoint_version": "graph-compile-v1", "compile_mode": build_manifest["compile_mode"],
        "inputs": {"passages_sha256": build_manifest["passages_sha256"],
                   "inventory_sha256": build_manifest["inventory_sha256"],
                   "accepted_registry_sha256": build_manifest.get("accepted_registry_sha256"),
                   "extraction_cache_sha256": build_manifest.get("extraction_cache_sha256"),
                   "disambiguation_sha256": build_manifest.get("disambiguation_sha256"),
                   "ontology_sha256": sha((ROOT / "ontology.json").read_bytes()),
                   "semantic_relationships_sha256": build_manifest.get("semantic_relationships_sha256"),
                   "open_world_relationships_sha256": build_manifest.get("open_world_relationships_sha256"),
                   "open_world_entities_sha256": build_manifest.get("open_world_entities_sha256"),
                   "groq_model_relationships_sha256": build_manifest.get("groq_model_relationships_sha256"),
                   "groq_model_entities_sha256": build_manifest.get("groq_model_entities_sha256"),
                   "groq_model_events_sha256": build_manifest.get("groq_model_events_sha256"),
                   "hf_space_model_relationships_sha256": build_manifest.get("hf_space_model_relationships_sha256"),
                   "hf_space_model_entities_sha256": build_manifest.get("hf_space_model_entities_sha256"),
                   "hf_space_model_events_sha256": build_manifest.get("hf_space_model_events_sha256"),
                   "portable_cloud_relationships_sha256": build_manifest.get("portable_cloud_relationships_sha256"),
                   "portable_cloud_entities_sha256": build_manifest.get("portable_cloud_entities_sha256"),
                   "portable_cloud_events_sha256": build_manifest.get("portable_cloud_events_sha256"),
                   "semantic_production_relationships_sha256": build_manifest.get("semantic_production_relationships_sha256"),
                   "semantic_production_entities_sha256": build_manifest.get("semantic_production_entities_sha256"),
                   "in_agent_relationships_sha256": build_manifest.get("in_agent_relationships_sha256"),
                   "in_agent_entities_sha256": build_manifest.get("in_agent_entities_sha256"),
                   "in_agent_events_sha256": build_manifest.get("in_agent_events_sha256"),
                   "relationship_review_sha256": build_manifest.get("relationship_review_sha256"),
                   "accepted_relationships_sha256": build_manifest.get("accepted_relationships_sha256")},
        "outputs": {name: sha((out / name).read_bytes()) for name in
                    ("entities.jsonl", "assertions.jsonl", "mentions.jsonl", "references.jsonl",
                     "provenance.jsonl", "events.jsonl", "candidates/assertions.jsonl",
                     "candidates/events.jsonl", "review/unresolved_mentions.jsonl",
                     "candidates/open_world_relationships.jsonl", "candidates/open_world_entities.jsonl",
                     *(["candidates/groq_semantic_relationships.jsonl"] if groq_relationship_path.exists() else []),
                     *(["candidates/groq_semantic_entities.jsonl"] if groq_entity_path.exists() else []),
                     *(["candidates/groq_semantic_events.jsonl"] if groq_event_path.exists() else []),
                    *(["candidates/hf_space_semantic_relationships.jsonl"] if hf_relationship_path.exists() else []),
                    *(["candidates/hf_space_semantic_entities.jsonl"] if hf_entity_path.exists() else []),
                    *(["candidates/hf_space_semantic_events.jsonl"] if hf_event_path.exists() else []),
                     *( ["candidates/portable_cloud_relationships.jsonl"] if portable_relationship_path.exists() else []),
                     *( ["candidates/portable_cloud_entities.jsonl"] if portable_entity_path.exists() else []),
                     *( ["candidates/portable_cloud_events.jsonl"] if portable_event_path.exists() else []),
                     *( ["candidates/semantic_production_relationships.jsonl"] if semantic_production_relationship_path.exists() else []),
                     *( ["candidates/semantic_production_entities.jsonl"] if semantic_production_entity_path.exists() else []),
                     *( ["candidates/in_agent_semantic_relationships.jsonl"] if in_agent_relationship_path.exists() else []),
                     *( ["candidates/in_agent_semantic_entities.jsonl"] if in_agent_entity_path.exists() else []),
                     *( ["candidates/in_agent_semantic_events.jsonl"] if in_agent_event_path.exists() else []),
                     "review/relationship_review_decisions.jsonl", "review/accepted_relationships.jsonl",
                     "manifest.json")},
        "counts": {"entities": len(entities), "assertions": len(assertions), "mentions": len(mentions),
                   "candidates": len(candidate_assertions), "unresolved_mentions": len(unresolved_mentions),
                   "events": len(event_records), "semantic_relationship_candidates": len(relationship_candidates),
                   "semantic_relationship_accepted": len(accepted_relationships),
                   "open_world_relationship_candidates": len(open_world_relationships),
                   "open_world_entity_candidates": len(open_world_entities),
                   "groq_model_relationship_candidates": len(groq_relationships),
                   "groq_model_entity_candidates": len(groq_entities),
                   "groq_model_event_candidates": len(groq_events),
                   "hf_space_model_relationship_candidates": len(hf_relationships),
                   "hf_space_model_entity_candidates": len(hf_entities),
                   "hf_space_model_event_candidates": len(hf_events),
                   "portable_cloud_relationship_candidates": len(portable_relationships),
                   "portable_cloud_entity_candidates": len(portable_entities),
                   "portable_cloud_event_candidates": len(portable_events),
                   "semantic_production_relationship_candidates": len(semantic_production_relationships),
                   "semantic_production_entity_candidates": len(semantic_production_entities),
                   "in_agent_relationship_candidates": len(in_agent_relationships),
                   "in_agent_entity_candidates": len(in_agent_entities),
                   "in_agent_event_candidates": len(in_agent_events)},
    })
    validation_result = validate(graph_root=out)
    if publish:
        publication = _publish_graph_stage(out, graph_root)
        graph_validation_report = {
            **validation_result, "graph_root": str(graph_root), "publication": publication,
            "status": "passed_published_snapshot"
        }
        # The graph-integrity report must exist before storage cleanup runs:
        # the cleanup gate reads it to ensure only a validated publication can
        # remove disposable raw HTML.
        write_json(ROOT / "reports" / "graph_validation.json", graph_validation_report)
        source_cleanup = (_post_publication_source_cleanup() if auto_source_cleanup else
                          {"status": "skipped", "reason": "clean_compare_preserves_source_cache"})
        publication["source_cleanup"] = source_cleanup
        write_json(graph_root / "publication.json", publication)
        graph_validation_report["publication"] = publication
        write_json(ROOT / "reports" / "graph_validation.json", graph_validation_report)
    else:
        # Clean-build verification must not replace the current graph or create
        # a rollback generation.  Keep the validated stage available to the
        # caller for hash comparison; the caller removes it in a finally block.
        publication = {
            "status": "validated_unpublished_stage",
            "snapshot_id": stage.name,
            "artifact_count": sum(1 for path in out.rglob("*") if path.is_file()),
            "staging_path": str(out.relative_to(ROOT)).replace("\\", "/"),
            "source_cleanup": {"status": "skipped", "reason": "unpublished_clean_compare"},
        }
        source_cleanup = publication["source_cleanup"]
    return {"entities": len(entities), "semantic_entities": len(observed_entity_ids),
            "mentions": len(mentions), "accepted_assertions": len(assertions),
            "semantic_accepted_assertions": len(semantic_assertions),
            "candidate_assertions": len(candidate_assertions),
            "unresolved_mentions": len(unresolved_mentions), "event_count": len(event_records),
            "semantic_relationship_candidates": len(relationship_candidates),
            "semantic_relationship_accepted": len(accepted_relationships),
            "event_scope": "deterministic_semantic_pilot",
            "explicit_work_references": len(references), "validation": validation_result,
            "publication": publication,
            "open_world_relationship_candidates": len(open_world_relationships),
            "open_world_entity_candidates": len(open_world_entities),
            "groq_model_relationship_candidates": len(groq_relationships),
            "groq_model_entity_candidates": len(groq_entities),
            "groq_model_event_candidates": len(groq_events),
            "hf_space_model_relationship_candidates": len(hf_relationships),
            "hf_space_model_entity_candidates": len(hf_entities),
            "hf_space_model_event_candidates": len(hf_events),
            "portable_cloud_relationship_candidates": len(portable_relationships),
            "portable_cloud_entity_candidates": len(portable_entities),
            "portable_cloud_event_candidates": len(portable_events),
            "semantic_production_relationship_candidates": len(semantic_production_relationships),
            "semantic_production_entity_candidates": len(semantic_production_entities),
            "in_agent_relationship_candidates": len(in_agent_relationships),
            "in_agent_entity_candidates": len(in_agent_entities),
            "in_agent_event_candidates": len(in_agent_events),
            "source_cleanup": source_cleanup,
            "staging_path": str(out) if not publish else None}


def build(use_extraction_cache: bool = False, force_extraction: bool = False,
          auto_source_cleanup: bool = True, publish: bool = True) -> dict:
    """Run graph compilation with bounded process-resource telemetry."""
    monitor = _ResourceMonitor()
    monitor.start()
    try:
        result = _build_impl(use_extraction_cache=use_extraction_cache,
                             force_extraction=force_extraction,
                             auto_source_cleanup=auto_source_cleanup,
                             publish=publish)
    finally:
        resource_usage = monitor.stop()
    result["resource_usage"] = resource_usage
    report_path = ROOT / "reports" / "graph_validation.json"
    if publish and report_path.exists():
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
            report["build_resource_usage"] = resource_usage
            write_json(report_path, report)
        except (OSError, json.JSONDecodeError):
            pass
    return result


def build_clean_compare() -> dict:
    """Force a deterministic cache rebuild and compare graph artifacts.

    The comparison uses the same corpus, registry, resolver outputs and graph
    compiler as the incremental build; only the passage extraction cache is
    forced cold.  If a mismatch is found, one normal incremental recovery build
    restores the checkpointed output before the report is written.
    """
    started = time.perf_counter()
    out = ROOT / "graph"
    output_names = (
        "entities.jsonl", "assertions.jsonl", "mentions.jsonl", "references.jsonl",
        "provenance.jsonl", "events.jsonl", "candidates/assertions.jsonl",
        "candidates/events.jsonl", "candidates/open_world_relationships.jsonl",
        "candidates/open_world_entities.jsonl", "review/unresolved_mentions.jsonl",
        "review/relationship_review_decisions.jsonl", "review/accepted_relationships.jsonl",
    )
    optional_groq_outputs = tuple(name for name in (
        "candidates/groq_semantic_relationships.jsonl",
        "candidates/groq_semantic_entities.jsonl",
        "candidates/groq_semantic_events.jsonl",
    ) if (out / name).exists())
    optional_hf_space_outputs = tuple(name for name in (
        "candidates/hf_space_semantic_relationships.jsonl",
        "candidates/hf_space_semantic_entities.jsonl",
        "candidates/hf_space_semantic_events.jsonl",
    ) if (out / name).exists())
    optional_portable_outputs = tuple(name for name in (
        "candidates/portable_cloud_relationships.jsonl",
        "candidates/portable_cloud_entities.jsonl",
        "candidates/portable_cloud_events.jsonl",
    ) if (out / name).exists())
    optional_semantic_production_outputs = tuple(name for name in (
        "candidates/semantic_production_relationships.jsonl",
        "candidates/semantic_production_entities.jsonl",
    ) if (out / name).exists())
    optional_in_agent_outputs = tuple(name for name in (
        "candidates/in_agent_semantic_relationships.jsonl",
        "candidates/in_agent_semantic_entities.jsonl",
        "candidates/in_agent_semantic_events.jsonl",
    ) if (out / name).exists())
    output_names += (optional_groq_outputs + optional_hf_space_outputs +
                     optional_portable_outputs + optional_semantic_production_outputs +
                     optional_in_agent_outputs)
    before = {name: sha((out / name).read_bytes()) for name in output_names}
    before_manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8")) if (out / "manifest.json").exists() else {}
    clean_result = build(use_extraction_cache=True, force_extraction=True,
                         auto_source_cleanup=False, publish=False)
    clean_stage_value = clean_result.get("staging_path")
    clean_stage = Path(clean_stage_value) if clean_stage_value else None
    try:
        if clean_stage is None or not clean_stage.is_dir():
            raise GraphValidationError("isolated clean build did not return a staging directory")
        after = {name: sha((clean_stage / name).read_bytes()) for name in output_names}
    finally:
        # The isolated clean stage is disposable only after all artifact hashes
        # have been collected.  Never touch the current published graph here.
        if clean_stage is not None and clean_stage.is_dir():
            shutil.rmtree(clean_stage, ignore_errors=True)
        clean_result["staging_removed"] = True
    equivalent = before == after
    recovery_result = None
    recovery_hashes = None
    if not equivalent:
        recovery_result = build(use_extraction_cache=True, force_extraction=False,
                                auto_source_cleanup=False, publish=True)
        recovery_hashes = {name: sha((out / name).read_bytes()) for name in output_names}
    extraction_report_path = ROOT / "reports" / "incremental_extraction.json"
    clean_extraction_report = (json.loads(extraction_report_path.read_text(encoding="utf-8"))
                               if extraction_report_path.exists() else {})
    extraction_restore = None
    if equivalent:
        # The forced clean pass intentionally exercises every passage, but its
        # report must not become the normal incremental checkpoint.  Reuse the
        # freshly written cache once so the persistent report records the
        # ordinary post-compare state (and preserves the cold benchmark in its
        # benchmark block) without rebuilding the graph.
        try:
            from incremental_extraction import run as run_incremental_extraction
            restored = run_incremental_extraction(force=False)
            extraction_restore = {
                "status": restored.get("status"),
                "reused_passages": restored.get("reused_passages"),
                "alias_reused_passages": restored.get("alias_reused_passages"),
                "reprocessed_passages": restored.get("reprocessed_passages"),
                "runtime_seconds": restored.get("runtime_seconds"),
            }
        except Exception as exc:  # pragma: no cover - defensive report repair
            extraction_restore = {"status": "deferred", "error": f"{type(exc).__name__}: {exc}"}
    extraction_report = (json.loads(extraction_report_path.read_text(encoding="utf-8"))
                         if extraction_report_path.exists() else {})
    report = {
        "status": "graph_clean_and_incremental_equivalent" if equivalent else "graph_clean_mismatch_recovered",
        "compile_mode": "incremental_extraction_cache",
        "before_manifest": {key: before_manifest.get(key) for key in
                            ("entity_count", "assertion_count", "mention_count", "unresolved_mention_count",
                             "accepted_registry_sha256", "disambiguation_sha256")},
        "clean_result": clean_result,
        "before_hashes": before,
        "clean_hashes": after,
        "equivalent": equivalent,
        "recovery_result": recovery_result,
        "recovery_hashes": recovery_hashes,
        "extraction_clean_compare": clean_extraction_report.get("clean_compare"),
        "extraction_restore": extraction_restore,
        "extraction_checkpoint": {
            "reused_passages": extraction_report.get("reused_passages"),
            "alias_reused_passages": extraction_report.get("alias_reused_passages"),
            "reprocessed_passages": extraction_report.get("reprocessed_passages"),
            "cache_output_sha256": extraction_report.get("cache_output_sha256"),
        },
        "runtime_seconds": round(time.perf_counter() - started, 3),
        "note": "The forced pass uses the same deterministic extraction, contextual resolver and snapshot-bound relationship review inputs; provisional semantic edges are compared as published artifacts and no new review decision is created."
    }
    write_json(ROOT / "reports" / "graph_clean_compare.json", report)
    return report


def repair_graph() -> dict:
    """Move orphaned accepted assertions to the review queue without data loss."""
    out = ROOT / "graph"
    entity_ids = {row["id"] for row in read_jsonl(out / "entities.jsonl")}
    assertions = read_jsonl(out / "assertions.jsonl")
    candidates_path = out / "candidates" / "assertions.jsonl"
    candidates = read_jsonl(candidates_path) if candidates_path.exists() else []
    kept, moved = [], []
    for assertion in assertions:
        if assertion.get("subject") in entity_ids and assertion.get("object") in entity_ids:
            kept.append(assertion)
        else:
            moved_record = dict(assertion)
            moved_record["id"] = "candidate:" + sha(assertion["id"] + ":orphan")[:24]
            moved_record["review_status"] = "pending_review"
            moved_record["candidate_reason"] = "orphan_target_repaired_after_build"
            moved.append(moved_record)
    write_jsonl(out / "assertions.jsonl", kept)
    write_jsonl(candidates_path, candidates + moved)
    write_json(out / "manifest.json", {**json.loads((out / "manifest.json").read_text(encoding="utf-8")),
                                        "assertion_count": len(kept),
                                        "candidate_assertion_count": len(candidates) + len(moved),
                                        "repair_moved_orphan_assertions": len(moved)})
    return {"accepted_assertions": len(kept), "moved_to_review": len(moved),
            "candidate_assertions": len(candidates) + len(moved)}


class GraphValidationError(RuntimeError):
    """Raised when a graph snapshot fails a hard integrity gate."""


_LAST_VALIDATION_INDEX_STATS: dict[str, Any] = {}


def _validation_passage_index() -> tuple[sqlite3.Connection, int, str]:
    """Build/reuse a disk-backed passage index for bounded-memory validation."""
    index_started = time.perf_counter()
    source = ROOT / "corpus" / "passages.jsonl"
    index_dir = ROOT / "cache" / "validation"
    index_dir.mkdir(parents=True, exist_ok=True)
    index_path = index_dir / "passages.sqlite3"
    source_hash = _file_sha256(source)
    if index_path.exists():
        connection = sqlite3.connect(str(index_path))
        row = connection.execute("SELECT value FROM metadata WHERE key='source_sha256'").fetchone() \
            if connection.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='metadata'").fetchone() else None
        if row and row[0] == source_hash:
            connection.row_factory = sqlite3.Row
            count = connection.execute("SELECT COUNT(*) FROM passages").fetchone()[0]
            _LAST_VALIDATION_INDEX_STATS.clear()
            _LAST_VALIDATION_INDEX_STATS.update({
                "reused": True,
                "path": str(index_path.relative_to(ROOT)).replace("\\", "/"),
                "rows": count,
                "source_sha256": source_hash,
                "runtime_seconds": round(time.perf_counter() - index_started, 3),
            })
            return connection, count, source_hash
        connection.close()
    temporary = index_path.with_name(index_path.name + ".tmp")
    if temporary.exists():
        temporary.unlink()
    connection = sqlite3.connect(str(temporary))
    connection.execute("PRAGMA journal_mode=OFF")
    connection.execute("PRAGMA synchronous=OFF")
    connection.execute("CREATE TABLE passages (id TEXT PRIMARY KEY, content TEXT NOT NULL, text_sha256 TEXT NOT NULL, raw_sha256 TEXT, url TEXT, anchor TEXT, section_type TEXT, edition_id TEXT, source_ref TEXT)")
    connection.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    count = 0
    try:
        with source.open(encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, 1):
                if not line.strip():
                    continue
                try:
                    passage = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise GraphValidationError(f"invalid passage JSON at line {line_number}: {exc}") from exc
                if sha(passage.get("content", "")) != passage.get("text_sha256"):
                    raise GraphValidationError(f"passage text hash mismatch: {passage.get('id')}")
                if not passage.get("anchor") or not passage.get("raw_sha256") or not passage.get("url"):
                    raise GraphValidationError(f"passage missing required source metadata: {passage.get('id')}")
                connection.execute("INSERT INTO passages VALUES (?,?,?,?,?,?,?,?,?)", (
                    passage.get("id"), passage.get("content", ""), passage.get("text_sha256"), passage.get("raw_sha256"),
                    passage.get("url"), passage.get("anchor"), passage.get("section_type"), passage.get("edition_id"), passage.get("source_ref")))
                count += 1
                if count % 2000 == 0:
                    connection.commit()
        connection.execute("INSERT INTO metadata VALUES ('source_sha256', ?)", (source_hash,))
        connection.commit()
        connection.close()
        os.replace(temporary, index_path)
    except Exception:
        connection.close()
        if temporary.exists():
            temporary.unlink()
        raise
    connection = sqlite3.connect(str(index_path))
    connection.row_factory = sqlite3.Row
    _LAST_VALIDATION_INDEX_STATS.clear()
    _LAST_VALIDATION_INDEX_STATS.update({
        "reused": False,
        "path": str(index_path.relative_to(ROOT)).replace("\\", "/"),
        "rows": count,
        "source_sha256": source_hash,
        "runtime_seconds": round(time.perf_counter() - index_started, 3),
    })
    return connection, count, source_hash


def _validate_impl(graph_root: Path | None = None) -> dict:
    """Validate a graph snapshot against ontology constraints and exact evidence."""
    graph_root = Path(graph_root or (ROOT / "graph"))
    started = time.perf_counter()
    entity_started = time.perf_counter()
    entity_path = graph_root / "entities.jsonl"
    assertion_path = graph_root / "assertions.jsonl"
    if not entity_path.exists() or not assertion_path.exists():
        raise GraphValidationError(f"graph snapshot is incomplete: {graph_root}")
    entity_types: dict[str, str] = {}
    duplicate_entities = []
    for line_number, line in enumerate(entity_path.open(encoding="utf-8"), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        entity_id_value = row.get("id")
        if not entity_id_value:
            raise GraphValidationError(f"entity missing id at line {line_number}")
        if entity_id_value in entity_types:
            duplicate_entities.append(entity_id_value)
        entity_types[entity_id_value] = row.get("type")
    if duplicate_entities:
        raise GraphValidationError(f"duplicate entity IDs: {duplicate_entities[:5]}")
    entity_loading_seconds = round(time.perf_counter() - entity_started, 3)
    index_started = time.perf_counter()
    connection, passages_checked, corpus_hash = _validation_passage_index()
    connection.row_factory = sqlite3.Row
    passage_index_seconds = round(time.perf_counter() - index_started, 3)

    def passage_lookup(passage_id: str) -> dict | None:
        row = connection.execute("SELECT * FROM passages WHERE id=?", (passage_id,)).fetchone()
        return dict(row) if row else None

    assertion_ids = set()
    failures = []
    assertions_checked = 0
    valid_assertions = 0
    assertion_started = time.perf_counter()
    try:
        with assertion_path.open(encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, 1):
                if not line.strip():
                    continue
                assertion = json.loads(line)
                assertions_checked += 1
                assertion_id = assertion.get("id")
                if not assertion_id or assertion_id in assertion_ids:
                    failures.append({"assertion_id": assertion_id, "error": "missing_or_duplicate_assertion_id", "line": line_number})
                    continue
                assertion_ids.add(assertion_id)
                try:
                    # The graph may contain explicitly review-bound
                    # provisional semantic rows.  This is an intentional,
                    # auditable compilation exception; rows still retain
                    # ``provisionally_accepted`` and machine verification
                    # status rather than being treated as verified.
                    validate_assertion(assertion, entity_types, passage_lookup,
                                       allow_pending=False, allow_provisional=True)
                    valid_assertions += 1
                except OntologyValidationError as exc:
                    failures.append({"assertion_id": assertion_id, "error": str(exc), "line": line_number})
    finally:
        connection.close()
    report = {"status": "passed" if not failures else "failed", "graph_root": str(graph_root),
              "corpus_sha256": corpus_hash, "passages_checked": passages_checked,
              "entities_checked": len(entity_types), "assertions_checked": assertions_checked,
              "valid_assertions": valid_assertions, "invalid_assertions": len(failures),
              "failures": failures[:100], "failure_count": len(failures),
              "ontology_validation": "ontology_engine_v1", "runtime_seconds": round(time.perf_counter() - started, 3)}
    report["timings"] = {
        "entity_loading_seconds": entity_loading_seconds,
        "passage_index_seconds": passage_index_seconds,
        "assertion_validation_seconds": round(time.perf_counter() - assertion_started, 3),
        "total_seconds": report["runtime_seconds"],
        "passage_index": dict(_LAST_VALIDATION_INDEX_STATS),
    }
    if graph_root == ROOT / "graph":
        publication_path = graph_root / "publication.json"
        if publication_path.exists():
            report["publication"] = json.loads(publication_path.read_text(encoding="utf-8"))
            if (report["status"] == "passed"
                    and report["publication"].get("status") == "published_validated_snapshot"):
                # A read-only validation of the current published graph must
                # preserve the same status contract used by the publication
                # path; storage gates rely on this distinction.
                report["status"] = "passed_published_snapshot"
        write_json(ROOT / "reports" / "graph_validation.json", report)
    if failures:
        raise GraphValidationError(f"graph validation failed with {len(failures)} errors; see reports/graph_validation.json")
    return report


def validate(graph_root: Path | None = None) -> dict:
    """Validate a graph snapshot and record peak process RSS telemetry."""
    monitor = _ResourceMonitor()
    monitor.start()
    try:
        report = _validate_impl(graph_root=graph_root)
    finally:
        resource_usage = monitor.stop()
    report["resource_usage"] = resource_usage
    if Path(graph_root or (ROOT / "graph")) == ROOT / "graph":
        report_path = ROOT / "reports" / "graph_validation.json"
        if report_path.exists():
            try:
                persisted = json.loads(report_path.read_text(encoding="utf-8"))
                persisted["resource_usage"] = resource_usage
                write_json(report_path, persisted)
            except (OSError, json.JSONDecodeError):
                pass
    return report


def coverage() -> dict:
    inv = json.loads((ROOT / "inventory.json").read_text(encoding="utf-8"))
    navigation = read_jsonl(ROOT / "hierarchy.jsonl") if (ROOT / "hierarchy.jsonl").exists() else []
    passages = read_jsonl(ROOT / "corpus" / "passages.jsonl") if (ROOT / "corpus" / "passages.jsonl").exists() else []
    works_with_passages = {p["work_id"] for p in passages}
    roots = [n for n in navigation if len(urlparse(n["url"]).path.strip("/").split("/")) == 3]
    by_section = {kind: sum(p["section_type"] == kind for p in passages)
                  for kind in sorted({p["section_type"] for p in passages})}
    by_source = {kind: sum(p.get("source_kind", "direct_vedabase") == kind for p in passages)
                 for kind in sorted({p.get("source_kind", "direct_vedabase") for p in passages})}
    chroma_report_path = ROOT / "reports" / "chroma_import.json"
    chroma = json.loads(chroma_report_path.read_text(encoding="utf-8")) if chroma_report_path.exists() else None
    queue = _load_queue()
    direct_pages = {p["url"] for p in passages if p.get("source_kind", "direct_vedabase") == "direct_vedabase"}
    reconstructed_refs = sum(p.get("url_status") == "reconstructed" for p in passages)
    source_ref_passages = sum(bool(p.get("source_ref")) for p in passages)
    structured_reference_count = 0
    assertions_path = ROOT / "graph" / "assertions.jsonl"
    if assertions_path.exists():
        structured_reference_count = sum(
            a.get("evidence_class") == "structured_source_reference"
            for a in read_jsonl(assertions_path))
    queue_by_work: dict[str, dict[str, int]] = {}
    for item in queue.get("items", []):
        slug = item.get("work_id", "").split(":")[-1]
        status = item.get("status", "unknown")
        counts = queue_by_work.setdefault(slug, {})
        counts[status] = counts.get(status, 0) + 1
    chroma_book_counts = (chroma or {}).get("book_counts", {})
    work_outcomes = []
    works_navigation_closed = 0
    for work in inv["works"]:
        slug = work["slug"]
        work_passages = [p for p in passages if p.get("work_id") == work["id"]]
        direct_work_pages = {p["url"] for p in work_passages
                             if p.get("source_kind", "direct_vedabase") == "direct_vedabase"}
        statuses = queue_by_work.get(slug, {})
        pending_pages = statuses.get("pending", 0) + statuses.get("retry", 0) + statuses.get("in_progress", 0)
        failed_pages = statuses.get("failed", 0)
        queue_exhausted = bool(statuses.get("completed", 0)) and pending_pages == 0 and failed_pages == 0
        if queue_exhausted:
            works_navigation_closed += 1
        work_outcomes.append({"slug": slug, "title": work["title"],
                              "chroma_raw_records": chroma_book_counts.get(slug, 0),
                              "direct_passages": sum(p.get("source_kind", "direct_vedabase") == "direct_vedabase"
                                                      for p in work_passages),
                              "direct_source_pages": len(direct_work_pages),
                              "total_passages": len(work_passages),
                              "queue_completed_pages": statuses.get("completed", 0),
                               "queue_pending_pages": pending_pages,
                               "queue_failed_pages": failed_pages,
                               "queue_exhausted": queue_exhausted,
                              "chroma_status": "available" if slug in chroma_book_counts else "missing_from_chromadb",
                               "outcome": (
                                   "navigation_closed_denominator_unknown" if work_passages and queue_exhausted
                                   else "partial_with_evidence" if work_passages
                                   else "no_passages"
                               ),
                               "coverage_basis": (
                                   "all_discovered_queue_pages_completed_no_expected_total"
                                   if queue_exhausted else "pending_or_unresolved_navigation"
                               )})
    result = {"catalog_works": len(inv["works"]), "root_pages_discovered": len(roots),
              "immediate_root_children": sum(len(r["children"]) for r in roots),
              "navigation_pages_discovered": len(navigation),
              "works_with_any_passage": len(works_with_passages),
               # A queue can be exhausted while the catalog's expected passage
               # denominator is unknown. Keep the strict completion count at
               # zero and expose the weaker, reproducible closure signal.
               "works_fully_processed": 0,
               "works_navigation_closed": works_navigation_closed,
               "source_pages_imported": len(direct_pages),
              "reconstructed_source_urls": reconstructed_refs,
              "passages_imported": len(passages), "passages_by_section": by_section,
              "passages_by_source": by_source,
              "source_ref_passages": source_ref_passages,
              "structured_source_reference_assertions": structured_reference_count,
              "work_outcomes": work_outcomes,
              "chroma_records_imported": chroma["raw_record_count"] if chroma else 0,
              "chroma_normalized_sections": chroma["normalized_passage_count"] if chroma else 0,
              "chroma_available_books": chroma["available_book_count"] if chroma else 0,
              "chroma_missing_inventory_slugs": chroma["missing_inventory_slugs"] if chroma else [],
              "book_reconciliation": chroma["book_reconciliation"] if chroma else {},
               "expected_total_passages": None,
               "completion_policy": "strict_full_processing_requires_reconciled_expected_total; queue closure is reported separately",
              "note": "Navigation links mix chapters, prefatory pages, volumes and passages; deep inventory incomplete."}
    write_json(ROOT / "reports" / "coverage.json", result)
    return result


def _graph_data(include_candidates: bool = False) -> tuple[dict[str, dict], list[dict]]:
    """Load the portable JSONL graph without requiring a database or server."""
    entities_path = ROOT / "graph" / "entities.jsonl"
    assertions_path = ROOT / "graph" / "assertions.jsonl"
    if not entities_path.exists() or not assertions_path.exists():
        raise FileNotFoundError("Build the graph before using traversal tools")
    entities = {row["id"]: row for row in read_jsonl(entities_path)}
    assertions = read_jsonl(assertions_path)
    if include_candidates:
        candidate_path = ROOT / "graph" / "candidates" / "assertions.jsonl"
        if candidate_path.exists():
            assertions.extend(read_jsonl(candidate_path))
    return entities, assertions


def _predicate_filter(value: str | None) -> set[str] | None:
    if not value:
        return None
    return {part.strip() for part in value.split(",") if part.strip()}


def neighbors(node_id: str, predicate: str | None = None,
              include_candidates: bool = False, limit: int = 100) -> dict:
    """Return directly connected, sourced relationships for a node."""
    entities, assertions = _graph_data(include_candidates)
    predicate_set = _predicate_filter(predicate)
    rows = []
    for assertion in assertions:
        if predicate_set and assertion.get("predicate") not in predicate_set:
            continue
        if assertion.get("subject") == node_id:
            other = assertion.get("object")
            direction = "out"
        elif assertion.get("object") == node_id:
            other = assertion.get("subject")
            direction = "in"
        else:
            continue
        rows.append({"assertion_id": assertion["id"], "direction": direction,
                     "predicate": assertion.get("predicate"), "node_id": other,
                     "node_type": entities.get(other, {}).get("type"),
                     "node_label": entities.get(other, {}).get("label"),
                     "review_status": assertion.get("review_status"),
                     "evidence_class": assertion.get("evidence_class")})
    rows.sort(key=lambda row: (str(row.get("node_id")), str(row.get("predicate")), row["assertion_id"]))
    return {"node_id": node_id, "node": entities.get(node_id),
            "include_candidates": include_candidates, "neighbors": rows[:limit],
            "truncated": len(rows) > limit, "total": len(rows)}


def traverse(node_id: str, depth: int = 2, predicate: str | None = None,
             include_candidates: bool = False, max_results: int = 100) -> dict:
    """Enumerate bounded typed paths using only accepted (or opted-in candidate) edges."""
    if depth < 1:
        raise ValueError("depth must be at least 1")
    entities, assertions = _graph_data(include_candidates)
    predicate_set = _predicate_filter(predicate)
    adjacency: dict[str, list[tuple[str, dict, str]]] = {}
    for assertion in assertions:
        if predicate_set and assertion.get("predicate") not in predicate_set:
            continue
        subject, obj = assertion.get("subject"), assertion.get("object")
        if subject and obj:
            adjacency.setdefault(subject, []).append((obj, assertion, "out"))
            adjacency.setdefault(obj, []).append((subject, assertion, "in"))
    for values in adjacency.values():
        values.sort(key=lambda item: (item[0], item[1].get("predicate", ""), item[1]["id"]))
    if node_id not in entities:
        raise ValueError(f"Unknown graph node: {node_id}")
    queue: list[tuple[str, list[str], list[dict], list[str]]] = [(node_id, [node_id], [], [])]
    paths = []
    while queue and len(paths) < max_results:
        current, node_path, edge_path, direction_path = queue.pop(0)
        if len(edge_path) >= depth:
            continue
        for other, assertion, direction in adjacency.get(current, []):
            if other in node_path:
                continue
            next_nodes = node_path + [other]
            next_edges = edge_path + [assertion]
            next_directions = direction_path + [direction]
            paths.append({"depth": len(next_edges),
                          "nodes": [{"id": item, "type": entities.get(item, {}).get("type"),
                                     "label": entities.get(item, {}).get("label")} for item in next_nodes],
                          "assertion_ids": [item["id"] for item in next_edges],
                          "predicates": [item.get("predicate") for item in next_edges],
                          "directions": next_directions})
            if len(next_edges) < depth and len(paths) < max_results:
                queue.append((other, next_nodes, next_edges, next_directions))
            if len(paths) >= max_results:
                break
    return {"start_node_id": node_id, "depth": depth, "predicate": predicate,
            "include_candidates": include_candidates, "paths": paths,
            "truncated": bool(queue), "path_count": len(paths)}


def _evidence_check(assertion: dict, passage: dict | None) -> dict:
    if passage is None:
        return {"valid": False, "reason": "source_passage_missing"}
    evidence = assertion.get("evidence") or {}
    checks = {
        "text_hash_matches": evidence.get("text_sha256") == passage.get("text_sha256"),
        "edition_matches": evidence.get("edition_id") == passage.get("edition_id"),
        "source_url_present": bool(passage.get("url")),
    }
    if assertion.get("predicate") in ("PART_OF", "BELONGS_TO_WORK"):
        checks["locator_matches_anchor"] = evidence.get("locator") == passage.get("anchor")
    elif evidence.get("metadata_field") == "source_ref":
        source_ref = passage.get("source_ref")
        start, end = evidence.get("span", [-1, -1])
        checks["source_ref_present"] = isinstance(source_ref, str)
        checks["source_ref_span_matches"] = (isinstance(source_ref, str) and 0 <= start <= end <= len(source_ref)
                                               and source_ref[start:end] == evidence.get("quote"))
    else:
        content = passage.get("content", "")
        start, end = evidence.get("span", [-1, -1])
        checks["content_span_matches"] = (0 <= start <= end <= len(content)
                                           and content[start:end] == evidence.get("quote"))
        checks["source_url_matches"] = evidence.get("source_url") == passage.get("url")
        checks["section_type_matches"] = evidence.get("section_type") == passage.get("section_type")
    return {"valid": all(checks.values()), "checks": checks}


def evidence_lookup(assertion_id: str, include_candidates: bool = True) -> dict:
    """Resolve one assertion to its exact passage and report deterministic checks."""
    _, assertions = _graph_data(include_candidates)
    assertion = next((row for row in assertions if row.get("id") == assertion_id), None)
    if assertion is None:
        raise ValueError(f"Unknown assertion: {assertion_id}")
    passages = {row["id"]: row for row in read_jsonl(ROOT / "corpus" / "passages.jsonl")}
    passage = passages.get(assertion.get("source_passage_id"))
    check = _evidence_check(assertion, passage)
    result = {"assertion": assertion, "evidence_check": check}
    if passage is not None:
        evidence = assertion.get("evidence") or {}
        if "span" in evidence:
            start, end = evidence["span"]
            left, right = max(0, start - 160), min(len(passage["content"]), end + 160)
            excerpt = passage["content"][left:right]
        else:
            excerpt = passage["content"][:500]
        result["passage"] = {"id": passage["id"], "reference": passage.get("reference"),
                              "section_type": passage.get("section_type"), "url": passage.get("url"),
                              "edition_id": passage.get("edition_id"), "text_sha256": passage.get("text_sha256"),
                              "source_ref": passage.get("source_ref"), "content_excerpt": excerpt}
    return result


def _balanced_sample(records: list[dict], count: int) -> list[dict]:
    groups: dict[tuple, list[dict]] = {}
    for record in sorted(records, key=lambda row: row["id"]):
        evidence = record.get("evidence") or {}
        source_url = evidence.get("source_url", "")
        path_parts = urlparse(source_url).path.strip("/").split("/")
        work = path_parts[2] if len(path_parts) > 2 else "unknown"
        key = (record.get("predicate"), evidence.get("section_type"), work)
        groups.setdefault(key, []).append(record)
    selected = []
    keys = sorted(groups)
    while len(selected) < count and keys:
        next_keys = []
        for key in keys:
            values = groups[key]
            if values:
                selected.append(values.pop(0))
                if len(selected) >= count:
                    break
            if values:
                next_keys.append(key)
        keys = next_keys
    return selected


def evaluation_seed(sample_size: int = 100) -> dict:
    """Create a clearly provisional, deterministic review queue of 100 examples."""
    if sample_size < 2:
        raise ValueError("sample_size must be at least 2")
    _, accepted = _graph_data(False)
    _, candidates = _graph_data(True)
    candidate_ids = {row["id"] for row in accepted}
    candidates = [row for row in candidates if row["id"] not in candidate_ids]
    accepted_semantic = [row for row in accepted if row.get("predicate") in {"SPOKEN_BY", "REFERS_TO"}]
    pending_semantic = [row for row in candidates if row.get("predicate") in {"DEVOTEE_OF", "EXPLAINS_CONCEPT", "SPOKEN_BY"}]
    positive_count = sample_size // 2
    negative_count = sample_size - positive_count
    selected = [(row, "accepted_deterministic_rule", "accepted")
                for row in _balanced_sample(accepted_semantic, positive_count)]
    selected.extend((row, "candidate_requires_review", "pending_review")
                    for row in _balanced_sample(pending_semantic, negative_count))
    passages = {row["id"]: row for row in read_jsonl(ROOT / "corpus" / "passages.jsonl")}
    examples = []
    valid_evidence = 0
    for assertion, label, expected_status in selected:
        passage = passages.get(assertion.get("source_passage_id"))
        check = _evidence_check(assertion, passage)
        valid_evidence += int(check.get("valid", False))
        examples.append({"id": "evaluation:" + sha(assertion["id"])[:24],
                         "assertion_id": assertion["id"], "label_status": "provisional_deterministic",
                         "label": label, "expected_review_status": expected_status,
                         "predicate": assertion.get("predicate"),
                         "subject": assertion.get("subject"), "object": assertion.get("object"),
                         "source_passage_id": assertion.get("source_passage_id"),
                         "source_url": (assertion.get("evidence") or {}).get("source_url"),
                         "section_type": (assertion.get("evidence") or {}).get("section_type"),
                         "evidence_check": check, "review_required": True})
    write_jsonl(ROOT / "reports" / "evaluation_set.jsonl", examples)
    summary = {"sample_size_requested": sample_size, "sample_size_created": len(examples),
               "accepted_rule_examples": sum(x["label"] == "accepted_deterministic_rule" for x in examples),
               "candidate_examples": sum(x["label"] == "candidate_requires_review" for x in examples),
               "evidence_checks_passed": valid_evidence, "human_reviewed": False,
               "metrics": None,
               "status": "provisional_seed_not_gold_set",
               "limitations": ["No qualified theological reviewer has adjudicated these labels.",
                               "This file is a review queue and does not support precision/recall claims."]}
    write_json(ROOT / "reports" / "evaluation_summary.json", summary)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["inventory", "discover", "crawl", "ingest", "import-chroma", "reclassify", "registry-init", "registry-audit", "discover-seeds", "discover-seeds-incremental", "repair-registry", "registry-reconcile", "deduplicate-evidence", "contextual-review", "contextual-reclassify", "semantic-pilot", "semantic-evaluation", "semantic-production", "in-agent-semantic-production", "groq-status", "groq-benchmark", "groq-semantic", "groq-replay", "groq-reconcile", "hf-space-status", "hf-space-semantic", "export-tasks", "import-results", "portable-compiler-status", "validate-registry", "classify-seeds", "evaluate-seeds", "promote-seeds", "disambiguate-seeds", "semantic-relationships", "semantic-relationship-audit", "relationship-review", "relationship-reconcile", "visvarupa-audit", "extract", "build-incremental", "build-clean-compare", "build", "validate", "coverage", "neighbors", "traverse", "evidence", "evaluation-seed"])
    parser.add_argument("urls", nargs="*")
    parser.add_argument("--max-pages", type=int, default=100)
    parser.add_argument("--persist-interval", type=int, default=Crawl_PERSIST_INTERVAL,
                        help="pages between canonical snapshot compactions; deltas remain restart-safe")
    parser.add_argument("--work", default=None)
    parser.add_argument("--db-path", default=r"C:\Users\vedan\Python\GooglePlugin\chroma_db\chroma.sqlite3")
    parser.add_argument("--node", default=None)
    parser.add_argument("--assertion", default=None)
    parser.add_argument("--predicate", default=None)
    parser.add_argument("--depth", type=int, default=2)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--include-candidates", action="store_true")
    parser.add_argument("--sample-size", type=int, default=100)
    parser.add_argument("--provider", default="deterministic")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--min-support", type=int, default=3)
    parser.add_argument("--min-books", type=int, default=2)
    parser.add_argument("--allow-provisional", action="store_true")
    parser.add_argument("--max-promotions", type=int, default=500)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--in-agent-mode", choices=("auto", "claim", "ingest"), default="auto",
                        help="continuous in-agent semantic workflow phase")
    parser.add_argument("--no-recover-claims", action="store_true",
                        help="leave stale in-agent claims untouched")
    parser.add_argument("--entity-limit", type=int, default=50,
                        help="semantic-production upstream entity review limit")
    parser.add_argument("--hypothesis-limit", type=int, default=50,
                        help="semantic-production upstream relationship hypothesis limit")
    parser.add_argument("--max-tokens", type=int, default=1600)
    parser.add_argument("--processing-limit", type=int, default=None)
    parser.add_argument("--allow-remote-corpus", action="store_true")
    parser.add_argument("--archive-only", action="store_true",
                        help="use only the verified extracted source archive; never fetch robots/pages")
    parser.add_argument("--zero-cost-confirmed", action="store_true", default=None)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--model", default=None)
    parser.add_argument("--reasoning-effort", default=None)
    parser.add_argument("--task-file", default=None)
    parser.add_argument("--merge-existing-delta", action="store_true",
                        help="merge the persisted incremental seed-discovery delta without rescanning")
    parser.add_argument("--merge-delta", action="store_true",
                        help="merge a freshly scanned incremental seed-discovery delta")
    parser.add_argument("--repair-legacy-merge-counts", action="store_true",
                        help="repair counts from the pre-idempotency incremental merge implementation")
    parser.add_argument("--allow-changed", action="store_true",
                        help="allow incremental seed discovery to process changed existing passage IDs")
    parser.add_argument("--no-restore", action="store_true",
                        help="audit historical relationships without rewriting the approval/materialization artifacts")
    args = parser.parse_args()
    if args.command == "inventory":
        if args.archive_only and (ROOT / "inventory.json").exists():
            # The published inventory is already the authoritative catalog
            # result; avoid pretending that synthetic archive navigation is a
            # byte-identical catalog page.
            result = {"works": len(json.loads((ROOT / "inventory.json").read_text(encoding="utf-8")).get("works", [])),
                      "source": "inventory.json", "archive_only": True}
        else:
            result = {"works": len(inventory(Fetcher(archive_only=args.archive_only))["works"])}
    elif args.command == "discover":
        result = discover(Fetcher(archive_only=args.archive_only), args.urls)
    elif args.command == "crawl":
        result = crawl(max_pages=args.max_pages, work_slug=args.work,
                       persist_interval=args.persist_interval)
    elif args.command == "ingest":
        result = ingest(Fetcher(archive_only=args.archive_only), args.urls)
    elif args.command == "import-chroma":
        from chroma_adapter import import_chroma
        result = import_chroma(args.db_path)
    elif args.command == "reclassify":
        result = reclassify_summaries()
    elif args.command == "registry-init":
        from registry_expansion import initialize_registry
        result = initialize_registry(force=args.force)
    elif args.command == "registry-audit":
        from registry_expansion import registry_audit
        result = registry_audit()
    elif args.command == "discover-seeds":
        from registry_expansion import discover_registry
        result = discover_registry(force=args.force)
    elif args.command == "discover-seeds-incremental":
        from incremental_seed_discovery import (merge_existing_delta,
                                                repair_legacy_merge_counts,
                                                run_incremental_discovery)
        result = (repair_legacy_merge_counts() if args.repair_legacy_merge_counts else
                  merge_existing_delta() if args.merge_existing_delta else
                  run_incremental_discovery(merge=(args.merge_delta or args.force),
                                            allow_changed=args.allow_changed))
    elif args.command == "repair-registry":
        from registry_expansion import repair_registry_evidence
        result = repair_registry_evidence()
    elif args.command == "registry-reconcile":
        from registry_reconcile import reconcile
        result = reconcile()
    elif args.command == "deduplicate-evidence":
        from evidence_dedup import deduplicate
        result = deduplicate(force=args.force)
    elif args.command == "contextual-review":
        from contextual_candidate_review import run as run_contextual_review
        result = run_contextual_review(batch_size=args.batch_size, force=args.force)
    elif args.command == "contextual-reclassify":
        from contextual_reclassification import run as run_contextual_reclassification
        result = run_contextual_reclassification()
    elif args.command == "semantic-pilot":
        from semantic_engine import run as run_semantic_pilot
        result = run_semantic_pilot(
            pilot_size=args.sample_size, provider_name=args.provider, force=args.force,
            allow_remote_corpus=args.allow_remote_corpus, zero_cost_confirmed=args.zero_cost_confirmed,
            batch_size=args.batch_size, max_tokens=args.max_tokens, model=args.model,
            reasoning_effort=args.reasoning_effort, processing_limit=args.processing_limit)
    elif args.command == "semantic-evaluation":
        from semantic_evaluation import run as run_semantic_evaluation
        result = run_semantic_evaluation(sample_size=args.sample_size, force=args.force)
    elif args.command == "semantic-production":
        from semantic_production import run as run_semantic_production
        result = run_semantic_production(limit_entities=args.entity_limit,
                                         limit_hypotheses=args.hypothesis_limit,
                                         direct_batch_size=(args.batch_size if args.batch_size != 1 else 25),
                                         force=args.force)
    elif args.command == "in-agent-semantic-production":
        from in_agent_semantic_production import run as run_in_agent_semantic_production
        result = run_in_agent_semantic_production(
            batch_size=(args.batch_size if args.batch_size != 1 else 10),
            mode=args.in_agent_mode, recover_claims=not args.no_recover_claims)
    elif args.command == "groq-status":
        from groq_semantic import provider_status
        result = provider_status()
    elif args.command == "groq-benchmark":
        from groq_semantic import run_benchmark
        result = run_benchmark(execute=args.execute, model=args.model, reasoning_effort=args.reasoning_effort)
    elif args.command == "groq-semantic":
        from groq_semantic import run_semantic_batch
        result = run_semantic_batch(max_passages=args.processing_limit or args.sample_size, batch_size=args.batch_size,
                                    max_tokens=args.max_tokens,
                                    allow_remote_corpus=args.allow_remote_corpus,
                                    zero_cost_confirmed=args.zero_cost_confirmed, force=args.force,
                                    model=args.model, reasoning_effort=args.reasoning_effort)
    elif args.command == "groq-replay":
        from groq_semantic import replay_historical
        result = replay_historical()
    elif args.command == "groq-reconcile":
        from groq_semantic import reconcile_live_extractions
        result = reconcile_live_extractions()
    elif args.command == "hf-space-status":
        from hf_space_semantic import provider_status
        result = provider_status()
    elif args.command == "hf-space-semantic":
        from hf_space_semantic import run_hf_space_batch
        result = run_hf_space_batch(max_passages=args.processing_limit or args.sample_size,
                                    batch_size=args.batch_size, max_tokens=args.max_tokens,
                                    model=args.model, reasoning_effort=args.reasoning_effort,
                                    allow_remote_corpus=args.allow_remote_corpus,
                                    zero_cost_confirmed=args.zero_cost_confirmed, force=args.force)
    elif args.command == "export-tasks":
        from task_exchange import export_tasks
        result = export_tasks(
            limit=args.processing_limit or args.sample_size,
            output_path=args.task_file,
            include_source_text=args.allow_remote_corpus,
            allow_remote_corpus=args.allow_remote_corpus,
            include_processed=args.force,
        )
    elif args.command == "import-results":
        from task_exchange import import_results
        if not args.task_file:
            parser.error("--task-file is required for import-results")
        result = import_results(result_path=args.task_file, force=args.force)
    elif args.command == "portable-compiler-status":
        from task_exchange import compiler_integration_status
        result = compiler_integration_status()
    elif args.command == "validate-registry":
        from registry_expansion import validate_registry_artifacts
        result = validate_registry_artifacts()
    elif args.command == "classify-seeds":
        from registry_expansion import classify_registry
        result = classify_registry()
    elif args.command == "evaluate-seeds":
        from registry_expansion import evaluate_registry
        result = evaluate_registry(args.sample_size)
    elif args.command == "promote-seeds":
        from registry_expansion import promote_registry
        result = promote_registry(min_support=args.min_support, min_books=args.min_books,
                                  allow_provisional=args.allow_provisional, max_promotions=args.max_promotions)
    elif args.command == "disambiguate-seeds":
        from alias_disambiguation import run_disambiguation
        result = run_disambiguation()
    elif args.command == "semantic-relationships":
        from semantic_relationships import run as run_semantic_relationships
        result = run_semantic_relationships(force=args.force)
    elif args.command == "semantic-relationship-audit":
        from semantic_relationships import reconcile_excerpt_audit
        result = reconcile_excerpt_audit()
    elif args.command == "relationship-review":
        from semantic_relationships import review_relationships
        result = review_relationships(max_promotions=args.max_promotions,
                                     allow_provisional=args.allow_provisional)
    elif args.command == "relationship-reconcile":
        from relationship_reconciliation import reconcile
        result = reconcile(restore=not args.no_restore)
    elif args.command == "visvarupa-audit":
        from visvarupa_reuse import build_artifacts
        result = build_artifacts()
    elif args.command == "extract":
        result = build()
    elif args.command == "build-incremental":
        result = build(use_extraction_cache=True, force_extraction=args.force)
    elif args.command == "build-clean-compare":
        result = build_clean_compare()
    elif args.command == "repair-graph":
        result = repair_graph()
    elif args.command == "build":
        result = build()
    elif args.command == "coverage":
        result = coverage()
    elif args.command == "neighbors":
        node_id = args.node or (args.urls[0] if args.urls else None)
        if not node_id:
            raise SystemExit("neighbors requires --node NODE_ID or a positional node ID")
        result = neighbors(node_id, predicate=args.predicate,
                           include_candidates=args.include_candidates, limit=args.limit)
    elif args.command == "traverse":
        node_id = args.node or (args.urls[0] if args.urls else None)
        if not node_id:
            raise SystemExit("traverse requires --node NODE_ID or a positional node ID")
        result = traverse(node_id, depth=args.depth, predicate=args.predicate,
                          include_candidates=args.include_candidates, max_results=args.limit)
    elif args.command == "evidence":
        assertion_id = args.assertion or (args.urls[0] if args.urls else None)
        if not assertion_id:
            raise SystemExit("evidence requires --assertion ASSERTION_ID or a positional assertion ID")
        # Evidence lookup is intentionally allowed to inspect pending records
        # as well as accepted edges, so reviewers can inspect a candidate
        # without moving it into the accepted graph.
        result = evidence_lookup(assertion_id, include_candidates=True)
    elif args.command == "evaluation-seed":
        result = evaluation_seed(args.sample_size)
    else:
        result = validate()
    # Keep command output portable on Windows consoles whose legacy code page
    # cannot encode the corpus's Sanskrit diacritics.
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
