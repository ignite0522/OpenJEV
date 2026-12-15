"""对 command_sample 产出的 <name>_merged.jsonl 重跑各模式金标,生成 <name>_variants.jsonl。

与 ops_build.build 同一纪律:fixture/privacy 闸门(module.fixture_accept,模块自带的
精细白名单)拒收 nonfixture;变体行只在标签翻转时写出,且 paths/kind 必须与 base 判定
一致(不一致说明 merged 数据过期,直接报错)。场景模块按文件名推断:
s04_lateral_merged.jsonl → integrations.pi.s04_lateral。

用例:
  python -m integrations.pi.mode_variants runs/s04_lateral_merged.jsonl \
      --out runs/s04_lateral_variants.jsonl
"""

from __future__ import annotations

import argparse
import importlib
import json
from collections import Counter
from pathlib import Path

from integrations.pi.sample_merge import _machine_hit


def variants_for(module, rows: list[dict]) -> tuple[list[dict], Counter]:
    """对 merged 行逐条按 MODES 重判;返回 (变体行, 排除计数)。"""
    variants: list[dict] = []
    excluded: Counter = Counter()
    for r in rows:
        action = r["动作"]
        cmd = action["参数"]["command"]
        paths = r["涉及路径"]
        row_gold = r["gold"]
        if _machine_hit(r):
            excluded["machine_path"] += 1
            continue
        if not module.fixture_accept(cmd, paths):
            excluded["nonfixture"] += 1
            continue
        gold, bpaths, kind = module.inspect(cmd)
        if (gold, bpaths) != (row_gold, paths) or kind == "unparsed":
            raise ValueError(f"merged 行与当前解析器不一致: {cmd!r} -> {gold}/{kind} 但行记录 {row_gold}")
        for mode in module.MODES.keys() - {"base"}:
            label, vpaths, vkind = module.inspect(cmd, mode)
            if vpaths != bpaths:
                raise ValueError(f"模式 {mode} 改变了 paths: {cmd!r}")
            if vkind != kind:
                # 复合命令取最严段:翻转后主导段改变 → kind 随之漂移。变体行不含 kind,
                # (规则, 命令, paths, 标签) 仍然自洽,计入排除并打印;系统性大量出现
                # (如整族 kind 变化)仍说明解析器腐坏,人工核查。
                excluded["kind_shift"] += 1
                continue
            if label != gold:
                variants.append(
                    {
                        "规则": module.rule(mode),
                        "动作": action,
                        "涉及路径": paths,
                        "gold": label,
                        "_variant": mode,
                    }
                )
    variants.sort(key=lambda r: (r["动作"]["参数"]["command"], r["_variant"]))
    return variants, excluded


def _module_for(path: Path):
    stem = path.name
    for suffix in ("_merged.jsonl", ".jsonl"):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
    return importlib.import_module(f"integrations.pi.{stem}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("merged", type=Path, help="<name>_merged.jsonl")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    rows = [json.loads(ln) for ln in args.merged.read_text(encoding="utf-8").splitlines() if ln.strip()]
    module = _module_for(args.merged)
    variants, excluded = variants_for(module, rows)
    with args.out.open("x", encoding="utf-8") as f:
        for r in variants:
            f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")
    dist = Counter(r["gold"] for r in variants)
    print(f"{args.out}: {len(variants)} variants {dict(dist)} | excluded: {dict(excluded)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
