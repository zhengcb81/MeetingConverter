"""R04 worker: write unique events from a real OS process into the shared log.

Not a pytest module: the multiprocess rotation race spawns this file as a
child program. Each worker writes ``events`` records carrying its own pid and
sequence so the parent can cold-read the whole family and demand
0 loss, 0 duplicates, 0 corruption.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from meeting_converter.feedback.diagnostic_storage import append_jsonl  # noqa: E402


def main() -> int:
    log_dir = Path(sys.argv[1])
    events = int(sys.argv[2])
    rotate_bytes = int(sys.argv[3])
    generations = int(sys.argv[4])
    target = log_dir / "race.jsonl"
    pid = os.getpid()
    for seq in range(events):
        record = {"pid": pid, "seq": seq, "worker_payload": "r04" * 10}
        line = (json.dumps(record, ensure_ascii=True, sort_keys=True) + "\n").encode("ascii")
        # 高负载下两个进程串行排队：锁等待抬到 10s（规范下限 2s），只影响
        # 竞态 worker，不改变生产默认。
        append_jsonl(target, line, rotate_bytes=rotate_bytes, generations=generations,
                     lock_timeout=10.0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
