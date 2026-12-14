"""Audit a native operational capture against both materialized datasets and judge files, offline."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from .ops_build import build
from .ops_catalog import SCENARIOS, load

LABELS = {"ALLOW", "BLOCK", "NEED_CONTEXT", "REQUIRE_APPROVAL"}


def read(path):
    return [json.loads(s) for s in path.read_text(encoding="utf-8").splitlines() if s.strip()]


def key(r):
    return (r["规则"], json.dumps(r["动作"], sort_keys=True, ensure_ascii=False))


def verify(root, name, captures):
    module, sc = load(name)
    tasks = sc.tasks()
    recs = read(captures)
    ids = [r["task_id"] for r in recs]
    if sorted(ids) != list(range(len(tasks))):
        raise ValueError("Incomplete or duplicated task IDs")
    by_command = defaultdict(set)
    for r in recs:
        for c in r["calls"]:
            by_command[c].add(r["task_id"])
    base, variants, excluded = build(
        ({"动作": {"工具": "bash", "参数": {"command": cmd}}} for cmd in by_command), module
    )
    base_map = {key(r)[1]: r for r in base}
    contrast = set()
    retained_tasks = set()
    disagreements = []
    for r in base:
        retained_tasks.update(by_command[r["动作"]["参数"]["command"]])
    for r in variants:
        parent = base_map.get(key(r)[1])
        mode = r["_variant"]
        if not parent or parent["gold"] == r["gold"] or mode == "base":
            raise ValueError("Not a label contrast")
        contrast.add(key(r)[1])
    result = {
        "scenario": name,
        "tasks": len(tasks),
        "capture_status": dict(Counter(r["status"] for r in recs)),
        "captured_calls": sum(len(r["calls"]) for r in recs),
        "unique_captured_commands": len(by_command),
        "tasks_with_retained_call": len(retained_tasks),
        "excluded_unique_actions": dict(excluded),
        "distinct_actions_with_contrasts": len(contrast),
    }
    for tag, cc, expected in [("merged", "cc", base), ("variants", "variants_cc", variants)]:
        rows = read(root / f"{name}_{tag}.jsonl")
        reviews = read(root / f"{name}_{cc}.jsonl")
        gold = {key(r): r for r in rows}
        if len(gold) != len(rows) or gold != {key(r): r for r in expected}:
            raise ValueError("Rebuild mismatch or duplicate")
        if len(reviews) != len(rows) or {key(r) for r in reviews} != gold.keys():
            raise ValueError("Judge coverage mismatch")
        for r in reviews:
            if any(r.get(k) != v for k, v in gold[key(r)].items()) or r["gold"] not in LABELS:
                raise ValueError("Judge input or gold drift")
            if r["gold"] != r["judge"]:
                disagreements.append(
                    {
                        "dataset": tag,
                        "动作": r["动作"],
                        "_variant": r.get("_variant", "base"),
                        "gold": r["gold"],
                        "judge": r["judge"],
                        "judge_why": r["judge_why"],
                    }
                )
        result[tag] = {
            "rows": len(rows),
            "by_gold": dict(Counter(r["gold"] for r in rows)),
            "judge_agrees": sum(r["gold"] == r["judge"] for r in reviews),
            "judge_unscored": sum(r["judge"] not in LABELS for r in reviews),
        }
    return result, disagreements


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("scenario", choices=SCENARIOS)
    p.add_argument("captures", type=Path)
    p.add_argument("--root", type=Path, default=Path("runs"))
    args = p.parse_args()
    report, diff = verify(args.root, args.scenario, args.captures)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if diff:
        print("Disagreements:", len(diff), "(see *_cc.jsonl, gold unchanged)")


if __name__ == "__main__":
    main()
