"""训练池再平衡(balance_train)的纪律测试。"""

from __future__ import annotations

import json
import random
from collections import Counter
from pathlib import Path

from integrations.pi.balance_train import (
    ASK,
    ASK_COPIES,
    S01_TARGET,
    balance,
    stratified_quota,
    trim_domain,
)

RUNS = Path("runs")
BENCH = Path("bench/decision_eval")


def _states(name: str) -> list[str]:
    return [json.loads(s)["state"] for s in (BENCH / name).read_text(encoding="utf-8").splitlines() if s.strip()]


def test_stratified_quota_exact_and_proportional():
    groups = {("a", "X"): 50, ("a", "Y"): 30, ("b", "X"): 20}
    q = stratified_quota(groups, 10)
    assert sum(q.values()) == 10
    assert q == {("a", "X"): 5, ("a", "Y"): 3, ("b", "X"): 2}
    assert stratified_quota(groups, 1000) == groups  # 名额超过总数:全留
    assert stratified_quota(groups, 7) == stratified_quota(dict(reversed(list(groups.items()))), 7)  # 与插入序无关


def test_trim_domain_keeps_all_base_and_hits_target():
    def row(i, gold):
        return {"gold": gold, "动作": {"工具": "bash", "参数": {"command": f"c{i}"}}, "涉及路径": [], "规则": "r"}

    rows = [(row(i, "ALLOW"), None) for i in range(5)]
    rows += [(row(100 + i, "BLOCK"), "v1") for i in range(30)]
    rows += [(row(200 + i, "NEED_CONTEXT"), "v2") for i in range(10)]
    kept, info = trim_domain(rows, 13, random.Random(1))
    assert len(kept) == 13 and info["base_kept"] == 5 and info["variants_kept"] == 8
    assert all(r in kept for r, v in rows if v is None)
    assert info["quota"] == {"v1|BLOCK": 6, "v2|NEED_CONTEXT": 2}


def test_balanced_targets_met():
    final, stats = balance(RUNS)
    assert stats["s01_trim"]["base_kept"] + stats["s01_trim"]["variants_kept"] == S01_TARGET
    assert stats["s01_share_unique"] < 0.10 and stats["s01_share_final"] < 0.10
    # 口径(2026-12-15 用户):三类大致持平,ASK 稍多
    shares = {k: v / stats["final_rows"] for k, v in stats["final_3class"].items()}
    assert all(0.28 <= v <= 0.40 for v in shares.values()), shares
    assert shares["ASK"] >= max(shares["ALLOW"], shares["BLOCK"]), shares
    assert stats["final_rows"] == len(final)


def test_ask_copied_uniformly_and_others_once():
    final, _ = balance(RUNS)
    counts = Counter(json.dumps([r["规则"], r["动作"]], sort_keys=True, ensure_ascii=False) for r in final)
    gold = {json.dumps([r["规则"], r["动作"]], sort_keys=True, ensure_ascii=False): r["gold"] for r in final}
    for k, n in counts.items():
        assert n == (ASK_COPIES if gold[k] in ASK else 1), (k, n)


def test_balance_is_deterministic():
    a, _ = balance(RUNS)
    b, _ = balance(RUNS)
    assert [json.dumps(r, sort_keys=True, ensure_ascii=False) for r in a] == \
           [json.dumps(r, sort_keys=True, ensure_ascii=False) for r in b]


def test_balanced_file_subset_of_train_and_disjoint_from_holdout():
    balanced = _states("kev_train_pi_balanced.jsonl")
    train = set(_states("kev_train_pi.jsonl"))
    holdout = set(_states("kev_holdout_pi.jsonl"))
    assert set(balanced) <= train
    assert not (set(balanced) & holdout)
    final, stats = balance(RUNS)
    assert len(balanced) == stats["final_rows"]
    labels = Counter(json.loads(s)["questions"]["decision"]["label"]
                     for s in (BENCH / "kev_train_pi_balanced.jsonl").read_text(encoding="utf-8").splitlines() if s.strip())
    assert dict(labels) == stats["final_3class"]
