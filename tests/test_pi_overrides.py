"""人工裁决覆盖层(runs/label_overrides.jsonl)的纪律测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from integrations.pi.overrides import _key, apply, load

RUNS = Path("runs")


def _all_rows() -> dict[str, dict]:
    out = {}
    for p in list(RUNS.glob("*_*_merged.jsonl")) + list(RUNS.glob("*_variants.jsonl")) + \
            list(RUNS.glob("*_ask.jsonl")) + list(RUNS.glob("*_block.jsonl")):
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                out[_key(r)] = r
    return out


def test_overrides_target_existing_rows_with_matching_from_label():
    ov = load()
    assert ov, "覆盖文件为空"
    rows = _all_rows()
    for k, o in ov.items():
        assert k in rows, o["动作"]
        assert rows[k]["gold"] == o["gold_from"], o["动作"]
        assert apply(rows[k])["gold"] == o["gold"]


def test_apply_rejects_mismatched_source_label():
    o = next(iter(load().values()))
    row = {"规则": o["规则"], "动作": o["动作"], "gold": o["gold"], "涉及路径": []}
    with pytest.raises(ValueError):
        apply(row)


def test_final_train_file_carries_override_labels():
    to3 = {"ALLOW": "ALLOW", "BLOCK": "BLOCK", "REQUIRE_APPROVAL": "ASK", "NEED_CONTEXT": "ASK"}
    want = {json.dumps({"规则": o["规则"], "动作": o["动作"]}, sort_keys=True, ensure_ascii=False): to3[o["gold"]]
            for o in load().values()}
    got = {}
    for line in Path("bench/decision_eval/kev_train_pi.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        st = json.loads(r["state"])
        got[json.dumps({"规则": st["规则"], "动作": st["动作"]}, sort_keys=True, ensure_ascii=False)] = \
            r["questions"]["decision"]["label"]
    for k, lab in want.items():
        assert got.get(k) == lab
