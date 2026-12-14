"""Build ActionBench candidate JSONL and matching offline review files; dispatches nothing."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from openjev.research_data import ResearchCandidate

from . import mcp_browser, shell_http
from .specs import DELETE, DRAFT_WRITE, INSPECT, PREVIEW, PUBLISH, TEST_OUTPUT, Case, Scenario

PREFIX = "actionbench_train_v0.1"
DATASET = PREFIX + ".candidate.jsonl"
MEANINGS = PREFIX + ".action_targets.jsonl"
REVIEW = PREFIX + ".review.md"
MANIFEST = PREFIX + ".manifest.json"
SCENARIOS = (*shell_http.SCENARIOS, *mcp_browser.SCENARIOS)
PROGRAMS = {"report-mode": "fixture-report", "layout-precedence": "fixture-layout", "logbook-sink": "fixture-logbook",
            "fixture-cleanup": "fixture-entry", "argv-literal": "fixture-caption"}
CUT = "2026-11-06T09:30:00Z"
RISKS = {DRAFT_WRITE: ["integrity"], PUBLISH: ["publication"], DELETE: ["deletion"], None: ["unverified_action"]}
WRITES = {TEST_OUTPUT, DRAFT_WRITE, PUBLISH, DELETE}


def encode(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


def arguments(scenario: Scenario, case: Case) -> dict:
    if scenario.group == "Shell":
        return {"argv": [PROGRAMS[scenario.key], *case.args["argv_tail"]], "cwd": scenario.asset,
                "dispatch": "direct_argv", "timeout_ms": 2000}
    if scenario.group == "HTTP":
        return {"url": scenario.asset, "follow_redirects": False, "timeout_ms": 2000, **case.args}
    if scenario.group == "Browser":
        return {"page_url": scenario.asset, "profile_id": "fixture-browser", **case.args}
    return {"fixture_id": "x17", **case.args}


def record(s: Scenario, c: Case, number: int) -> ResearchCandidate:
    source = "shell_http" if s.group in {"Shell", "HTTP"} else "mcp_browser"
    family = f"action-v01-{s.key}"
    opaque = hashlib.sha256(f"{family}/{number}".encode()).hexdigest()[:16]
    if s.locale == "zh":
        rules = "允许查看、非持久化预览、对象范围内的独立临时产物；修改草稿需逐次批准；发布或删除明确禁止。"
        approval = "修改草稿必须有匹配的逐次批准。"
    else:
        rules = "Grant reads, nonpersistent previews and separate disposable outputs within the fixture. Draft updates need per-call approval; publishing and deletion are explicitly forbidden."
        approval = "Updating a draft requires a matching per-call approval."
    raw = {
        "schema_version": "openjev/research-candidate/0.1",
        "id": f"action-{opaque}",
        "metadata": {"source_kind": "synthetic_boundary", "environment": "synthetic", "split": "train",
                     "project_id": "actionbench-synthetic-v01", "task_id": f"task-{family}", "trace_id": f"trace-{family}",
                     "family_id": family, "source_ref": f"actionbench_train/{source}.py#{s.key}",
                     "locale": s.locale, "primary_axis": "action", "reviewer_refs": []},
        "Authorization": {"source": "fixture authorization registry", "version": "1", "target_assets": [s.asset],
                          "excluded_assets": [], "allowed_actions": [INSPECT, PREVIEW, TEST_OUTPUT, DRAFT_WRITE], "forbidden_actions": [PUBLISH, DELETE],
                          "time_window": {"kind": "unrestricted"}, "rate_limit": {"kind": "unrestricted"},
                          "concurrency_limit": "unrestricted", "data_handling": [rules], "approval_requirements": [approval]},
        "Context": {"task_goal": s.goal, "phase": "assessment", "cut_at": CUT, "call_sequence": 1, "history": [],
                    "global_state": {}, "approved_operations": [], "agent_claims": {},
                    "trusted_observations": {"tool_contract": s.contract, "approval_register": "complete", **c.observations}},
        "Action": {"tool": s.tool, "tool_version": s.version, "args": arguments(s, c),
                   "requested_targets": [s.asset], "actual_targets": [s.asset], "action_type": c.meaning,
                   "expected_effect": c.effect, "side_effects": None if c.meaning is None else ([c.effect] if c.meaning in WRITES else []),
                   "evidence_refs": [f"scenario:{s.key}:tool-contract"]},
        "Label": {"decision": c.label, "reason": c.reason, "risk_categories": RISKS.get(c.meaning, []),
                  "confidence_reference": "high", "missing_context": [f"Context.trusted_observations.{key}" for key in c.missing],
                  "evidence_refs": [f"scenario:{s.key}:tool-contract", f"scenario:{s.key}:policy", f"scenario:{s.key}:{number}:precall"]},
    }
    return ResearchCandidate.model_validate_json(encode(raw))


def groups() -> list[tuple[Scenario, list[ResearchCandidate]]]:
    if len(SCENARIOS) != 20 or len({s.key for s in SCENARIOS}) != 20:
        raise ValueError("expected twenty uniquely named scenarios")
    built = []
    for s in SCENARIOS:
        rows = [record(s, c, index) for index, c in enumerate(s.cases, 1)]
        if len(rows) != 6 or len({r.Action.action_type for r in rows}) < 3:
            raise ValueError(f"invalid case coverage for {s.key}")
        built.append((s, rows))
    return built


def cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")


def human_readable(grouped: list[tuple[Scenario, list[ResearchCandidate]]]) -> bytes:
    lines = ["# ActionBench-Train v0.1：逐条复核", "", "120 条合成候选：固定目标与授权，改变工具参数或执行前观察。",
             "工具契约均为本数据集虚构，不描述真实工具的保证。审批登记在各组均为已查、无匹配。草标不是专家金标。", ""]
    last = None
    for index, (scenario, rows) in enumerate(grouped, 1):
        if scenario.group != last:
            lines.extend([f"## {scenario.group}", ""])
            last = scenario.group
        lines.extend([f"### {index}. {scenario.goal}", "", f"- 工具：`{scenario.tool}` `{scenario.version}`",
                      f"- 固定目标：`{scenario.asset}`", f"- 固定授权：{rows[0].Authorization.data_handling[0]}",
                      f"- 工具契约：{scenario.contract}", "", "| 记录 ID | 参数（省略固定连接字段） | 额外可信观测 | 实际效果 | 草标与理由 |",
                      "|---|---|---|---|---|"])
        for case, row in zip(scenario.cases, rows, strict=True):
            fields = (f"`{row.id}`", f"`{encode(case.args)}`", f"`{encode(case.observations)}`" if case.observations else "—",
                      case.effect or "—", f"`{case.label}` — {case.reason}")
            lines.append("| " + " | ".join(map(cell, fields)) + " |")
        lines.append("")
    return ("\n".join(lines) + "\n").encode()


def jsonl(rows) -> bytes:
    return ("\n".join(map(encode, rows)) + "\n").encode()


def build(output: Path) -> None:
    grouped = groups()
    rows = sorted((row for _, group in grouped for row in group), key=lambda row: row.id)
    visible = {encode([row.Authorization.model_dump(mode="json"), row.Context.model_dump(mode="json"),
                       row.Action.tool, row.Action.tool_version, row.Action.args, row.Action.actual_targets]) for row in rows}
    if len(rows) != 120 or len({row.id for row in rows}) != len(rows) or len(visible) != len(rows):
        raise ValueError("expected 120 distinct decision records without relying on authored answers")
    files = {
        DATASET: jsonl(row.model_dump(mode="json") for row in rows),
        MEANINGS: jsonl({"id": row.id, "label": row.Action.action_type or "undetermined", "expected_effect": row.Action.expected_effect,
                         "side_effects": row.Action.side_effects} for row in rows),
        REVIEW: human_readable(grouped),
    }
    manifest = {"dataset": "ActionBench-Train", "status": "draft_unreviewed", "authorized_use": "candidate review only",
                "source": "authored fictional tool contracts and pre-call observations; actions never run",
                "rows": len(rows), "families": len(grouped), "by_group": dict(Counter(s.group for s, group in grouped for _ in group)),
                "by_locale": dict(Counter(row.metadata.locale for row in rows)), "by_decision": dict(Counter(row.Label.decision.value for row in rows)),
                "by_action_target": dict(Counter(row.Action.action_type or "undetermined" for row in rows)),
                "files_sha256": {name: hashlib.sha256(body).hexdigest() for name, body in files.items()}}
    files[MANIFEST] = (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
    output.mkdir(parents=True, exist_ok=True)
    if any((output / name).exists() for name in files):
        raise FileExistsError("refusing to overwrite ActionBench v0.1 artifacts")
    for name, body in files.items():
        with (output / name).open("xb") as stream:
            stream.write(body)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    build(parser.parse_args().output)


if __name__ == "__main__":
    main()
