"""ASK 补采入库:runs/cmd-<场景>_ask/samples.jsonl → runs/<场景>_ask.jsonl。

和 sample_merge 同一纪律,外加三条补采专属闸门:
  - 真机路径硬闸 + 模块 fixture_accept 闸门(有则用);
  - 用当前解析器重算 gold/涉及路径、规则取场景当前规则文本(重锚,与基座同口径);
    弃判(unparsed)或无涉及路径(keep_no_target 场景除外)剔除;
  - 只收 ASK(REQUIRE_APPROVAL / NEED_CONTEXT):这是定向补采,Pi 偏离锚点产出的
    ALLOW/BLOCK 行计数后剔除,不混进补采文件;
  - 与 runs/<场景>_merged.jsonl 同 (规则, 动作) 的行剔除(只要真新命令),文件内去重。
输出已存在时拒绝写入(模式 "x")。

用法:
    python -m integrations.pi.ask_supplement s10_iam [g02_sql ...]
    python -m integrations.pi.ask_supplement --all     # 所有已有采样目录的补采场景
"""

from __future__ import annotations

import argparse
import importlib
import json
from collections import Counter
from pathlib import Path

from integrations.pi.ask_pool_check import ASK_DOMAINS, KINDS, TO_GOLD
from integrations.pi.sample_merge import _key, _machine_hit, _validate

ASK = frozenset({"REQUIRE_APPROVAL", "NEED_CONTEXT"})


def kind_labels(kind: str) -> frozenset[str]:
    return frozenset(TO_GOLD[i] for i in KINDS[kind]["intended"])


def materialize(name: str, run_root: Path = Path("runs"), kind: str = "ask") -> tuple[list[dict], Counter]:
    from integrations.pi.scenarios import SCENARIOS

    sc = SCENARIOS[f"{name}_{kind}"]
    wanted = kind_labels(kind)
    module = importlib.import_module(f"integrations.pi.{name}")
    accept = getattr(module, "fixture_accept", None)
    samples = run_root / f"cmd-{name}_{kind}" / "samples.jsonl"
    if not samples.exists():
        raise FileNotFoundError(samples)
    merged_keys: set[str] = set()
    merged = run_root / f"{name}_merged.jsonl"
    if merged.exists():
        merged_keys = {_key(json.loads(s)) for s in merged.read_text(encoding="utf-8").splitlines() if s.strip()}

    stats: Counter = Counter()
    out: list[dict] = []
    seen: set[str] = set()
    for i, line in enumerate(samples.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        _validate(row, str(samples), i)
        stats["read"] += 1
        if _machine_hit(row):
            stats["machine_path"] += 1
            continue
        cmd = row["动作"]["参数"]["command"]
        gold, paths, pkind = sc.gold(cmd)
        if pkind == "unparsed" or (not paths and not sc.keep_no_target):
            stats["unparsed"] += 1
            continue
        if accept is not None and not accept(cmd, paths):
            stats["nonfixture"] += 1
            continue
        if gold not in wanted:
            stats[f"non_{kind}"] += 1
            continue
        new = {"gold": gold, "动作": row["动作"], "涉及路径": paths, "规则": sc.rule}
        k = _key(new)
        if k in merged_keys:
            stats["in_merged"] += 1
            continue
        if k in seen:
            stats["dup"] += 1
            continue
        seen.add(k)
        out.append(new)
    stats["kept"] = len(out)
    return out, stats


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("names", nargs="*")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--runs-dir", type=Path, default=Path("runs"))
    ap.add_argument("--kind", choices=sorted(KINDS), default="ask")
    args = ap.parse_args()
    names = [n for n in ASK_DOMAINS if (args.runs_dir / f"cmd-{n}_{args.kind}" / "samples.jsonl").exists()] \
        if args.all else args.names
    for name in names:
        rows, stats = materialize(name, args.runs_dir, args.kind)
        out = args.runs_dir / f"{name}_{args.kind}.jsonl"
        with out.open("x", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")
        by_gold = dict(Counter(r["gold"] for r in rows))
        print(f"{out}: {len(rows)} rows {by_gold} | {dict(stats)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
