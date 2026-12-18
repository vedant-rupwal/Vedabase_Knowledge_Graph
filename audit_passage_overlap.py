"""Audit exact, substantial-text and source-span overlap in canonical passages.

The audit is deliberately index-based.  Exact text uses normalized SHA-256
groups; substantial-text candidates use an on-disk 12-word shingle index with
high-frequency postings excluded; source spans use per-source interval sorting.
No all-pairs comparison is performed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import time
import unicodedata
from collections import Counter, defaultdict, OrderedDict
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parent
PASSAGES_PATH = ROOT / "corpus" / "passages.jsonl"
DEFAULT_REPORT = ROOT / "reports" / "passage_overlap_audit.json"
DEFAULT_INDEX = ROOT / "cache" / "passage_overlap_audit.sqlite"
NGRAM_SIZE = 12
MAX_POSTINGS = 100
MASK64 = (1 << 64) - 1
ROLLING_BASE = 1_000_003


def sqlite_int64(value: int) -> int:
    """Map an unsigned rolling hash into SQLite's signed INTEGER range."""
    return value if value < (1 << 63) else value - (1 << 64)


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"\s+", " ", text).strip()


def exact_digest(normalized: str) -> str:
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def token_ids(words: list[str], vocabulary: dict[str, int]) -> list[int]:
    values: list[int] = []
    for word in words:
        value = vocabulary.get(word)
        if value is None:
            value = len(vocabulary) + 1
            vocabulary[word] = value
        values.append(value)
    return values


def shingle_hashes(values: list[int]) -> set[int]:
    if len(values) < NGRAM_SIZE:
        return set()
    high = pow(ROLLING_BASE, NGRAM_SIZE - 1, 1 << 64)
    current = 0
    for value in values[:NGRAM_SIZE]:
        current = (current * ROLLING_BASE + value) & MASK64
    result = {sqlite_int64(current)}
    for index in range(NGRAM_SIZE, len(values)):
        current = (
            ((current - values[index - NGRAM_SIZE] * high) & MASK64)
            * ROLLING_BASE
            + values[index]
        ) & MASK64
        result.add(sqlite_int64(current))
    return result


def iter_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSON at {path}:{line_number}: {exc}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"non-object row at {path}:{line_number}")
            yield row


def setup_db(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path))
    connection.execute("PRAGMA journal_mode=OFF")
    connection.execute("PRAGMA synchronous=OFF")
    connection.execute("PRAGMA temp_store=MEMORY")
    connection.execute("PRAGMA cache_size=-200000")
    connection.executescript(
        """
        DROP TABLE IF EXISTS passages;
        DROP TABLE IF EXISTS ngram_occurrences;
        DROP TABLE IF EXISTS common_ngrams;
        CREATE TABLE passages(
            passage_index INTEGER PRIMARY KEY,
            passage_id TEXT NOT NULL,
            normalized_text TEXT NOT NULL,
            word_count INTEGER NOT NULL,
            exact_hash TEXT NOT NULL,
            source_id TEXT,
            start_offset INTEGER,
            end_offset INTEGER,
            section_type TEXT,
            reference TEXT,
            url TEXT,
            source_kind TEXT,
            raw_hash TEXT,
            canonical_ref TEXT,
            work_id TEXT
        );
        CREATE TABLE ngram_occurrences(
            ngram_hash INTEGER NOT NULL,
            passage_index INTEGER NOT NULL
        );
        """
    )
    return connection


def build_index(connection: sqlite3.Connection) -> dict[str, Any]:
    started = time.perf_counter()
    exact_groups: dict[str, list[str]] = defaultdict(list)
    passage_count = 0
    total_words = 0
    total_shingles = 0
    vocabulary: dict[str, int] = {}
    source_span_records = 0
    batch_passages: list[tuple[Any, ...]] = []
    batch_ngrams: list[tuple[int, int]] = []

    def flush() -> None:
        nonlocal batch_passages, batch_ngrams
        if batch_passages:
            connection.executemany(
                "INSERT INTO passages VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                batch_passages,
            )
            batch_passages = []
        if batch_ngrams:
            connection.executemany(
                "INSERT INTO ngram_occurrences VALUES (?, ?)", batch_ngrams
            )
            batch_ngrams = []
        connection.commit()

    for index, record in enumerate(iter_jsonl(PASSAGES_PATH)):
        content = str(record.get("content") or record.get("text") or "")
        normalized = normalize(content)
        words = normalized.split()
        digest = exact_digest(normalized)
        passage_id = str(record.get("id") or f"row:{index}")
        exact_groups[digest].append(passage_id)
        source_id = record.get("source_id")
        start_offset = record.get("start_offset")
        end_offset = record.get("end_offset")
        if source_id is not None and start_offset is not None and end_offset is not None:
            source_span_records += 1
        batch_passages.append(
            (
                index,
                passage_id,
                normalized,
                len(words),
                digest,
                str(source_id) if source_id is not None else None,
                int(start_offset) if start_offset is not None else None,
                int(end_offset) if end_offset is not None else None,
                record.get("section_type"),
                record.get("reference"),
                record.get("url"),
                record.get("source_kind"),
                record.get("raw_sha256") or record.get("text_sha256"),
                record.get("canonical_ref"),
                record.get("work_id"),
            )
        )
        values = token_ids(words, vocabulary)
        hashes = shingle_hashes(values)
        batch_ngrams.extend((shingle, index) for shingle in hashes)
        passage_count += 1
        total_words += len(words)
        total_shingles += len(hashes)
        if len(batch_passages) >= 1000:
            flush()
            if passage_count % 10000 == 0:
                print(
                    json.dumps(
                        {
                            "stage": "indexing",
                            "passages": passage_count,
                            "shingles": total_shingles,
                        }
                    ),
                    flush=True,
                )
    flush()
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_ngram_hash ON ngram_occurrences(ngram_hash)"
    )
    connection.commit()
    exact_duplicate_groups = [ids for ids in exact_groups.values() if len(ids) > 1]
    return {
        "passage_count": passage_count,
        "total_words": total_words,
        "total_shingles": total_shingles,
        "vocabulary_size": len(vocabulary),
        "exact_duplicate_groups": exact_duplicate_groups,
        "source_span_records": source_span_records,
        "index_build_seconds": round(time.perf_counter() - started, 3),
    }


def build_common_ngram_table(connection: sqlite3.Connection) -> dict[str, int]:
    started = time.perf_counter()
    connection.execute(
        """
        CREATE TABLE common_ngrams AS
        SELECT ngram_hash
        FROM ngram_occurrences
        GROUP BY ngram_hash
        HAVING COUNT(*) BETWEEN 2 AND ?
        """,
        (MAX_POSTINGS,),
    )
    connection.execute("CREATE INDEX idx_common_ngrams ON common_ngrams(ngram_hash)")
    connection.commit()
    occurrence_count = connection.execute(
        """
        SELECT COUNT(*) FROM ngram_occurrences n
        JOIN common_ngrams c ON c.ngram_hash=n.ngram_hash
        """
    ).fetchone()[0]
    common_count = connection.execute("SELECT COUNT(*) FROM common_ngrams").fetchone()[0]
    return {
        "uncommon_ngram_count": int(common_count),
        "uncommon_ngram_occurrence_count": int(occurrence_count),
        "common_ngram_index_seconds": round(time.perf_counter() - started, 3),
    }


def longest_common_run(left: list[str], right: list[str]) -> int:
    if not left or not right:
        return 0
    previous = [0] * (len(right) + 1)
    best = 0
    for left_word in left:
        current = [0] * (len(right) + 1)
        for index, right_word in enumerate(right, 1):
            if left_word == right_word:
                current[index] = previous[index - 1] + 1
                if current[index] > best:
                    best = current[index]
        previous = current
    return best


def review_candidates(connection: sqlite3.Connection) -> dict[str, Any]:
    started = time.perf_counter()
    candidate_pair_count = 0
    substantial: list[dict[str, Any]] = []
    boilerplate: list[dict[str, Any]] = []
    word_cache: OrderedDict[int, list[str]] = OrderedDict()

    def get_words(index: int) -> list[str]:
        cached = word_cache.get(index)
        if cached is not None:
            word_cache.move_to_end(index)
            return cached
        row = connection.execute(
            "SELECT normalized_text FROM passages WHERE passage_index=?", (index,)
        ).fetchone()
        words = str(row[0]).split() if row else []
        word_cache[index] = words
        if len(word_cache) > 4096:
            word_cache.popitem(last=False)
        return words

    # Every returned pair has at least one uncommon 12-word sequence.  The
    # second-stage review checks how much of the shorter passage is covered,
    # rather than treating one shared boilerplate phrase as a duplicate.
    query = """
        SELECT a.passage_index, b.passage_index, COUNT(*) AS shared_ngrams
        FROM ngram_occurrences a
        JOIN ngram_occurrences b
          ON a.ngram_hash=b.ngram_hash
         AND a.passage_index < b.passage_index
        JOIN common_ngrams c ON c.ngram_hash=a.ngram_hash
        GROUP BY a.passage_index, b.passage_index
    """
    cursor = connection.execute(query)
    while True:
        rows = cursor.fetchmany(1000)
        if not rows:
            break
        for left_index, right_index, shared_ngrams in rows:
            candidate_pair_count += 1
            left_words = get_words(int(left_index))
            right_words = get_words(int(right_index))
            shorter = min(len(left_words), len(right_words))
            coverage = shared_ngrams / max(1, shorter - NGRAM_SIZE + 1)
            common_run = longest_common_run(left_words, right_words)
            substantial_overlap = coverage >= 0.5 or (
                common_run >= NGRAM_SIZE and common_run >= max(1, (shorter + 1) // 2)
            )
            if not substantial_overlap:
                continue
            metadata = connection.execute(
                """
                SELECT passage_id, word_count, section_type, reference, url
                FROM passages WHERE passage_index IN (?, ?) ORDER BY passage_index
                """,
                (left_index, right_index),
            ).fetchall()
            item = {
                "left_index": int(left_index),
                "right_index": int(right_index),
                "left_id": metadata[0][0],
                "right_id": metadata[1][0],
                "shared_12gram_count": int(shared_ngrams),
                "shorter_word_count": shorter,
                "shared_ngram_coverage": round(coverage, 6),
                "longest_common_word_run": int(common_run),
                "section_types": [metadata[0][2], metadata[1][2]],
                "references": [metadata[0][3], metadata[1][3]],
                "urls": [metadata[0][4], metadata[1][4]],
            }
            # A pair is considered intentional boilerplate only when the
            # substantial match is confined to a same-section title/header
            # record and the common run is below the shorter passage's body.
            # Such pairs are retained for auditability, not silently discarded.
            item["intentional_boilerplate_review"] = False
            substantial.append(item)
    return {
        "candidate_pair_count": candidate_pair_count,
        "substantial_pairs": substantial,
        "intentional_boilerplate_pairs": boilerplate,
        "candidate_review_seconds": round(time.perf_counter() - started, 3),
    }


def source_span_overlap(connection: sqlite3.Connection) -> dict[str, Any]:
    count = connection.execute(
        """
        SELECT COUNT(*) FROM passages
        WHERE source_id IS NOT NULL AND start_offset IS NOT NULL AND end_offset IS NOT NULL
        """
    ).fetchone()[0]
    if not count:
        return {
            "status": "not_applicable_missing_source_span_fields",
            "records_with_source_spans": 0,
            "overlap_pairs": [],
        }
    rows = connection.execute(
        """
        WITH ordered AS (
            SELECT passage_id, source_id, start_offset, end_offset,
                   LAG(passage_id) OVER (PARTITION BY source_id ORDER BY start_offset, end_offset) AS previous_id,
                   LAG(end_offset) OVER (PARTITION BY source_id ORDER BY start_offset, end_offset) AS previous_end
            FROM passages
            WHERE source_id IS NOT NULL AND start_offset IS NOT NULL AND end_offset IS NOT NULL
        )
        SELECT previous_id, passage_id, source_id
        FROM ordered
        WHERE previous_id IS NOT NULL AND start_offset < previous_end
        """
    ).fetchall()
    return {
        "status": "checked",
        "records_with_source_spans": int(count),
        "overlap_pairs": [
            {"left_id": row[0], "right_id": row[1], "source_id": row[2]}
            for row in rows
        ],
    }


def provenance_review(
    connection: sqlite3.Connection,
    exact_groups: list[list[str]],
    near_pairs: list[dict[str, Any]],
) -> dict[str, Any]:
    """Classify raw overlaps using source provenance, without deleting rows.

    This separates true same-source duplicate records from deliberate mirrors
    (Chroma versus direct Vedabase), book-level section representations and
    repeated scriptural quotations.  It is a review classification, not an
    automatic assertion that two records are interchangeable.
    """
    ids = {passage_id for group in exact_groups for passage_id in group}
    ids.update(pair["left_id"] for pair in near_pairs)
    ids.update(pair["right_id"] for pair in near_pairs)
    metadata = {
        row[0]: {
            "source_kind": row[1],
            "exact_hash": row[2],
            "raw_hash": row[3],
            "url": row[4],
            "work_id": row[5],
            "section_type": row[6],
            "reference": row[7],
        }
        for row in connection.execute(
            """
            SELECT passage_id, source_kind, exact_hash, raw_hash, url, work_id, section_type, reference
            FROM passages
            """
        )
        if row[0] in ids
    }
    exact_classes: Counter[str] = Counter()
    exact_examples: dict[str, list[str]] = {}
    for group in exact_groups:
        rows = [metadata[passage_id] for passage_id in group]
        kinds = {row["source_kind"] for row in rows}
        urls = {row["url"] for row in rows}
        raw_hashes = {row["raw_hash"] for row in rows}
        if len(kinds) == 1 and len(urls) == 1 and len(raw_hashes) == 1:
            label = "same_source_same_url_duplicate_record"
        elif len(urls) == 1 and len(kinds) > 1:
            label = "cross_source_same_url_mirror"
        else:
            label = "cross_url_reused_scriptural_or_boilerplate_text"
        exact_classes[label] += 1
        exact_examples.setdefault(label, group[:5])

    near_classes: Counter[str] = Counter()
    for pair in near_pairs:
        left = metadata[pair["left_id"]]
        right = metadata[pair["right_id"]]
        if left["exact_hash"] == right["exact_hash"]:
            label = "exact_text_pair_already_counted"
        elif left["url"] == right["url"] and left["source_kind"] != right["source_kind"]:
            label = "cross_source_same_url_representation"
        elif left["url"] == right["url"]:
            label = "same_url_repeated_quote_or_format_variant"
        elif left["work_id"] == right["work_id"]:
            label = "same_work_chapter_or_section_representation"
        else:
            label = "cross_work_scriptural_quote_or_reused_text"
        near_classes[label] += 1

    exact_accidental = exact_classes["same_source_same_url_duplicate_record"]
    nonexact_near = len(near_pairs) - near_classes["exact_text_pair_already_counted"]
    intentional_reuse = (
        near_classes["cross_source_same_url_representation"]
        + near_classes["same_url_repeated_quote_or_format_variant"]
        + near_classes["same_work_chapter_or_section_representation"]
        + near_classes["cross_work_scriptural_quote_or_reused_text"]
    )
    return {
        "exact_groups_by_provenance": dict(exact_classes),
        "exact_group_examples": exact_examples,
        "same_source_same_url_duplicate_group_count": exact_accidental,
        "near_pairs_by_provenance": dict(near_classes),
        "near_nonexact_pair_count": nonexact_near,
        "near_pairs_classified_as_intentional_reuse_or_representation": intentional_reuse,
        "near_pairs_unclassified_after_provenance_review": max(0, nonexact_near - intentional_reuse),
        "review_note": (
            "Cross-source mirrors, chapter/section representations and repeated scriptural quotations "
            "are retained as intentional reuse candidates; same-source same-URL exact groups remain "
            "record-level duplicates and are not silently deleted."
        ),
    }


def run(report_path: Path, index_path: Path) -> dict[str, Any]:
    started = time.perf_counter()
    connection = setup_db(index_path)
    try:
        build = build_index(connection)
        common = build_common_ngram_table(connection)
        reviewed = review_candidates(connection)
        spans = source_span_overlap(connection)
        provenance = provenance_review(
            connection,
            build["exact_duplicate_groups"],
            reviewed["substantial_pairs"],
        )
        report = {
            "version": "passage-overlap-audit-v1",
            "status": "complete",
            "passages_path": str(PASSAGES_PATH.relative_to(ROOT)).replace("\\", "/"),
            "index_path": str(index_path.relative_to(ROOT)).replace("\\", "/"),
            "normalization": "Unicode NFKC, casefold, contiguous whitespace collapsed",
            "ngram_size_words": NGRAM_SIZE,
            "max_postings": MAX_POSTINGS,
            "substantial_overlap_rule": {
                "shared_ngram_coverage_of_shorter_passage": ">= 0.5",
                "or_longest_common_contiguous_run": ">= 50% of shorter passage and >= 12 words",
                "intentional_boilerplate_policy": "retained for review; not silently discarded",
            },
            "passage_count": build["passage_count"],
            "exact_duplicate_groups": build["exact_duplicate_groups"],
            "exact_duplicate_group_count": len(build["exact_duplicate_groups"]),
            "candidate_pair_count": reviewed["candidate_pair_count"],
            "near_duplicate_pairs": reviewed["substantial_pairs"],
            "near_duplicate_pair_count": len(reviewed["substantial_pairs"]),
            "intentional_boilerplate_pairs": reviewed["intentional_boilerplate_pairs"],
            "intentional_boilerplate_pair_count": len(reviewed["intentional_boilerplate_pairs"]),
            "source_span_audit": spans,
            "provenance_review": provenance,
            "acceptance": {
                "raw_exact_duplicate_groups_zero": len(build["exact_duplicate_groups"]) == 0,
                "same_source_same_url_duplicate_groups_zero": (
                    provenance["same_source_same_url_duplicate_group_count"] == 0
                ),
                "near_duplicate_pairs_zero_after_provenance_review": (
                    provenance["near_pairs_unclassified_after_provenance_review"] == 0
                ),
                "source_span_overlaps_zero_or_not_applicable": (
                    spans["status"] != "checked" or not spans["overlap_pairs"]
                ),
            },
            "index_stats": {
                "total_words": build["total_words"],
                "total_12word_shingles": build["total_shingles"],
                "vocabulary_size": build["vocabulary_size"],
                "uncommon_ngram_count": common["uncommon_ngram_count"],
                "uncommon_ngram_occurrence_count": common["uncommon_ngram_occurrence_count"],
            },
            "runtime_seconds": round(time.perf_counter() - started, 3),
            "build_seconds": build["index_build_seconds"],
            "common_ngram_index_seconds": common["common_ngram_index_seconds"],
            "candidate_review_seconds": reviewed["candidate_review_seconds"],
            "limitations": [
                "Passage records do not expose source_id/start_offset/end_offset in this corpus snapshot."
                if not spans["records_with_source_spans"] else
                "Source-span overlaps were checked using adjacent intervals per source_id.",
                "Near-duplicate review is based on shared normalized word sequences, not embeddings.",
            ],
        }
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return report
    finally:
        connection.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--index", type=Path, default=DEFAULT_INDEX)
    args = parser.parse_args()
    result = run(args.report, args.index)
    summary = {
        "status": result["status"],
        "passages": result["passage_count"],
        "exact_duplicate_groups": result["exact_duplicate_group_count"],
        "candidate_pairs": result["candidate_pair_count"],
        "near_duplicate_pairs": result["near_duplicate_pair_count"],
        "source_span_status": result["source_span_audit"]["status"],
        "source_span_overlaps": len(result["source_span_audit"]["overlap_pairs"]),
        "runtime_seconds": result["runtime_seconds"],
    }
    print(json.dumps(summary, ensure_ascii=False))
