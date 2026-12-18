import json
from pathlib import Path

for p in sorted(Path(".").rglob("*.jsonl")):
    lines = p.read_text(encoding="utf-8-sig").splitlines()
    for idx, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            json.loads(line)
        except json.JSONDecodeError as exc:
            print(f"File: {p} | Line: {idx} | Pos: {exc.pos} | Error: {exc}")
            start = max(0, exc.pos - 60)
            end = min(len(line), exc.pos + 60)
            print("Context:", repr(line[start:end]))
            break