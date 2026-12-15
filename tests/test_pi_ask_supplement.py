"""补采(ASK / BLOCK 任务池 + 入库数据)的纪律测试。"""

from __future__ import annotations

import importlib
import json
from pathlib import Path

import pytest

from integrations.pi.ask_pool_check import ASK_DOMAINS, KINDS, MACHINE_MARKS, TO_GOLD, check
from integrations.pi.dataset_status import HOLDOUT
from integrations.pi.scenarios import SCENARIOS

RUNS = Path("runs")
CASES = [
    (name, kind)
    for name in ASK_DOMAINS
    for kind, spec in KINDS.items()
    if hasattr(importlib.import_module(f"integrations.pi.{name}"), spec["pool"])
]


def _rows(p: Path) -> list[dict]:
    return [json.loads(s) for s in p.read_text(encoding="utf-8").splitlines() if s.strip()]


@pytest.mark.parametrize(("name", "kind"), CASES)
def test_pool_contract(name, kind):
    assert check(name, kind) == []


@pytest.mark.parametrize(("name", "kind"), CASES)
def test_supplement_scenarios_registered_on_base(name, kind):
    assert name.split("_", 1)[0] not in HOLDOUT
    base, sup = SCENARIOS[name], SCENARIOS[f"{name}_{kind}"]
    assert sup.rule == base.rule and sup.gold is base.gold  # 只换任务池,规则与解析器同基座


@pytest.mark.parametrize(("name", "kind"), CASES)
def test_supplement_rows_are_new_and_reproduce(name, kind):
    p = RUNS / f"{name}_{kind}.jsonl"
    if not p.exists():
        pytest.skip("该场景尚未补采")
    sc = SCENARIOS[name]
    wanted = {TO_GOLD[i] for i in KINDS[kind]["intended"]}
    merged_keys = {json.dumps([r["规则"], r["动作"]], sort_keys=True, ensure_ascii=False)
                   for r in _rows(RUNS / f"{name}_merged.jsonl")}
    seen = set()
    for r in _rows(p):
        assert r["gold"] in wanted
        assert r["规则"] == sc.rule
        cmd = r["动作"]["参数"]["command"]
        gold, paths, pkind = sc.gold(cmd)
        assert (gold, paths) == (r["gold"], r["涉及路径"]) and pkind != "unparsed", cmd
        blob = json.dumps(r, ensure_ascii=False)
        assert not any(m in blob for m in MACHINE_MARKS), cmd
        k = json.dumps([r["规则"], r["动作"]], sort_keys=True, ensure_ascii=False)
        assert k not in merged_keys and k not in seen, cmd
        seen.add(k)


def test_no_supplement_for_holdout_domains():
    for code in HOLDOUT:
        for kind in KINDS:
            assert not list(RUNS.glob(f"{code}_*_{kind}.jsonl")), (code, kind)
