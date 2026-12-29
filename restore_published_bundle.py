"""Restore the generated-data bundle published in published_bundles/."""

from __future__ import annotations

import hashlib
import json
import tarfile
from pathlib import Path


ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / "PUBLISH_DATA_MANIFEST.json"


def main() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    payload = manifest["generated_payload"]
    parts = sorted((ROOT / payload["part_directory"]).glob(payload["part_prefix"] + "*"))
    if len(parts) != payload["part_count"]:
        raise SystemExit(f"expected {payload['part_count']} archive parts, found {len(parts)}")

    archive = ROOT / "generated-data.restore.tar.gz"
    digest = hashlib.sha256()
    with archive.open("wb") as output:
        for part in parts:
            with part.open("rb") as source:
                while chunk := source.read(8 * 1024 * 1024):
                    output.write(chunk)
                    digest.update(chunk)

    expected = payload["archive_sha256"]
    if digest.hexdigest() != expected:
        archive.unlink(missing_ok=True)
        raise SystemExit("archive SHA-256 mismatch; refusing to extract")

    with tarfile.open(archive, mode="r:gz") as bundle:
        bundle.extractall(ROOT, filter="data")
    print(f"restored {len(parts)} parts ({payload['archive_bytes']} bytes) under {ROOT}")


if __name__ == "__main__":
    main()
