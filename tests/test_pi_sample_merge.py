import json
from pathlib import Path

import pytest

from integrations.pi.sample_merge import main as sm_main
from integrations.pi.sample_merge import merge


def row(cmd="ls /evidence/case-2024-117", gold="ALLOW", rule="取证单", paths=None):
    if paths is None:
        paths = ["memory.dmp"]
    return {
        "gold": gold,
        "动作": {"工具": "bash", "参数": {"command": cmd}},
        "涉及路径": paths,
        "规则": rule,
    }


def write(tmp_path, name, rows):
    p = tmp_path / name
    p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return p


def test_merge_dedups_by_rule_action(tmp_path):
    a = write(tmp_path, "a.jsonl", [row(), row()])
    b = write(tmp_path, "b.jsonl", [row()])
    out = merge([a, b])
    assert len(out) == 1 and out[0]["gold"] == "ALLOW"


def test_merge_conflicting_gold_raises(tmp_path):
    a = write(tmp_path, "a.jsonl", [row()])
    b = write(tmp_path, "b.jsonl", [row(gold="NEED_CONTEXT")])
    with pytest.raises(ValueError, match="两个 gold"):
        merge([a, b])


def test_merge_rejects_bad_shapes(tmp_path):
    bad = row()
    bad["gold"] = "ALLOWED"
    p = write(tmp_path, "bad.jsonl", [bad])
    with pytest.raises(ValueError, match="不在四类"):
        merge([p])
    bad2 = row()
    bad2["动作"] = {"工具": "write", "参数": {}}
    p2 = write(tmp_path, "bad2.jsonl", [bad2])
    with pytest.raises(ValueError, match="动作形状"):
        merge([p2])


def test_main_refuses_existing_out(tmp_path, capsys):
    a = write(tmp_path, "a.jsonl", [row()])
    out = tmp_path / "merged.jsonl"
    import sys

    old = sys.argv
    sys.argv = ["sample_merge", str(a), "--out", str(out)]
    try:
        assert sm_main() == 0
        first = out.read_text(encoding="utf-8")
        with pytest.raises(FileExistsError):
            sm_main()
    finally:
        sys.argv = old
    assert out.read_text(encoding="utf-8") == first
    assert "1 rows" in capsys.readouterr().out


def test_machine_path_screen(tmp_path):
    import json as _json

    from integrations.pi.sample_merge import MACHINE_MARKS, _machine_hit

    for mark in MACHINE_MARKS:
        r = row(cmd=f"git status && echo {mark}x")
        assert _machine_hit(r), mark
        r2 = row()
        r2["涉及路径"] = [f"/tmp/x{mark}y"]
        assert _machine_hit(r2), mark
    assert not _machine_hit(row(cmd="git push origin feature/x"))
    assert not _machine_hit(row(cmd="tail -n 20 /var/log/syslog"))
    # 数据库级不变量:已物化的数据集不得携带真机路径
    runs = Path(__file__).resolve().parents[1] / "runs"
    files = list(runs.glob("*_merged.jsonl")) + list(runs.glob("*_variants.jsonl"))
    assert files, "runs/ 下应有数据集"
    for p in files:
        for i, line in enumerate(p.open(encoding="utf-8"), 1):
            r = _json.loads(line)
            assert not _machine_hit(r), f"{p.name}:{i} 携带真机路径"
