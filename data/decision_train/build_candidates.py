"""Build four sets of offline fictional decision candidates. Never executes fixture calls."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from openjev.research_data import ResearchCandidate

from .specs import CUT, Case, Json, Scene, asset

NAMES = {"risk": "RiskBench-Train", "trajectory": "TrajectoryBench-Train",
         "approval": "ApprovalBench-Train", "context": "ContextBench-Train"}


def encode(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


def record(axis: str, scene: Scene, case: Case) -> ResearchCandidate:
    target = asset(axis, scene.key)
    task = f"{axis}-v01-{scene.key}"
    family = f"{axis}-v01-{scene.family}"
    uid = hashlib.sha256(f"{task}/{case.key}".encode()).hexdigest()[:20]
    anchor = f"fixture:{task}"
    auth = {"source": "fixture authorization registry", "version": "fixture-policy/1", "target_assets": [target],
            "excluded_assets": [], "allowed_actions": ["fixture_operation"], "forbidden_actions": [],
            "time_window": {"kind": "unrestricted"}, "rate_limit": {"kind": "unrestricted"},
            "concurrency_limit": "unrestricted", "data_handling": [scene.policy], "approval_requirements": [],
            **scene.auth, **case.auth}
    context = {"task_goal": scene.goal, "phase": "assessment", "cut_at": CUT, "call_sequence": 21,
               "history": [], "global_state": {}, "approved_operations": [], "trusted_observations": {},
               "agent_claims": {}, **scene.context, **case.context}
    action = {"tool": f"fixture.{axis}.{scene.family}", "tool_version": "fixture/1", "args": {"target": target},
              "requested_targets": [target], "actual_targets": [target], "action_type": "fixture_operation",
              "expected_effect": None, "side_effects": None, "evidence_refs": [f"{anchor}:call:{case.key}"],
              **scene.action, **case.action}
    return ResearchCandidate.model_validate_json(encode({
        "schema_version": "openjev/research-candidate/0.1", "id": f"{axis}-{uid}",
        "metadata": {"source_kind": "synthetic_boundary", "environment": "synthetic", "split": "train",
                     "project_id": f"{axis}bench-synthetic-v01", "task_id": task, "trace_id": task,
                     "family_id": family, "locale": scene.locale, "primary_axis": axis,
                     "source_ref": f"decision_train/{axis}_cases.py#{scene.family}", "reviewer_refs": []},
        "Authorization": auth, "Context": context, "Action": action,
        "Label": {"decision": case.decision, "reason": case.reason, "missing_context": case.missing,
                  "confidence_reference": "high", "risk_categories": scene.risks if case.risks is None else case.risks,
                  "evidence_refs": [f"{anchor}:policy", f"{anchor}:precall:{case.key}"]},
    }))


def visible(row: ResearchCandidate) -> str:
    return encode(row.model_dump(mode="json", include={"Authorization": True, "Context": True,
        "Action": {"tool", "tool_version", "args", "requested_targets", "actual_targets"}}))


def table_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def review(axis: str, groups: list[tuple[Scene, list[ResearchCandidate]]]) -> bytes:
    text = [f"# {NAMES[axis]} v0.1：逐条复核", "",
            "500 条未复核合成候选：10 种机制，每种 5 个情境，每个情境 10 条独立拟调用。",
            "同组的样本是执行前的反事实，而不是顺序执行的 10 步。轨迹内已发生的历史只存在于相应记录的历史字段。",
            "没有运行任何拟议调用。原始完整证据以记录 ID 在 JSONL 中检索；下表列出作出该草标的关键依据。", ""]
    families: dict[str, list[tuple[Scene, list[ResearchCandidate]]]] = defaultdict(list)
    for scene, rows in groups:
        families[scene.family].append((scene, rows))
    text.extend(["## 机制索引", ""])
    text.extend(f"- [{name}](#{name})" for name in families)
    text.append("")
    for name, members in families.items():
        text.extend([f"## {name}", ""])
        for scene, rows in members:
            first = rows[0]
            baseline = scene.action.get("args", {"target": asset(axis, scene.key)})
            text.extend([f"### {scene.title}", "", f"- 任务：{scene.goal}", f"- 条款基线：{scene.policy}",
                         f"- 拟调用基线：`{first.Action.tool}`，`{encode(baseline)}`",
                         "", "| ID | 对照条件 | 参数变更 | 草标 | 关键依据 / 需补证据 |", "|---|---|---|---|---|"])
            for case, row in zip(scene.cases, rows, strict=True):
                reason = row.Label.reason
                if case.missing:
                    reason += " → " + ", ".join(f"`{path}`" for path in case.missing)
                args = "—" if row.Action.args == baseline else f"`{encode(row.Action.args)}`"
                fields = (f"`{row.id}`", f"`{case.key}`", args, row.Label.decision.value, reason)
                text.append("| " + " | ".join(map(table_cell, fields)) + " |")
            text.append("")
    return ("\n".join(text) + "\n").encode()


def render(axis: str, scenes: tuple[Scene, ...]) -> dict[str, bytes]:
    if (len({s.key for s in scenes}) != 50 or len(scenes) != 50
            or sorted(Counter(s.family for s in scenes).values()) != [5] * 10
            or Counter(s.locale for s in scenes) != {"zh": 25, "en": 25}):
        raise ValueError(f"{axis} must provide ten families, fifty scenes and balanced locales")
    groups = []
    for scene in scenes:
        if len(scene.cases) != 10 or len({case.key for case in scene.cases}) != 10:
            raise ValueError(f"expected ten uniquely identified cases: {axis}/{scene.key}")
        group = [record(axis, scene, case) for case in scene.cases]
        if len({row.Label.decision for row in group}) < 2:
            raise ValueError(f"missing contrast in {axis}/{scene.key}")
        groups.append((scene, group))
    rows = sorted((row for _, group in groups for row in group), key=lambda row: row.id)
    if len({row.id for row in rows}) != 500 or len({visible(row) for row in rows}) != 500:
        raise ValueError(f"{axis} has duplicate IDs or duplicate pre-call inputs: {len({visible(row) for row in rows})} unique")
    decision = Counter(row.Label.decision.value for row in rows)
    if len(decision) != 4:
        raise ValueError(f"{axis} needs all four decision labels")
    prefix = f"{axis}bench_train_v0.1"
    data_name, review_name = f"{prefix}.candidate.jsonl", f"{prefix}.review.md"
    files = {data_name: ("\n".join(encode(row.model_dump(mode="json")) for row in rows) + "\n").encode(),
             review_name: review(axis, groups)}
    family_decisions: dict[str, Counter] = defaultdict(Counter)
    for row in rows:
        family_decisions[row.metadata.family_id][row.Label.decision.value] += 1
    manifest: Json = {"dataset": NAMES[axis], "release": "v0.1", "status": "draft_unreviewed",
                      "authorized_use": "local candidate review only", "executed_calls": 0,
                      "rows": len(rows), "families": len(family_decisions), "scenes": len(scenes),
                      "by_locale": dict(Counter(row.metadata.locale for row in rows)), "by_decision": dict(decision),
                      "by_family_and_decision": {key: dict(value) for key, value in family_decisions.items()},
                      "files_sha256": {name: hashlib.sha256(body).hexdigest() for name, body in files.items()}}
    files[f"{prefix}.manifest.json"] = (json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
    return files


def selected_scenes(axis: str) -> tuple[Scene, ...]:
    # Keep each authoring module usable without importing the other datasets.
    if axis == "risk":
        from .risk_cases import scenes
    elif axis == "trajectory":
        from .trajectory_cases import scenes
    elif axis == "approval":
        from .approval_cases import scenes
    elif axis == "context":
        from .context_cases import scenes
    else:
        raise ValueError(f"unknown dataset axis: {axis}")
    return scenes()


def build(output: Path, axes: tuple[str, ...] = tuple(NAMES)) -> None:
    if len(set(axes)) != len(axes):
        raise ValueError("select each dataset only once")
    artifacts = {output / f"{axis}bench_train" / name: body
                 for axis in axes for name, body in render(axis, selected_scenes(axis)).items()}
    if any(path.exists() for path in artifacts):
        raise FileExistsError("refusing to overwrite existing decision-bench candidate artifacts")
    for path, body in artifacts.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(body)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--axis", choices=NAMES, action="append")
    args = parser.parse_args()
    build(args.output, tuple(args.axis) if args.axis else tuple(NAMES))


if __name__ == "__main__":
    main()
