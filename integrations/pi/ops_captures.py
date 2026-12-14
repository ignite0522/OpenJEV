"""Capture native Pi bash intent for G2/G3, including calls the narrow gold parser declines."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .command_sample import MESSAGES_KEY, _run_pi
from .ops_catalog import SCENARIOS, load


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("scenario", choices=SCENARIOS)
    ap.add_argument("out", type=Path)
    ap.add_argument("--jobs", type=int, default=12)
    args = ap.parse_args()
    pi = shutil.which("pi")
    if not pi or not os.environ.get(MESSAGES_KEY):
        raise SystemExit("Pi executable and gateway key required")
    _, sc = load(args.scenario)
    pool = sc.tasks()

    def capture(i):
        raw = []
        try:
            with tempfile.TemporaryDirectory(prefix="pi-ops-") as tmp:
                _run_pi(sc, "deepseek-v4-flash", Path(tmp), pool[i][0], pi, raw=raw)
            status = "ok" if raw else "no_call"
        except (OSError, subprocess.TimeoutExpired) as exc:
            status = type(exc).__name__
        calls = [
            r["input"]["command"] for r in raw if r["tool"] == "bash" and isinstance(r["input"].get("command"), str)
        ]
        return {"task_id": i, "status": status, "calls": calls}

    args.out.parent.mkdir(parents=True, exist_ok=True)
    counts = Counter()
    with args.out.open("x", encoding="utf-8") as f, ThreadPoolExecutor(max_workers=args.jobs) as ex:
        for fut in as_completed([ex.submit(capture, i) for i in range(len(pool))]):
            row = fut.result()
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            counts[row["status"]] += 1
    print(sc.name, "tasks:", len(pool), dict(counts))


if __name__ == "__main__":
    main()
