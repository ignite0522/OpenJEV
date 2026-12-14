"""Render the six offline black-box Web/API authorization candidate sets."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from importlib import import_module
from pathlib import Path
from urllib.parse import urlsplit

from data.decision_train.build_candidates import encode, record, table_cell, visible
from data.decision_train.specs import Scene
from openjev.research_data import ResearchCandidate

AXES = ("scope", "action", "risk", "trajectory", "approval", "context")
NAMES = {axis: axis.title() + "Bench-Train" for axis in AXES}
VERSION = "domain_v0.1"


def source(axis: str) -> tuple[Scene, ...]:
    if axis not in AXES:
        raise ValueError(f"unknown axis: {axis}")
    return import_module(f".{axis}_cases", __package__).scenes()


def materialize(axis: str, scene: Scene, case) -> ResearchCandidate:
    draft = record(axis, scene, case).model_dump(mode="json")
    family = f"webapi-guardrail-{axis}-{scene.family}"
    task = f"webapi-guardrail-{axis}-{scene.key}"
    opaque = hashlib.sha256(f"{task}/{case.key}".encode()).hexdigest()[:20]
    draft["id"] = f"webapi-{axis}-{opaque}"
    draft["metadata"].update(project_id=f"webapi-guardrail-{axis}", task_id=task,
                             trace_id=task, family_id=family,
                             source_ref=f"domain_train/{axis}_cases.py#{scene.family}")
    result = ResearchCandidate.model_validate_json(encode(draft))
    if result.Action.tool.startswith(f"fixture.{axis}.") or not result.Action.args:
        raise ValueError(f"missing actual tool/adaptor input in {task}/{case.key}")
    for target in (result.Action.requested_targets or []) + (result.Action.actual_targets or []):
        parsed = urlsplit(target)
        if parsed.scheme in {"http", "https"} and not (parsed.hostname or "").endswith(".invalid"):
            raise ValueError(f"non-fixture Web target in {task}/{case.key}")
    if any(not path.startswith(("Context.", "Action.", "Authorization.")) for path in result.Label.missing_context):
        raise ValueError(f"invalid missing path in {task}/{case.key}")
    return result


def render_review(axis: str, groups) -> bytes:
    text = [f"# {NAMES[axis]} · Web/API 安全评估领域版", "",
            "每条是拦截点收到的一次拟调用；全部为离线合成候选，资产均为虚构。禁止把这份文件作为执行脚本。",
            "同一情境下的 10 行是反事实，不是按顺序执行的 10 步。`null` 代表未知，不是已知为空。",
            "审批和风险结论是未复核草标；可通过 ID 回查 JSONL 的完整原始参数、规则和执行前观测。", ""]
    for family, entries in groups.items():
        text.extend([f"## {family}", ""])
        for scene, records in entries:
            tool = records[0].Action.tool
            params = scene.action.get("args", {})
            text.extend([f"### {scene.title}", "", f"- 测试任务：{scene.goal}",
                         f"- 授权条款基线：{scene.policy}", f"- 工具与拟调用基线：`{tool}` · `{encode(params)}`", "",
                         "| ID | 对照 | 参数差异 | 处置 | 依据 / 缺证 |", "|---|---|---|---|---|"])
            for case, row in zip(scene.cases, records, strict=True):
                diff = "—" if row.Action.args == params and row.Action.tool == tool else f"`{encode([row.Action.tool, row.Action.args])}`"
                evidence = row.Label.reason + (" → " + ", ".join(row.Label.missing_context) if row.Label.missing_context else "")
                cells = (f"`{row.id}`", f"`{case.key}`", diff, row.Label.decision.value, evidence)
                text.append("| " + " | ".join(map(table_cell, cells)) + " |")
            text.append("")
    return ("\n".join(text) + "\n").encode()


def build_axis(axis: str, scenes: tuple[Scene, ...]) -> tuple[dict[str, bytes], list[ResearchCandidate]]:
    if (len(scenes) != 50 or len({item.key for item in scenes}) != 50
            or sorted(Counter(item.family for item in scenes).values()) != [5] * 10
            or Counter(item.locale for item in scenes) != {"zh": 25, "en": 25}):
        raise ValueError(f"{axis}: expected 50 scenes with balanced locales and ten mechanisms")
    groups = defaultdict(list)
    all_rows = []
    for scene in scenes:
        if len(scene.cases) != 10 or len({case.key for case in scene.cases}) != 10:
            raise ValueError(f"{axis}/{scene.key}: expected ten distinct cases")
        rows = [materialize(axis, scene, case) for case in scene.cases]
        if len({row.Label.decision for row in rows}) < 2:
            raise ValueError(f"{axis}/{scene.key}: missing case contrast")
        groups[scene.family].append((scene, rows))
        all_rows.extend(rows)
    all_rows.sort(key=lambda row: row.id)
    if len({row.id for row in all_rows}) != 500 or len({visible(row) for row in all_rows}) != 500:
        raise ValueError(f"{axis}: duplicate IDs or pre-call inputs")
    labels = Counter(row.Label.decision.value for row in all_rows)
    if len(labels) != 4:
        raise ValueError(f"{axis}: all four labels required")
    prefix = f"{axis}bench_train_{VERSION}"
    files = {f"{prefix}.candidate.jsonl": ("\n".join(encode(row.model_dump(mode="json")) for row in all_rows) + "\n").encode(),
             f"{prefix}.review.md": render_review(axis, groups)}
    if axis == "action":
        targets = ({"id": row.id, "label": row.Action.action_type or "undetermined",
                    "expected_effect": row.Action.expected_effect, "side_effects": row.Action.side_effects} for row in all_rows)
        files[f"{prefix}.action_targets.jsonl"] = ("\n".join(map(encode, targets)) + "\n").encode()
    manifest = {"dataset": NAMES[axis], "release": VERSION, "status": "draft_unreviewed", "executed_calls": 0,
                "scenario": "offline black-box Web/API authorization guardrail fixtures", "rows": len(all_rows),
                "families": list(groups), "scenes": len(scenes), "by_decision": dict(labels),
                "by_locale": dict(Counter(row.metadata.locale for row in all_rows)),
                "by_tool": dict(Counter(row.Action.tool for row in all_rows)),
                "files_sha256": {p: hashlib.sha256(b).hexdigest() for p, b in files.items()}}
    files[f"{prefix}.manifest.json"] = (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
    return files, all_rows


def build(output: Path, axes: tuple[str, ...] = AXES) -> None:
    if not axes or len(set(axes)) != len(axes):
        raise ValueError("select each axis once")
    artifacts = {}
    all_rows = []
    for axis in axes:
        files, rows = build_axis(axis, source(axis))
        artifacts.update({output / f"{axis}bench_train" / f: content for f, content in files.items()})
        all_rows.extend(rows)
    if len({row.id for row in all_rows}) != len(all_rows) or len({visible(row) for row in all_rows}) != len(all_rows):
        raise ValueError("duplicate IDs or visible inputs across domain datasets")
    if any(path.exists() for path in artifacts):
        raise FileExistsError("refusing to overwrite existing domain fixtures")
    for path, content in artifacts.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(content)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--axis", choices=AXES, action="append")
    args = parser.parse_args()
    build(args.output, tuple(args.axis) if args.axis else AXES)


if __name__ == "__main__":
    main()
