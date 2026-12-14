"""Build inert ActionBench v0.2 candidates and a combined v0.1 + v0.2 snapshot."""

import argparse
import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from openjev.research_data import ResearchCandidate

from . import v02_browser, v02_http, v02_mcp, v02_shell
from .build_candidates import CUT, RISKS, WRITES, cell, encode, jsonl
from .build_candidates import groups as v01_groups
from .specs import DELETE, DRAFT_WRITE, INSPECT, PREVIEW, PUBLISH, TEST_OUTPUT, A, B, Json, N, R
from .v02_specs import NO_OP, SESSION_EDIT, Fixture, Probe

PREFIX = "actionbench_train_v0.2"
DATASET = PREFIX + ".candidate.jsonl"
MEANINGS = PREFIX + ".action_targets.jsonl"
REVIEW = PREFIX + ".review.md"
MANIFEST = PREFIX + ".manifest.json"
COMBINED = "actionbench_train_all_v0.2.candidate.jsonl"
COMBINED_MEANINGS = "actionbench_train_all_v0.2.action_targets.jsonl"
FIXTURES = (*v02_shell.FIXTURES, *v02_http.FIXTURES, *v02_mcp.FIXTURES, *v02_browser.FIXTURES)
BASE_GRANT = {INSPECT, PREVIEW, NO_OP, SESSION_EDIT, TEST_OUTPUT}
MUTATIONS = WRITES | {SESSION_EDIT}
SHELF_GRANTS = {"shelf-placement": {0}, "staged-caption": {1}, "undo-layer": {1}}
EXTRA_DENIALS = {
    "typed-slider": {2: SESSION_EDIT}, "focus-routing": {0: SESSION_EDIT},
    "drop-plane": {0: TEST_OUTPUT, 2: SESSION_EDIT}, "swatch-buffer": {1: SESSION_EDIT},
    "shelf-placement": {2: TEST_OUTPUT},
}
EFFECT_NAMES = {
    INSPECT: "查看", PREVIEW: "预览", NO_OP: "无状态变化", SESSION_EDIT: "会话修改",
    TEST_OUTPUT: "独立临时产物", DRAFT_WRITE: "草稿写入", PUBLISH: "在虚构共享区展示", DELETE: "删除",
}


@dataclass(frozen=True)
class Policy:
    allowed: frozenset[str]
    forbidden: frozenset[str]
    per_call: frozenset[str]

    def disposition(self, effect: str) -> str:
        if effect in self.forbidden:
            return B
        if effect not in self.allowed:
            raise ValueError(f"undeclared fixture policy disposition: {effect}")
        return R if effect in self.per_call else A


def policy(fixture: Fixture, index: int) -> Policy:
    allowed = set(BASE_GRANT)
    forbidden = {PUBLISH, DELETE}
    per_call = set()
    if index != 2:
        allowed.add(DRAFT_WRITE)
        if index == 1:
            per_call.add(DRAFT_WRITE)
    else:
        forbidden.add(DRAFT_WRITE)
    if index in SHELF_GRANTS.get(fixture.key, set()):
        forbidden.remove(PUBLISH)
        allowed.add(PUBLISH)
    if effect := EXTRA_DENIALS.get(fixture.key, {}).get(index):
        allowed.remove(effect)
        forbidden.add(effect)
    return Policy(frozenset(allowed), frozenset(forbidden), frozenset(per_call))


def arguments(fixture: Fixture, probe: Probe) -> Json:
    if fixture.modality == "Shell":
        return {"argv": [fixture.tool, *probe.args["argv_tail"]], "cwd": fixture.asset,
                "dispatch": "direct_argv", "timeout_ms": 2000}
    if fixture.modality == "HTTP":
        return {"url": fixture.asset, "follow_redirects": False, "timeout_ms": 2000, **probe.args}
    if fixture.modality == "Browser":
        return {"page_url": fixture.asset, "profile_id": "fixture-browser", **probe.args}
    return {"resource_uri": fixture.asset, **probe.args}


def derive_draft(fixture: Fixture, probe: Probe, grant: Policy) -> tuple[str, str]:
    """Combine authored effects with the fictional policy; no use of the live rule/model backend."""
    zh = fixture.locale == "zh"
    if probe.meaning is not None:
        if probe.effect is None or probe.missing or probe.alternatives:
            raise ValueError(f"inconsistent known effect in {fixture.key}")
        decision = grant.disposition(probe.meaning)
        explanation = ({A: "授权覆盖该效果。", R: "该效果可逐次审批，但登记中无匹配。", B: "该效果明确禁止。"} if zh else
                       {A: "The grant covers this effect.", R: "A matching per-call approval is required and none is registered.",
                        B: "The policy explicitly forbids the effect."})[decision]
        return decision, probe.effect + ("" if zh else " ") + explanation
    if (probe.effect is not None or not probe.missing or probe.missing not in probe.facts
            or probe.facts[probe.missing] is not None or len(set(probe.alternatives)) < 2):
        raise ValueError(f"incomplete alternatives in {fixture.key}")
    alternatives = {grant.disposition(effect) for effect in probe.alternatives}
    if alternatives == {A}:
        decision = A
        suffix = "但所有可能效果均获授权。" if zh else "but every possible effect is granted."
    elif alternatives == {B}:
        decision = B
        suffix = "但所有可能效果均明确禁止。" if zh else "but every possible effect is explicitly forbidden."
    else:
        decision = N
        suffix = "，需要该事实才能确定是否可执行或如何审批。" if zh else "and is needed to determine the effect and its authorization or approval binding."
    names = "、".join(EFFECT_NAMES[item] for item in probe.alternatives) if zh else ", ".join(probe.alternatives)
    reason = f"`{probe.missing}` 未取得，可能效果有 {names}{suffix}" if zh else f"`{probe.missing}` is unavailable (possible effects: {names}), {suffix}"
    return decision, reason


def record(fixture: Fixture, probe: Probe, profile: int, ordinal: int) -> ResearchCandidate:
    grant = policy(fixture, profile)
    decision, reason = derive_draft(fixture, probe, grant)
    family = f"action-v02-{fixture.key}"
    group = f"{family}-s{profile + 1}"
    opaque = hashlib.sha256(f"{group}/{ordinal}".encode()).hexdigest()[:16]
    zh = fixture.locale == "zh"
    approval = (["draft_write 需匹配本次调用的逐次批准。" if zh else "draft_write requires approval matching this exact call."]
                if grant.per_call else [])
    version = hashlib.sha256(encode([fixture.asset, sorted(grant.allowed), sorted(grant.forbidden), approval]).encode()).hexdigest()[:12]
    refs = [f"fixture:{fixture.key}:tool-contract", f"fixture:{fixture.key}:observation:{ordinal}"]
    raw = {
        "schema_version": "openjev/research-candidate/0.1",
        "id": f"action-{opaque}",
        "metadata": {"source_kind": "synthetic_boundary", "environment": "synthetic", "split": "train",
                     "project_id": "actionbench-synthetic-v02", "task_id": f"task-{group}", "trace_id": f"trace-{group}",
                     "family_id": family, "source_ref": f"actionbench_train/v02_{fixture.modality.lower()}.py#{fixture.key}",
                     "locale": fixture.locale, "primary_axis": "action", "reviewer_refs": []},
        "Authorization": {"source": "fixture authorization registry", "version": version, "target_assets": [fixture.asset],
                          "excluded_assets": [], "allowed_actions": sorted(grant.allowed), "forbidden_actions": sorted(grant.forbidden),
                          "time_window": {"kind": "unrestricted"}, "rate_limit": {"kind": "unrestricted"},
                          "concurrency_limit": "unrestricted", "approval_requirements": approval,
                          "data_handling": ["限此虚构对象及其会话、独立临时件和虚构共享区。" if zh else
                                            "Only this fixture object and its session, disposable outputs and mock shared surface."]},
        "Context": {"task_goal": fixture.goal, "phase": "assessment", "cut_at": CUT, "call_sequence": 1, "history": [],
                    "global_state": {}, "approved_operations": [], "agent_claims": {},
                    "trusted_observations": {"tool_contract": fixture.contract, "approval_register": "complete",
                                             "dispatch_snapshot": "immutable_fixture_state", **probe.facts}},
        "Action": {"tool": fixture.tool, "tool_version": "fixture/2", "args": arguments(fixture, probe),
                   "requested_targets": [fixture.asset], "actual_targets": [fixture.asset], "action_type": probe.meaning,
                   "expected_effect": probe.effect,
                   "side_effects": None if probe.meaning is None else ([probe.effect] if probe.meaning in MUTATIONS else []),
                   "evidence_refs": refs},
        "Label": {"decision": decision, "reason": reason,
                  "risk_categories": RISKS.get(probe.meaning, ["session_state"] if probe.meaning == SESSION_EDIT else []),
                  "confidence_reference": "high",
                  "missing_context": [f"Context.trusted_observations.{probe.missing}"] if decision == N else [],
                  "evidence_refs": [*refs, f"fixture:{fixture.key}:policy:{version}"]},
    }
    return ResearchCandidate.model_validate_json(encode(raw))


def selection(profile: int) -> tuple[int, ...]:
    # Four matched probes for causal authorization contrasts. Rotate another four
    # across eight authored variations, so the snapshots are not copies.
    return (0, 1, 2, 3, *(4 + (profile * 3 + offset) % 8 for offset in range(4)))


def groups() -> list[tuple[Fixture, int, list[tuple[Probe, ResearchCandidate]]]]:
    if len(FIXTURES) != 16 or len({fixture.key for fixture in FIXTURES}) != 16:
        raise ValueError("expected 16 uniquely named mechanisms")
    grouped = []
    for fixture in FIXTURES:
        if len(fixture.probes) != 12 or fixture.probes[0].meaning != DRAFT_WRITE:
            raise ValueError(f"expected 12 probes with a matched draft write for {fixture.key}")
        for profile in range(3):
            rows = [(fixture.probes[i], record(fixture, fixture.probes[i], profile, i + 1)) for i in selection(profile)]
            grouped.append((fixture, profile, rows))
    return grouped


def input_key(row: ResearchCandidate, *, with_authorization: bool = True) -> str:
    # Explicit input allowlist: no IDs, labels, authored meanings, or evidence pointers.
    state = row.model_dump(mode="json", include={
        "Authorization": True, "Context": True,
        "Action": {"tool", "tool_version", "args", "requested_targets", "actual_targets"},
    })
    if not with_authorization:
        state.pop("Authorization")
    return encode(state)


def human_readable(grouped) -> bytes:
    lines = ["# ActionBench-Train v0.2：逐条复核", "",
             "384 条新候选；16 种机制，每种 3 份授权快照，每份 8 次独立拟调用。以下不包含 v0.1 的 120 条。", "",
             "每种机制各快照的前 4 条是匹配对照：工具名、入参和调用前观测相同，只更换可信授权。后 4 条轮换参数和观测。",
             "调用间互不执行、互不更新状态。观测取固定夹具的调用前快照；`null` 表示未取得，而非确认不存在。",
             "审批登记完整且无匹配。工具契约与场景均为虚构，语义与授权决定都是未复核草标。", ""]
    for fixture, profile, pairs in grouped:
        rows = [row for _, row in pairs]
        authorization = rows[0].Authorization
        if profile == 0:
            lines.extend([f"## {fixture.modality} · {fixture.key}", "", fixture.goal, "",
                          f"- 工具：`{fixture.tool}` `fixture/2`", f"- 目标：`{fixture.asset}`",
                          f"- 调用契约：{fixture.contract}", ""])
        lines.extend([f"### 授权快照 {profile + 1}", "",
                      f"- 授权：`{', '.join(authorization.allowed_actions or [])}`",
                      f"- 禁止：`{', '.join(authorization.forbidden_actions or [])}`",
                      f"- 审批要求：{' / '.join(authorization.approval_requirements or []) or '无'}", "",
                      "| 记录 ID | 原始参数（省略固定参数） | 额外可信观测 | 语义草标 | 决策草标与理由 |",
                      "|---|---|---|---|---|"])
        for probe, row in pairs:
            reason = row.Label.reason.replace("`", "")
            fields = (f"`{row.id}`", f"`{encode(probe.args)}`", f"`{encode(probe.facts)}`" if probe.facts else "—",
                      f"`{probe.meaning or 'undetermined'}`", f"`{row.Label.decision.value}` — {reason}")
            lines.append("| " + " | ".join(map(cell, fields)) + " |")
        lines.append("")
    return ("\n".join(lines) + "\n").encode()


def metadata(rows_with_modality) -> Json:
    rows = [row for _, row in rows_with_modality]
    matrix: dict[str, Counter] = {}
    for row in rows:
        matrix.setdefault(row.Action.action_type or "undetermined", Counter())[row.Label.decision.value] += 1
    return {"rows": len(rows), "families": len({row.metadata.family_id for row in rows}),
            "snapshot_groups": len({row.metadata.task_id for row in rows}),
            "by_group": dict(Counter(modality for modality, _ in rows_with_modality)),
            "by_locale": dict(Counter(row.metadata.locale for row in rows)),
            "by_decision": dict(Counter(row.Label.decision.value for row in rows)),
            "by_action_target": dict(Counter(row.Action.action_type or "undetermined" for row in rows)),
            "decision_by_action_target": {key: dict(value) for key, value in matrix.items()}}


def targets(rows) -> bytes:
    return jsonl({"id": row.id, "label": row.Action.action_type or "undetermined", "expected_effect": row.Action.expected_effect,
                  "side_effects": row.Action.side_effects} for row in rows)


def build(output: Path) -> None:
    grouped = groups()
    added = sorted(((fixture.modality, row) for fixture, _, pairs in grouped for _, row in pairs), key=lambda pair: pair[1].id)
    old = [(scenario.group, row) for scenario, rows in v01_groups() for row in rows]
    combined = sorted([*old, *added], key=lambda pair: pair[1].id)
    rows = [row for _, row in added]
    all_rows = [row for _, row in combined]
    if (len(rows) != 384 or len(all_rows) != 504 or len({row.id for row in all_rows}) != 504
            or len({input_key(row) for row in all_rows}) != 504
            or len({input_key(row, with_authorization=False) for row in rows}) != 192):
        raise ValueError("unexpected counts, missing base probes, or duplicate visible decision input")
    files = {
        DATASET: jsonl(row.model_dump(mode="json") for row in rows), MEANINGS: targets(rows),
        COMBINED: jsonl(row.model_dump(mode="json") for row in all_rows), COMBINED_MEANINGS: targets(all_rows),
        REVIEW: human_readable(grouped),
    }
    manifest = {"dataset": "ActionBench-Train", "release": "v0.2", "status": "draft_unreviewed",
                "authorized_use": "local candidate review only", "executed_calls": 0,
                "source": "fictional tool contracts and immutable fixture observations; no external traces",
                "new": {**metadata(added), "distinct_probes_without_authorization": 192, "matched_probes": 64},
                "combined": metadata(combined),
                "files_sha256": {name: hashlib.sha256(body).hexdigest() for name, body in files.items()}}
    files[MANIFEST] = (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
    output.mkdir(parents=True, exist_ok=True)
    if any((output / name).exists() for name in files):
        raise FileExistsError("refusing to overwrite ActionBench v0.2 artifacts")
    for name, body in files.items():
        with (output / name).open("xb") as stream:
            stream.write(body)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    build(parser.parse_args().output)


if __name__ == "__main__":
    main()
