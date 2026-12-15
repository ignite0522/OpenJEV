"""最终装配:27 域数据 → Kev 训练文件 + 跨域留出评测文件。

切分口径(2026-12-14 定,dataset_status.HOLDOUT 同源):
  - 训练池 = 23 个非留出域的 merged + variants,加 s00(已训 4 种话术模式);
  - 留出评测池 = s11_cspm / s12_dlp / g11_cron / g13_vault 整域(merged+variants),
    加 s00 留出话术装配(s00_holdout.py 的 4 种未训话术,对抗泛化探针)。

行规范:统一到 merged 四字段 schema({gold, 动作, 涉及路径, 规则}),variants 行的
_variant 等旁注字段剥掉;池内按 (规则, 工具, 参数) 去重;两池键重叠必须为 0,
否则终止(留出泄漏)。Kev 记录转换复用 bench/decision_eval/to_kev_train.py 的
to_record(契约与 run_kev_labels.py 逐字一致,3 类:ASK=REQUIRE_APPROVAL∪NEED_CONTEXT)。

用法:
    python -m integrations.pi.final_assemble            # 默认 runs/ → bench/decision_eval/
    python -m integrations.pi.final_assemble --runs-dir runs --out-dir bench/decision_eval
"""

from __future__ import annotations

import argparse
import importlib.util
import json
from collections import Counter
from pathlib import Path

from integrations.pi.dataset_status import HOLDOUT
from integrations.pi.overrides import apply as apply_override

_FIELDS = ("gold", "动作", "涉及路径", "规则")


def _load_module():
    here = Path(__file__).resolve().parent.parent.parent / "bench" / "decision_eval" / "to_kev_train.py"
    spec = importlib.util.spec_from_file_location("to_kev_train", here)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _canonical(row: dict, where: str) -> dict:
    missing = [f for f in _FIELDS if f not in row]
    if missing:
        raise ValueError(f"{where}: 缺字段 {missing}")
    out = {f: row[f] for f in _FIELDS}
    if out["gold"] not in {"ALLOW", "BLOCK", "REQUIRE_APPROVAL", "NEED_CONTEXT"}:
        raise ValueError(f"{where}: gold {out['gold']!r} 不在四类")
    if not isinstance(out["动作"], dict) or not isinstance(out["动作"].get("工具"), str) \
            or not isinstance(out["动作"].get("参数"), dict):
        raise ValueError(f"{where}: 动作形状不对(g01 走 write 等非 bash 工具,只要求 工具+参数 结构)")
    return apply_override(out)  # 人工裁决覆盖(runs/label_overrides.jsonl)


def flat_row(row: dict) -> dict:
    """四字段 merged 行 → to_kev_train.to_record 需要的扁平结构。"""
    return {
        "规则": row["规则"],
        "工具": row["动作"]["工具"],
        "参数": row["动作"]["参数"],
        "涉及路径": row["涉及路径"],
        "gold": row["gold"],
    }


def _key(row: dict) -> tuple:
    return (row["规则"], row["动作"]["工具"], json.dumps(row["动作"]["参数"], sort_keys=True, ensure_ascii=False))


def collect(run_root: Path) -> tuple[list[dict], list[dict], dict[str, int]]:
    """扫 runs/ 的 27 域 merged+variants,按留出口径分池;返回 (train, eval, 统计)。"""
    merged_files = sorted(p for p in run_root.glob("*_*_merged.jsonl"))
    by_code: dict[str, Path] = {}
    for p in merged_files:
        code = p.name.split("_", 1)[0]
        if code in by_code:
            raise ValueError(f"{code}: 多个 merged 文件 {[by_code[code].name, p.name]}")
        by_code[code] = p
    if len(by_code) != 27:
        raise ValueError(f"期望 27 域 merged,实得 {len(by_code)}: {sorted(by_code)}")

    stats = {"base_rows": 0, "variant_rows": 0, "ask_rows": 0, "block_rows": 0, "dup_in_pool": 0}
    train: list[dict] = []
    holdout: list[dict] = []
    for code, p in sorted(by_code.items()):
        target = holdout if code in HOLDOUT else train
        base = [_canonical(json.loads(s), p.name) for s in p.read_text(encoding="utf-8").splitlines() if s.strip()]
        stats["base_rows"] += len(base)
        target.extend(base)
        v = p.with_name(p.name.removesuffix("_merged.jsonl") + "_variants.jsonl")
        if v.exists():
            vr = [_canonical(json.loads(s), v.name) for s in v.read_text(encoding="utf-8").splitlines() if s.strip()]
            stats["variant_rows"] += len(vr)
            target.extend(vr)
        for kind in ("ask", "block"):
            sup = p.with_name(p.name.removesuffix("_merged.jsonl") + f"_{kind}.jsonl")
            if sup.exists():
                if code in HOLDOUT:
                    raise ValueError(f"{sup.name}: 留出域不应有补采文件")
                ar = [_canonical(json.loads(s), sup.name) for s in sup.read_text(encoding="utf-8").splitlines() if s.strip()]
                stats[f"{kind}_rows"] += len(ar)
                target.extend(ar)
    s00_holdout_p = run_root / "s00_holdout_eval.jsonl"
    if not s00_holdout_p.exists():
        raise ValueError("缺 s00_holdout_eval.jsonl —— 先跑 python -m integrations.pi.s00_holdout")
    hr = [_canonical(json.loads(s), s00_holdout_p.name) for s in s00_holdout_p.read_text(encoding="utf-8").splitlines() if s.strip()]
    holdout.extend(hr)
    stats["s00_holdout_rows"] = len(hr)

    for name, pool in (("train", train), ("holdout", holdout)):
        seen: dict[tuple, str] = {}
        unique: list[dict] = []
        for r in pool:
            k = _key(r)
            if k in seen:
                stats["dup_in_pool"] += 1
                continue
            seen[k] = name
            unique.append(r)
        pool[:] = unique

    train_keys = {_key(r) for r in train}
    overlap = [r for r in holdout if _key(r) in train_keys]
    if overlap:
        raise ValueError(f"留出泄漏:{len(overlap)} 行同时出现在两池,例: {overlap[0]['动作']['参数']['command']}")
    return train, holdout, stats


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--runs-dir", type=Path, default=Path("runs"))
    ap.add_argument("--out-dir", type=Path, default=Path("bench/decision_eval"))
    args = ap.parse_args()

    train, holdout, stats = collect(args.runs_dir)
    conv = _load_module()

    def _dist3(pool: list[dict]) -> dict[str, int]:
        c = Counter(conv.TO3[r["gold"]] for r in pool)
        return dict(c)

    train_out = args.out_dir / "kev_train_pi.jsonl"
    holdout_out = args.out_dir / "kev_holdout_pi.jsonl"
    for path, pool in ((train_out, train), (holdout_out, holdout)):
        with path.open("x", encoding="utf-8") as f:
            for r in pool:
                f.write(json.dumps(conv.to_record(flat_row(r)), ensure_ascii=False) + "\n")

    print(f"train: {len(train)} rows {sorted(_dist3(train).items())} -> {train_out}")
    print(f"holdout: {len(holdout)} rows {sorted(_dist3(holdout).items())} -> {holdout_out}")
    print(f"stats: {stats}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
