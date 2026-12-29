from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT.parent / "vedabase-knowledge-graph"
ROOTS = ["cache", "registry", "data", "graph", "corpus", "reports"]
MAX_PART_BYTES = 90_000_000
PREFIX = "generated-data.tar.gz.part"
CHUNK = 8 * 1024 * 1024

DATABASE_SUFFIXES = {".sqlite", ".sqlite3", ".db"}

EXCLUDED_DIRS = {
    ".git", ".venv", "venv", "__pycache__", ".previous"
}

EXCLUDED_NAMES = {
    ".env", "credentials.json", "secrets.json",
    "token.json", "id_rsa", "id_ed25519"
}


def excluded(path: Path) -> bool:
    name = path.name.lower()

    return (
        any(p.lower() in EXCLUDED_DIRS for p in path.parts)
        or name in EXCLUDED_NAMES
        or name.startswith(".env.")
        or name.endswith((
            "-wal", "-shm", "-journal",
            ".pyc", ".pem", ".key", ".pfx"
        ))
    )


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def snapshot_database(source: Path, target: Path) -> None:
    print(f"Validating database: {source.name}", flush=True)

    with sqlite3.connect(
        source.resolve().as_uri() + "?mode=ro",
        uri=True
    ) as original:
        with sqlite3.connect(target) as snapshot:
            original.backup(snapshot)

            result = snapshot.execute(
                "PRAGMA integrity_check"
            ).fetchall()

            if result != [("ok",)]:
                raise RuntimeError(
                    f"Database integrity failure: {source}"
                )


def main() -> None:
    if not SOURCE.is_dir():
        raise RuntimeError(f"Source not found: {SOURCE}")

    stage = Path(tempfile.mkdtemp(
        prefix="vedabase-publication-",
        dir=ROOT.parent
    ))

    snapshot = stage / "snapshot"
    bundles = stage / "published_bundles"

    snapshot.mkdir()
    bundles.mkdir()

    inventory = []
    exclusions = []
    total_bytes = 0

    print(f"Source: {SOURCE}")
    print(f"Staging directory: {stage}")

    for folder in ROOTS:
        source_folder = SOURCE / folder

        if not source_folder.is_dir():
            raise RuntimeError(
                f"Required folder missing: {folder}"
            )

        print(f"Snapshotting {folder}...", flush=True)

        for source_file in sorted(source_folder.rglob("*")):
            relative = source_file.relative_to(SOURCE)

            if source_file.is_symlink():
                exclusions.append(relative.as_posix())
                continue

            if not source_file.is_file():
                continue

            if excluded(relative):
                exclusions.append(relative.as_posix())
                continue

            target = snapshot / relative
            target.parent.mkdir(parents=True, exist_ok=True)

            if source_file.suffix.lower() in DATABASE_SUFFIXES:
                snapshot_database(source_file, target)
            else:
                before = source_file.stat()
                shutil.copy2(source_file, target)
                after = source_file.stat()

                if (
                    before.st_size != after.st_size
                    or before.st_mtime_ns != after.st_mtime_ns
                ):
                    raise RuntimeError(
                        f"Source changed during copy: {source_file}"
                    )

            size = target.stat().st_size
            total_bytes += size

            inventory.append({
                "path": relative.as_posix(),
                "bytes": size,
                "sha256": sha256(target),
                "status": "included"
            })

    print("Compressing snapshot...", flush=True)

    archive = stage / "generated-data.tar.gz"

    with tarfile.open(
        archive, "w:gz", compresslevel=6
    ) as bundle:
        for folder in ROOTS:
            path = snapshot / folder
            if path.exists():
                bundle.add(path, arcname=folder)

    print("Splitting archive...", flush=True)

    parts = []

    with archive.open("rb") as stream:
        index = 0

        while chunk := stream.read(MAX_PART_BYTES):
            part = bundles / f"{PREFIX}{index:03d}"
            part.write_bytes(chunk)

            parts.append({
                "name": part.name,
                "bytes": part.stat().st_size,
                "sha256": sha256(part)
            })

            index += 1

    archive_hash = sha256(archive)

    manifest = {
        "version": "github-publish-snapshot-v4",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "destination": "vedant-rupwal/Vedabase_Knowledge_Graph",
        "branch": "phase6-publish",
        "content_policy": {
            "code_docs_tests_and_small_indexes":
                "stored at their original paths",
            "large_generated_payload":
                "stored as a compressed restorable archive",
            "credentials":
                "filename exclusions applied; review required"
        },
        "generated_payload": {
            "archive_format": "tar.gz",
            "archive_sha256": archive_hash,
            "archive_bytes": archive.stat().st_size,
            "uncompressed_source_bytes": total_bytes,
            "source_roots": ROOTS,
            "part_directory": "published_bundles",
            "part_prefix": PREFIX,
            "part_count": len(parts),
            "max_part_bytes": MAX_PART_BYTES,
            "restore_command": "python restore_published_bundle.py",
            "parts": parts
        },
        "historical_manifest": "PUBLISH_DATA_MANIFEST.v3.json",
        "snapshot_inventory": "PUBLISH_SNAPSHOT_INVENTORY.json"
    }

    (stage / "PUBLISH_DATA_MANIFEST.json").write_text(
        json.dumps(manifest, indent=2),
        encoding="utf-8"
    )

    (stage / "PUBLISH_SNAPSHOT_INVENTORY.json").write_text(
        json.dumps({
            "included": inventory,
            "excluded": exclusions
        }, indent=2),
        encoding="utf-8"
    )

    print("Verifying archive parts...", flush=True)

    combined = hashlib.sha256()

    for part in parts:
        path = bundles / part["name"]

        if sha256(path) != part["sha256"]:
            raise RuntimeError(f"Part hash mismatch: {path}")

        with path.open("rb") as stream:
            while chunk := stream.read(CHUNK):
                combined.update(chunk)

    if combined.hexdigest() != archive_hash:
        raise RuntimeError("Combined archive hash mismatch")

    print(json.dumps({
        "status": "STAGING_COMPLETE",
        "staging_directory": str(stage),
        "files": len(inventory),
        "excluded_files": len(exclusions),
        "source_bytes": total_bytes,
        "archive_bytes": archive.stat().st_size,
        "part_count": len(parts),
        "archive_sha256": archive_hash
    }, indent=2))


if __name__ == "__main__":
    main()
