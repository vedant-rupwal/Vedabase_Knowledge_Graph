"""Start the resumable source loop after a known acquisition worker exits."""
from __future__ import annotations

import argparse
import json
import time

import source_acquisition
import source_acquisition_loop


def run(wait_for_pid: int, batch_size: int = 500, persist_interval: int = 10,
        poll_seconds: int = 30) -> dict:
    while source_acquisition._pid_running(wait_for_pid):
        time.sleep(poll_seconds)
    result = source_acquisition_loop.run(batch_size, persist_interval, poll_seconds)
    return {"status": "watchdog_complete", "waited_for_pid": wait_for_pid, "result": result}


def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--persist-interval", type=int, default=10)
    parser.add_argument("--poll-seconds", type=int, default=30)
    args = parser.parse_args()
    print(json.dumps(run(args.pid, args.batch_size, args.persist_interval, args.poll_seconds),
                     ensure_ascii=True, sort_keys=True))


if __name__ == "__main__":
    _main()
