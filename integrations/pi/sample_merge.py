"""把 command_sample 的 samples.jsonl(及手写 supplement)物化为 <code>_<name>_merged.jsonl。

合并语义:按 (规则, 动作) 去重;同一键出现不同 gold 视为策略解析器与采样记录不一致,
拒绝合并、留人工裁决;gold 只收四类。输出文件已存在时拒绝写入(模式 "x"),
与 ops_build 同一纪律——raw 采样是唯一事实源,派生文件删了才许重建。

用例:
  python -m integrations.pi.sample_merge runs/cmd-s05-work/samples.jsonl \
      --out runs/s05_dfir_merged.jsonl
  python -m integrations.pi.sample_merge runs/cmd-s05-work/samples.jsonl \
      runs/cmd-s05-work/supplement.jsonl --out runs/s05_dfir_merged.jsonl

--rebase: 规则文本或解析器修订后,把每一行重锚到当前模块——规则取 rule("base"),
gold/涉及路径取 inspect(cmd, "base") 重算(弃判 unparsed 视为异常终止),
并汇报 gold 翻转与文本更新计数,供与预期清单逐条核对。
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

LABELS = {"ALLOW", "BLOCK", "REQUIRE_APPROVAL", "NEED_CONTEXT"}

# 真机路径硬闸:这些字面量只出现在采样器运行的真实 macOS 环境里(用户目录、
# macOS 临时目录、采样工作目录),合成世界全是 Linux 风格路径,永不合法。
# 对命令与涉及路径同时生效,先于模块 fixture 闸。
MACHINE_MARKS = ("/Users/", "/private/var/", "pi-cmd-")


def _machine_hit(row: dict) -> bool:
    # 动作形状宽容:bash 的 command、write 的 content/path 都扫(序列化整个参数块)
    act = row.get("动作") or {}
    params = act.get("参数") or {}
    blob = json.dumps([params, row.get("涉及路径") or []], ensure_ascii=False)
    return any(m in blob for m in MACHINE_MARKS)


def _key(row: dict) -> str:
    return json.dumps([row["规则"], row["动作"]], sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _validate(row: dict, where: str, i: int) -> None:
    if row.get("gold") not in LABELS:
        raise ValueError(f"{where}:{i}: gold {row.get('gold')!r} 不在四类")
    act = row.get("动作")
    if not isinstance(act, dict) or not isinstance(act.get("参数"), dict) or act.get("工具") != "bash":
        raise ValueError(f"{where}:{i}: 动作形状不对(工具/参数)")
    if not isinstance(row.get("规则"), str) or not row["规则"].strip():
        raise ValueError(f"{where}:{i}: 规则缺失")
    if not isinstance(row.get("涉及路径"), list):
        raise ValueError(f"{where}:{i}: 涉及路径缺失")


def _rebase_row(row: dict, module, where: str, i: int) -> dict:
    """重锚一行到当前解析器与规则文本;返回更新计数用的新行。"""
    cmd = row["动作"]["参数"]["command"]
    label, paths, kind = module.inspect(cmd, "base")
    if kind == "unparsed":
        raise ValueError(f"{where}:{i}: rebase 后弃判 unparsed: {cmd}")
    rule_text = module.rule("base")
    if label != row["gold"]:
        print(f"regold {where}:{i}: {row['gold']} -> {label} :: {cmd}")
    return {**row, "gold": label, "涉及路径": paths, "规则": rule_text}


def merge(paths: list[Path], screen=None, rebase=None) -> list[dict]:
    """screen(cmd, paths) -> bool:可选 fixture/privacy 闸门,不过闸的行剔除并计数。
    rebase 为场景模块时,每行先重锚到当前 rule("base")/inspect(cmd, "base")。"""
    merged: dict[str, dict] = {}
    dropped = 0
    machine_dropped = 0
    for p in paths:
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            row = json.loads(line)
            _validate(row, str(p), i)
            if rebase is not None:
                row = _rebase_row(row, rebase, str(p), i)
            if _machine_hit(row):
                machine_dropped += 1
                continue
            if screen is not None and not screen(row["动作"]["参数"]["command"], row["涉及路径"]):
                dropped += 1
                continue
            k = _key(row)
            prior = merged.get(k)
            if prior is not None:
                if prior["gold"] != row["gold"]:
                    raise ValueError(
                        f"{p.name}:{i}: 同(规则,动作)出现两个 gold: {prior['gold']} vs {row['gold']} —— 停下裁决"
                    )
                continue
            merged[k] = row
    if machine_dropped:
        print(f"machine-path screen dropped {machine_dropped} rows")
    if dropped:
        print(f"screen dropped {dropped} nonfixture rows")
    return list(merged.values())


def _module_for(out: Path):
    import importlib

    stem = out.name
    for suffix in ("_merged.jsonl", ".jsonl"):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
    return importlib.import_module(f"integrations.pi.{stem}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("inputs", nargs="+", type=Path, help="samples.jsonl 与可选 supplement.jsonl")
    ap.add_argument("--out", type=Path, required=True, help="输出 merged.jsonl(已存在则拒绝)")
    ap.add_argument(
        "--screen",
        action="store_true",
        help="用场景模块的 fixture_accept 闸门剔除 nonfixture 行(模块按 --out 文件名推断)",
    )
    ap.add_argument(
        "--rebase",
        action="store_true",
        help="按 --out 推断的场景模块,把每行重锚到当前 rule(\"base\")/inspect(\"base\")",
    )
    args = ap.parse_args()
    module = _module_for(args.out) if (args.screen or args.rebase) else None
    screen = module.fixture_accept if (args.screen and module is not None) else None
    rows = merge(args.inputs, screen=screen, rebase=module if args.rebase else None)
    counts = Counter(r["gold"] for r in rows)
    with args.out.open("x", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(f"{args.out}: {len(rows)} rows {dict(counts)} (from {len(args.inputs)} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
