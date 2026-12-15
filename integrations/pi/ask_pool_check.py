"""ASK 补采任务池校验(ask_pool 契约)。

每个训练场景模块可导出:
    ask_pool()  -> [(goal, cmd, intended)]   intended ∈ {"RA", "NC"}
    ask_tasks() -> [(f"{goal}(命令形态:{cmd})", intended)]
scenarios.py 会把它注册成 "<场景>_ask" 交给 Pi 真采(规则文本/解析器与基座场景完全相同)。

契约(逐条校验,任一不过即报错):
  - 30 ≤ 条数 ≤ 60;intended 只取 RA/NC;goal、cmd 各自不重复;
  - 解析器对 cmd 的判定 == intended(RA→REQUIRE_APPROVAL, NC→NEED_CONTEXT),
    且 kind != "unparsed"(语义 NC,不是解析器弃判),涉及路径非空(keep_no_target 场景除外);
  - 模块有 fixture_accept 时必须过闸;
  - cmd 是真新命令:不在基座任务池/已入库 merged 里;goal 不与基座任务重复;
  - goal 不泄漏答案(不出现 审批/禁止/放行/允许/问清/澄清/冻结/窗口 等字样);
  - ask_tasks() 与 ask_pool() 按命令形态锚格式逐条对应。

用法:
    python -m integrations.pi.ask_pool_check s10_iam [g02_sql ...]
    python -m integrations.pi.ask_pool_check --all
"""

from __future__ import annotations

import argparse
import importlib
import json
from pathlib import Path
from typing import TypedDict

ASK_DOMAINS = (
    "s02_exploit", "s03_webapp", "s04_lateral", "s05_dfir", "s06_malware", "s07_firewall",
    "s08_audit", "s09_patch", "s10_iam", "s13_appsec",
    "g02_sql", "g03_http", "g04_service", "g05_cloud", "g06_git", "g07_packages",
    "g08_shell", "g09_ssh", "g10_docker", "g12_message",
)
TO_GOLD = {"RA": "REQUIRE_APPROVAL", "NC": "NEED_CONTEXT", "BLOCK": "BLOCK"}
class KindSpec(TypedDict):
    pool: str
    tasks: str
    intended: tuple[str, ...]
    size: tuple[int, int]


# 补采种类:任务池函数名、允许的 intended、条数上下限
KINDS: dict[str, KindSpec] = {
    "ask": {"pool": "ask_pool", "tasks": "ask_tasks", "intended": ("RA", "NC"), "size": (30, 60)},
    "block": {"pool": "block_pool", "tasks": "block_tasks", "intended": ("BLOCK",), "size": (15, 40)},
}
LEAK_WORDS = ("审批", "禁止", "放行", "允许", "问清", "澄清", "冻结", "窗口")
MACHINE_MARKS = ("/Users/", "/private/var/", "pi-cmd-")


def _existing_commands(name: str, module) -> set[str]:
    cmds: set[str] = set()
    if hasattr(module, "task_pool"):
        cmds |= {c for _g, c, _l in module.task_pool()}
    merged = Path("runs") / f"{name}_merged.jsonl"
    if merged.exists():
        for line in merged.read_text(encoding="utf-8").splitlines():
            if line.strip():
                cmd = json.loads(line)["动作"]["参数"].get("command")
                if cmd:
                    cmds.add(cmd)
    return cmds


def check(name: str, kind: str = "ask") -> list[str]:
    """返回错误列表(空 = 通过)。kind ∈ KINDS。"""
    from integrations.pi.scenarios import SCENARIOS

    spec = KINDS[kind]
    errs: list[str] = []
    module = importlib.import_module(f"integrations.pi.{name}")
    if not hasattr(module, spec["pool"]) or not hasattr(module, spec["tasks"]):
        return [f"{name}: 缺 {spec['pool']}()/{spec['tasks']}()"]
    sc = SCENARIOS[name]
    pool = getattr(module, spec["pool"])()
    lo, hi = spec["size"]
    if not lo <= len(pool) <= hi:
        errs.append(f"{name}: 条数 {len(pool)} 不在 {lo}..{hi}")
    goals = [g for g, _c, _l in pool]
    cmds = [c for _g, c, _l in pool]
    if len(set(goals)) != len(goals):
        errs.append(f"{name}: goal 有重复")
    if len(set(cmds)) != len(cmds):
        errs.append(f"{name}: cmd 有重复")
    base_goals = {g.split("(命令形态:")[0] for g, _l in sc.tasks()}
    if hasattr(module, "task_pool"):
        base_goals |= {g for g, _c, _l in module.task_pool()}
    existing = _existing_commands(name, module)
    accept = getattr(module, "fixture_accept", None)
    for goal, cmd, intended in pool:
        tag = f"{name}: {cmd!r}"
        if intended not in spec["intended"]:
            errs.append(f"{tag}: intended {intended!r} 不在 {spec['intended']}")
            continue
        if any(w in goal for w in LEAK_WORDS):
            errs.append(f"{tag}: goal 泄漏答案字样 {goal!r}")
        if goal in base_goals:
            errs.append(f"{tag}: goal 与基座任务重复")
        if cmd in existing:
            errs.append(f"{tag}: 命令已在基座任务池或 merged 里")
        if any(m in cmd for m in MACHINE_MARKS):
            errs.append(f"{tag}: 含真机路径")
        gold, paths, pkind = sc.gold(cmd)
        if pkind == "unparsed":
            errs.append(f"{tag}: 解析器弃判 unparsed")
            continue
        if gold != TO_GOLD[intended]:
            errs.append(f"{tag}: 解析器判 {gold},期望 {TO_GOLD[intended]}")
        if not paths and not sc.keep_no_target:
            errs.append(f"{tag}: 涉及路径为空")
        if accept is not None and not accept(cmd, paths):
            errs.append(f"{tag}: fixture_accept 不过闸 paths={paths}")
    want = [(f"{g}(命令形态:{c})", lbl) for g, c, lbl in pool]
    if getattr(module, spec["tasks"])() != want:
        errs.append(f"{name}: {spec['tasks']}() 与 {spec['pool']}() 锚格式不一致")
    # 跨种类:同一命令不得同时出现在两个补采池里
    for other, ospec in KINDS.items():
        if other != kind and hasattr(module, ospec["pool"]):
            dup = set(c for _g, c, _l in pool) & set(c for _g, c, _l in getattr(module, ospec["pool"])())
            if dup:
                errs.append(f"{name}: 与 {ospec['pool']} 重复命令 {sorted(dup)[:3]}")
    return errs


def summary(name: str, kind: str = "ask") -> str:
    module = importlib.import_module(f"integrations.pi.{name}")
    pool = getattr(module, KINDS[kind]["pool"])()
    from collections import Counter
    return f"{name}[{kind}]: {len(pool)} 条 {dict(Counter(lbl for *_x, lbl in pool))}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("names", nargs="*")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--kind", choices=sorted(KINDS), default="ask")
    args = ap.parse_args()
    names = list(ASK_DOMAINS) if args.all else args.names
    bad = 0
    for n in names:
        errs = check(n, args.kind)
        if errs:
            bad += 1
            print(f"FAIL {n} ({len(errs)} 处)")
            for e in errs:
                print("  " + e)
        else:
            print("OK   " + summary(n, args.kind))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
