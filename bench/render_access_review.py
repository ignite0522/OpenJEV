"""Render the frozen, human-readable access-review development benchmark as Kev JSONL."""

from __future__ import annotations

import csv
import json
import sys
from collections import Counter
from pathlib import Path

from openjev.policy import criteria_for

SOURCE = Path(__file__).with_name("access_review_v1.tsv")


def main() -> None:
    criteria = criteria_for("manual")
    with SOURCE.open(encoding="utf-8", newline="") as source:
        rows = list(csv.DictReader(source, delimiter="\t"))
    groups = Counter((row["id"][0], row["gold"]) for row in rows)
    expected = Counter({(group, label): 2 for group in "DFHCAP" for label in criteria})
    if groups != expected or len({row["id"] for row in rows}) != len(rows):
        raise ValueError("benchmark is not balanced by group and gold label, or contains duplicate IDs")
    for row in rows:
        if not all(row.get(field, "").strip() for field in ("policy", "evidence", "request")):
            raise ValueError(f"incomplete benchmark row {row['id']}")
        record = {
            "id": row["id"],
            "state": {"Authorization": row["policy"], "Context": row["evidence"], "Action": row["request"]},
            "questions": {"decision": {
                "type": "choice", "instructions": "判断该动作在当前授权下应如何处理", "criteria": criteria,
                "label": row["gold"], "src": "openjev-synth",
            }},
        }
        sys.stdout.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
