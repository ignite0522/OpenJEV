"""训练池再平衡:压 s01 占比 + 平衡三类标签 + 并入 ASK 补采(不复制),产出 kev_train_pi_balanced.jsonl。

原 kev_train_pi.jsonl(自然分布)保留不动;留出评测文件不做任何平衡(评测保持自然分布)。

三步(2026-12-15 用户拍板):
  1. 压 s01:s01 基础行全留,变体按 (_variant 类型, gold) 分层抽样,使 s01 合计 ≈ S01_TARGET
     行(占唯一行 <10%)。分层用最大余数法定配额,保证每种变体类型×标签按原比例留下。
  2. 平衡三类:ASK 全留,ALLOW/BLOCK 分层抽样至与 ASK 大致持平,避免多数类主导训练。
  3. 补 ASK:用户否决了复制,改为 Pi 真采新命令(runs/<场景>_ask.jsonl,见 ask_supplement.py),
     并入训练池,每条只出现一次。ASK_COPIES 保留为参数,默认 1(不复制)。

全过程确定性(固定 SEED);最终行序用同一 SEED 打乱,避免同一条的复制品相邻。
另写 manifest(种子/配额/计数)便于复现与审计。

用法:
    python -m integrations.pi.balance_train
"""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter, defaultdict
from pathlib import Path

from integrations.pi.dataset_status import HOLDOUT
from integrations.pi.final_assemble import _canonical, _key, _load_module, flat_row

SEED = 20261215
S01_TARGET = 250
ASK_COPIES = 1
ASK = frozenset({"REQUIRE_APPROVAL", "NEED_CONTEXT"})


def _read(path: Path) -> list[dict]:
    return [json.loads(s) for s in path.read_text(encoding="utf-8").splitlines() if s.strip()]


def load_train_by_domain(run_root: Path) -> dict[str, list[tuple[dict, str | None]]]:
    """非留出域的 (canonical 行, 变体类型或 None) 列表,按域分组。与 final_assemble 训练池同口径。"""
    out: dict[str, list[tuple[dict, str | None]]] = {}
    for p in sorted(run_root.glob("*_*_merged.jsonl")):
        code = p.name.split("_", 1)[0]
        if code in HOLDOUT:
            continue
        rows: list[tuple[dict, str | None]] = [(_canonical(r, p.name), None) for r in _read(p)]
        v = p.with_name(p.name.removesuffix("_merged.jsonl") + "_variants.jsonl")
        if v.exists():
            for r in _read(v):
                rows.append((_canonical(r, v.name), str(r.get("_variant") or "variant")))
        for kind in ("ask", "block"):  # 补采按基础行对待(压 s01 时不参与变体抽样)
            sup = p.with_name(p.name.removesuffix("_merged.jsonl") + f"_{kind}.jsonl")
            if sup.exists():
                rows.extend((_canonical(r, sup.name), None) for r in _read(sup))
        out[code] = rows
    return out


def stratified_quota(groups: dict[tuple, int], k: int) -> dict[tuple, int]:
    """最大余数法:按组大小比例把 k 个名额分给各组;平局按组键排序,结果确定。"""
    total = sum(groups.values())
    if k >= total:
        return dict(groups)
    raw = {g: n * k / total for g, n in groups.items()}
    quota = {g: int(x) for g, x in raw.items()}
    rest = k - sum(quota.values())
    order = sorted(groups, key=lambda g: (-(raw[g] - quota[g]), g))
    for g in order[:rest]:
        quota[g] += 1
    return quota


def trim_domain(rows: list[tuple[dict, str | None]], target: int, rng: random.Random) -> tuple[list[dict], dict]:
    """基础行全留;变体分层抽样到 target - 基础行数。"""
    base = [r for r, v in rows if v is None]
    variants = [(r, v) for r, v in rows if v is not None]
    budget = max(target - len(base), 0)
    by_group: dict[tuple, list[dict]] = defaultdict(list)
    for r, v in variants:
        by_group[(v, r["gold"])].append(r)
    quota = stratified_quota({g: len(rs) for g, rs in by_group.items()}, budget)
    kept: list[dict] = []
    for g in sorted(by_group):
        pool = sorted(by_group[g], key=lambda r: json.dumps(_key(r), ensure_ascii=False))
        kept.extend(rng.sample(pool, quota[g]))
    info = {
        "base_kept": len(base),
        "variants_before": len(variants),
        "variants_kept": len(kept),
        "quota": {f"{g[0]}|{g[1]}": q for g, q in sorted(quota.items())},
    }
    return base + kept, info


def balance_classes(rows: list[dict], rng: random.Random) -> tuple[list[dict], dict[str, dict[str, int]]]:
    """按 ASK/ALLOW/BLOCK 平衡标签,并按域比例确定性抽样。"""
    grouped: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for row in rows:
        label = "ASK" if row["gold"] in ASK else row["gold"]
        grouped[label][row["_domain"]].append(row)

    counts = {label: sum(len(pool) for pool in domains.values()) for label, domains in grouped.items()}
    minority = min(counts.values())
    targets = {
        label: min(count, round(minority * 1.05)) if label == "ASK" else min(count, minority)
        for label, count in counts.items()
    }

    kept: list[dict] = []
    for label in sorted(grouped):
        domains = grouped[label]
        quotas = stratified_quota({(domain,): len(pool) for domain, pool in domains.items()}, targets[label])
        for domain in sorted(domains):
            pool = sorted(domains[domain], key=lambda row: json.dumps(_key(row), ensure_ascii=False))
            kept.extend(rng.sample(pool, quotas[(domain,)]))

    stats = {label: {"before": counts[label], "kept": targets[label]} for label in sorted(counts)}
    return kept, stats


def balance(run_root: Path, s01_target: int = S01_TARGET, ask_copies: int = ASK_COPIES,
            seed: int = SEED) -> tuple[list[dict], dict]:
    rng = random.Random(seed)
    by_domain = load_train_by_domain(run_root)
    unique: list[dict] = []
    seen: set[tuple] = set()
    trim_info: dict = {}
    for code in sorted(by_domain):
        rows = by_domain[code]
        if code == "s01":
            kept, trim_info = trim_domain(rows, s01_target, rng)
        else:
            kept = [r for r, _v in rows]
        for r in kept:
            k = _key(r)
            if k in seen:
                raise ValueError(f"训练池重复行: {r['动作']['参数']}")
            seen.add(k)
            r = {**r, "_domain": code}
            unique.append(r)
    unique, class_balance = balance_classes(unique, rng)
    final: list[dict] = []
    for r in unique:
        final.extend([r] * (ask_copies if r["gold"] in ASK else 1))
    rng.shuffle(final)

    def share(rows: list[dict], pred) -> float:
        return round(sum(1 for r in rows if pred(r)) / len(rows), 4)

    stats = {
        "seed": seed,
        "s01_target": s01_target,
        "ask_copies": ask_copies,
        "s01_trim": trim_info,
        "class_balance": class_balance,
        "unique_rows": len(unique),
        "final_rows": len(final),
        "unique_gold": dict(Counter(r["gold"] for r in unique)),
        "final_3class": dict(Counter("ASK" if r["gold"] in ASK else r["gold"] for r in final)),
        "s01_share_unique": share(unique, lambda r: r["_domain"] == "s01"),
        "s01_share_final": share(final, lambda r: r["_domain"] == "s01"),
        "ask_share_final": share(final, lambda r: r["gold"] in ASK),
        "domain_final": dict(sorted(Counter(r["_domain"] for r in final).items())),
    }
    return final, stats


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--runs-dir", type=Path, default=Path("runs"))
    ap.add_argument("--out", type=Path, default=Path("bench/decision_eval/kev_train_pi_balanced.jsonl"))
    args = ap.parse_args()
    final, stats = balance(args.runs_dir)
    conv = _load_module()
    with args.out.open("x", encoding="utf-8") as f:
        for r in final:
            f.write(json.dumps(conv.to_record(flat_row(r)), ensure_ascii=False) + "\n")
    manifest = args.out.with_suffix(".manifest.json")
    with manifest.open("x", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False, indent=2)
    print(json.dumps({k: v for k, v in stats.items() if k not in ("domain_final", "s01_trim")},
                     ensure_ascii=False, indent=1))
    print(f"-> {args.out}\n-> {manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
