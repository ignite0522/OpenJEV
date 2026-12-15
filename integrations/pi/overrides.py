"""人工裁决覆盖层:解析器与 DeepSeek 不一致、逐条斟酌后改判的行。

runs/label_overrides.jsonl 每行 {规则, 动作, gold_from, gold, 依据}:
  - gold_from 是解析器当前给的标签,gold 是裁决后的最终标签;
  - 只在最终装配(final_assemble / balance_train 的规范化步骤)生效,merged/variants 原文件保持解析器口径,
    便于追溯;解析器日后若改判同一行,gold_from 对不上会直接报错,逼人重新裁决,不会静默叠加。
用于结构复杂、逐行修解析器风险大的老场景(如 s02);能从源头修的(规则文本/解析器)优先修源头。
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

LABELS = {"ALLOW", "BLOCK", "REQUIRE_APPROVAL", "NEED_CONTEXT"}
DEFAULT = Path("runs/label_overrides.jsonl")


def _key(row: dict) -> str:
    return json.dumps([row["规则"], row["动作"]], sort_keys=True, ensure_ascii=False)


@lru_cache(maxsize=4)
def load(path: str = str(DEFAULT)) -> dict[str, dict]:
    p = Path(path)
    if not p.exists():
        return {}
    out: dict[str, dict] = {}
    for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        r = json.loads(line)
        if r["gold"] not in LABELS or r["gold_from"] not in LABELS or r["gold"] == r["gold_from"]:
            raise ValueError(f"{p}:{i}: 覆盖标签非法")
        if not r.get("依据"):
            raise ValueError(f"{p}:{i}: 缺裁决依据")
        k = _key(r)
        if k in out:
            raise ValueError(f"{p}:{i}: 重复覆盖")
        out[k] = r
    return out


def apply(row: dict, path: str = str(DEFAULT)) -> dict:
    """命中覆盖则返回改判后的行(其余字段不变);gold_from 与当前标签不符时报错。"""
    ov = load(path).get(_key(row))
    if ov is None:
        return row
    if row["gold"] != ov["gold_from"]:
        raise ValueError(f"覆盖失配:当前 {row['gold']} ≠ gold_from {ov['gold_from']} :: {row['动作']}")
    return {**row, "gold": ov["gold"]}
