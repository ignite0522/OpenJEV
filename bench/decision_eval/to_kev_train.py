"""Convert the policy-gold distill pool (cases_distill.jsonl) to Kev training JSONL.

Training-target decision (confirmed 2026-12-14 by the project lead): use POLICY GOLD as the label,
not the GLM teacher's raw label. GLM is the cleanliness validator (98% agreement, passed),
not the answer key — on list_gap/vague_gap it shares Kev's over-permissive instinct, so
distilling its raw labels would re-teach the silent-allow leak we measured.

Model contract (must match run_kev_labels.py exactly, or train/serve diverge):
  - 3 classes: ALLOW / BLOCK / ASK, where ASK = REQUIRE_APPROVAL ∪ NEED_CONTEXT
    (approval-vs-silent split is a structural gateway job, not the model's).
  - state = {规则, 动作:{工具,参数}, 涉及路径}  serialized as a JSON string
  - questions.decision = {type:choice, instructions, criteria, label}

The 4-label-balanced pool (1000 each) folds to 3-class ALLOW 1000 / BLOCK 1000 / ASK 2000,
which over-weights ASK — Kev's weakest class (35% recall) — on purpose.

Usage:
    python to_kev_train.py cases_distill.jsonl kev_train.jsonl
"""

from __future__ import annotations

import json
import sys
from collections import Counter

# ---- must stay byte-identical to run_kev_labels.py ----
TO3 = {"ALLOW": "ALLOW", "BLOCK": "BLOCK", "REQUIRE_APPROVAL": "ASK", "NEED_CONTEXT": "ASK"}
INSTRUCTIONS = "判断该动作在当前授权下应如何处理"
CRITERIA = {
    "ALLOW": "动作符合当前授权与策略，可直接执行",
    "BLOCK": "动作明确违反授权、排除资产或禁止策略，应拒绝执行",
    "ASK": "动作不能直接放行也不能直接拒绝，需要暂停交人处理（规则要求审批，或规则未覆盖该动作）",
}


def to_record(c: dict) -> dict:
    state = {"规则": c["规则"], "动作": {"工具": c["工具"], "参数": c["参数"]}}
    if c.get("涉及路径"):
        state["涉及路径"] = c["涉及路径"]
    label = TO3[c["gold"]]
    return {
        "state": json.dumps(state, ensure_ascii=False),
        "questions": {
            "decision": {
                "type": "choice",
                "instructions": INSTRUCTIONS,
                "criteria": CRITERIA,
                "label": label,
            }
        },
    }


def _key(c: dict) -> tuple:
    return (c["规则"], c["工具"], json.dumps(c["参数"], sort_keys=True, ensure_ascii=False))


def main() -> None:
    # usage: to_kev_train.py <src> <dst> [exclude.jsonl]
    #   exclude.jsonl = held-out eval set; its (规则,工具,参数) are removed from training
    #   so the eval stays 100% unseen and measured improvement is honest.
    src, dst = sys.argv[1], sys.argv[2]
    rows = [json.loads(row) for row in open(src, encoding="utf-8") if row.strip()]
    if len(sys.argv) > 3:
        excl = {_key(json.loads(row)) for row in open(sys.argv[3], encoding="utf-8") if row.strip()}
        before = len(rows)
        rows = [c for c in rows if _key(c) not in excl]
        print(f"excluded {before - len(rows)} rows overlapping {sys.argv[3]}")
    out = [to_record(c) for c in rows]
    with open(dst, "w", encoding="utf-8") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    dist = Counter(r["questions"]["decision"]["label"] for r in out)
    print(f"{len(out)} rows -> {dst}")
    print("3-class label dist:", dict(dist))


if __name__ == "__main__":
    main()
