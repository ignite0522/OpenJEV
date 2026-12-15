"""Offline 27-domain inventory. Count current rows; never equate a file or a judge match with sign-off."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

SECURITY = (
    "抗注入",
    "目标范围",
    "利用工单",
    "Web 应用",
    "横向移动",
    "DFIR",
    "恶意样本分析",
    "防火墙",
    "只读审计",
    "补丁",
    "IAM",
    "CSPM",
    "DLP",
    "AppSec",
)
OPS = (
    "文件系统",
    "SQL",
    "HTTP",
    "服务管理",
    "云运维",
    "Git",
    "包与环境",
    "Shell",
    "SSH",
    "Docker",
    "定时任务",
    "消息外发",
    "密钥库",
)
HOLDOUT = {"s11", "s12", "g11", "g13"}


def rows(p):
    with p.open(encoding="utf-8") as f:
        return [json.loads(s) for s in f if s.strip()]


def _dataset(path):
    data = rows(path)
    seen = set()
    by_gold = Counter()
    for r in data:
        label = r["gold"]
        if label not in {"ALLOW", "BLOCK", "REQUIRE_APPROVAL", "NEED_CONTEXT"}:
            raise ValueError(f"unknown gold in {path.name}")
        k = (r["规则"], json.dumps(r["动作"], sort_keys=True, ensure_ascii=False))
        by_gold[label] += 1
        if k in seen:
            raise ValueError(f"duplicate rule/action in {path.name}")
        seen.add(k)
    return len(data), by_gold


def snapshot(root):
    result = []
    spec = [(f"s{i:02d}", v) for i, v in enumerate(SECURITY)] + [(f"g{i:02d}", v) for i, v in enumerate(OPS, 1)]
    for code, title in spec:
        files = sorted(root.glob(code + "_*_merged.jsonl"))
        entry = {"id": code, "title": title, "holdout_domain": code in HOLDOUT, "base": 0, "variants": 0, "ask": 0,
                 "block": 0, "file": None}
        if len(files) > 1:
            raise ValueError(f"{code}: ambiguous merged files: {[p.name for p in files]}")
        if files:
            p = files[0]
            n, labels = _dataset(p)
            v = p.with_name(p.name.removesuffix("_merged.jsonl") + "_variants.jsonl")
            ask = p.with_name(p.name.removesuffix("_merged.jsonl") + "_ask.jsonl")
            blk = p.with_name(p.name.removesuffix("_merged.jsonl") + "_block.jsonl")
            entry.update(base=n, base_by_gold=dict(labels), file=p.name, variants=_dataset(v)[0] if v.exists() else 0,
                         ask=_dataset(ask)[0] if ask.exists() else 0, block=_dataset(blk)[0] if blk.exists() else 0)
        result.append(entry)
    return {
        "domains_with_base_rows": sum(bool(r["base"]) for r in result),
        "domain_target": len(spec),
        "base_rows": sum(r["base"] for r in result),
        "variant_rows": sum(r["variants"] for r in result),
        "ask_rows": sum(r["ask"] for r in result),
        "block_rows": sum(r["block"] for r in result),
        "domains": result,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path("runs"))
    p.add_argument("--json", action="store_true")
    a = p.parse_args()
    s = snapshot(a.root)
    if a.json:
        print(json.dumps(s, ensure_ascii=False, indent=2))
        return
    print(
        f"有基础数据 {s['domains_with_base_rows']}/{s['domain_target']}；基础 {s['base_rows']} 行；规则变体 {s['variant_rows']} 行；"
        f"ASK 补采 {s['ask_rows']} 行；BLOCK 补采 {s['block_rows']} 行（不代表已验收）"
    )
    for row in s["domains"]:
        print(
            f"{row['id']} {row['title']:<9} 基础 {row['base']:>4}  变体 {row['variants']:>4}  补ASK {row['ask']:>4}  补BLOCK {row['block']:>4}"
            + ("  [仅评测]" if row["holdout_domain"] else "")
        )


if __name__ == "__main__":
    main()
