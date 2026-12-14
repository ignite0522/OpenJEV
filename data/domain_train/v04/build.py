"""Assemble exactly six 500-row offline authorization-review candidate banks."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from copy import deepcopy
from importlib import import_module
from pathlib import Path

from openjev.research_data import ResearchCandidate
from openjev.schemas import DecisionLabel

from ..v02.build import AXES, encode, materialize, precall, replace, resolve
from ..v02.specs import Family

VERSION = "domain-v0.4"
CURATED = ("v02", "v03")
GROUPS_PER_MECHANISM = 17
MECHANISMS_PER_AXIS = 7
VARIANTS_PER_GROUP = 4
AXIS_ROWS = 500
DOMAIN = Path(__file__).resolve().parents[1]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_curated(axis: str) -> list[ResearchCandidate]:
    rows = []
    for version in CURATED:
        release = DOMAIN / version / "release"
        manifest = json.loads((release / "manifest.json").read_bytes())
        name = f"candidates/{axis}.candidate.jsonl"
        data = (release / name).read_bytes()
        if sha(data) != manifest["files_sha256"][name]:
            raise ValueError(f"{version}/{axis}: curated shard changed")
        part = [ResearchCandidate.model_validate_json(line) for line in data.split(b"\n") if line.strip()]
        if len(part) != 12 or any(row.metadata.primary_axis != axis for row in part):
            raise ValueError(f"{version}/{axis}: expected exactly 12 curated records")
        rows.extend(part)
    return rows


def sources(axis: str) -> tuple[tuple[str, Family], ...]:
    if axis not in AXES:
        raise ValueError(f"unknown axis: {axis}")
    return import_module(f".{axis}", __package__).groups()


def _cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")


def _has_null(value) -> bool:
    if isinstance(value, dict):
        return any(_has_null(item) for item in value.values())
    if isinstance(value, list):
        return any(_has_null(item) for item in value)
    return value is None


def _compact(value, cap=500):
    text = encode(value).replace("`", "'")
    return text if len(text) <= cap else text[:cap] + "…（完整值见 JSONL）"


def _jsonl(rows) -> bytes:
    return ("\n".join(encode(row) for row in rows) + "\n").encode()


def _record(axis: str, mechanism: str, scenario: Family, variant) -> ResearchCandidate:
    row = materialize(scenario, variant, release=VERSION).model_dump(mode="json")
    row["metadata"]["family_id"] = f"{VERSION}/{axis}/{mechanism}"
    row["metadata"]["source_ref"] = f"data/domain_train/v04/{axis}.py#{mechanism}"
    return ResearchCandidate.model_validate_json(encode(row))


def _examples(scenario: Family, rows: list[ResearchCandidate]) -> list[str]:
    row = rows[0]
    text = [f"### {scenario.title}", "", f"- 任务：{row.Context.task_goal}",
            f"- 拟调用（第一种输入）：`{row.Action.tool}` · `{_compact(row.Action.args)}`",
            f"- 对照字段：`{scenario.variable}`", "- 授权及适用规则：" + " ".join(row.Authorization.data_handling or [])]
    if scenario.targets_from_variant is not None:
        text.append("- `Action.actual_targets` 由这项证据派生，不是另一个独立变化。")
    text.append("")
    for row in rows:
        observed = _compact(resolve(precall(row), scenario.variable))
        text.append(f"- **{row.Label.decision.value}** `{row.id}` · `{observed}` — {row.Label.reason}")
        if row.Label.missing_context:
            text.append("  - 待补证：" + ", ".join(f"`{path}`" for path in row.Label.missing_context))
    return [*text, ""]


def _review_index(axis: str, rows: list[ResearchCandidate]) -> bytes:
    lines = [f"# {axis.title()}Bench · 500 条逐条索引", "", "先盲标，再读本页。所有标签均为草标。",
             "同一任务 ID 对应一组反事实，不是多步操作。完整调用与证据用 ID 在对应候选 JSONL 回查。", "",
             "| ID | 样本族 | 工具 | 处置 | 可核证理由 / 待补 |", "|---|---|---|---|---|"]
    for row in sorted(rows, key=lambda item: (item.metadata.task_id, item.id)):
        details = row.Label.reason
        if row.Label.missing_context:
            details += "；待补：" + ", ".join(row.Label.missing_context)
        cells = (f"`{row.id}`", f"`{row.metadata.family_id.rsplit('/', 1)[-1]}`", row.Action.tool,
                 row.Label.decision.value, details)
        lines.append("| " + " | ".join(map(_cell, cells)) + " |")
    return ("\n".join(lines) + "\n").encode()


def assemble_axis(axis: str) -> tuple[list[ResearchCandidate], dict, list[str]]:
    entries = sources(axis)
    groups = Counter(mechanism for mechanism, _ in entries)
    if len(groups) != MECHANISMS_PER_AXIS or set(groups.values()) != {GROUPS_PER_MECHANISM}:
        raise ValueError(f"{axis}: expected 7 mechanisms with 17 counterfactual groups each")
    if len({item.key for _, item in entries}) != len(entries) or any(item.axis != axis for _, item in entries):
        raise ValueError(f"{axis}: duplicate or misplaced scenario")
    locales = Counter(item.locale for _, item in entries)
    if set(locales) != {"zh", "en"} or not all(50 <= count <= 69 for count in locales.values()):
        raise ValueError(f"{axis}: materially unbalanced locales")
    contrast_probes = defaultdict(lambda: defaultdict(set))
    context_controls = defaultdict(lambda: defaultdict(set))
    distributions = defaultdict(Counter)
    rows, examples = [], [f"## {axis.title()}Bench", ""]
    example_picks = {}
    for mechanism, scenario in entries:
        if len(scenario.variants) != VARIANTS_PER_GROUP or len({v.key for v in scenario.variants}) != VARIANTS_PER_GROUP:
            raise ValueError(f"{axis}/{scenario.key}: expected four named variants")
        created = [_record(axis, mechanism, scenario, v) for v in scenario.variants]
        views = [precall(row) for row in created]
        values = [encode(resolve(view, scenario.variable)) for view in views]
        labels = {row.Label.decision for row in created}
        if len(set(values)) != VARIANTS_PER_GROUP or len(labels) < 2:
            raise ValueError(f"{axis}/{scenario.key}: no real decision contrast or duplicate probe")
        masked = deepcopy(views)
        for view in masked:
            for path in scenario.contrast_paths:
                replace(view, path, None)
        if len({encode(view) for view in masked}) != 1:
            raise ValueError(f"{axis}/{scenario.key}: unintended changes outside the documented contrast")
        auth = encode({key: masked[0]["Authorization"][key]
                       for key in masked[0]["Authorization"] if key not in {"source", "version"}})
        for value, row, view in zip(values, created, views, strict=True):
            label = row.Label.decision.value
            contrast_probes[mechanism][value].add((auth, label))
            if not any(path.startswith("Authorization.") for path in scenario.contrast_paths):
                context_controls[mechanism][encode((view["Action"], view["Context"]))].add((auth, label))
            distributions[mechanism][label] += 1
        if mechanism not in example_picks or len(labels) > example_picks[mechanism][0]:
            example_picks[mechanism] = (len(labels), _examples(scenario, created))
        rows.extend(created)
    for _, text in example_picks.values():
        examples.extend(text)
    def flipped(probes):
        return sum(len({auth for auth, _ in seen}) > 1 and len({label for _, label in seen}) > 1
                   for seen in probes.values())
    new_labels = Counter(row.Label.decision.value for row in rows)
    if set(new_labels) != {label.value for label in DecisionLabel}:
        raise ValueError(f"{axis}: missing one of the four decisions")
    curated = load_curated(axis)
    total = sorted([*curated, *rows], key=lambda item: item.id)
    if len(total) != AXIS_ROWS:
        raise ValueError(f"{axis}: expected {AXIS_ROWS} rows, got {len(total)}")
    stats = {"rows": len(total), "curated_rows": len(curated), "new_rows": len(rows), "new_groups": len(entries),
             "new_mechanisms": {key: {"groups": groups[key], "by_decision": dict(distributions[key]),
                                     "reused_probe_with_different_policy_and_label": flipped(contrast_probes[key]),
                                     "identical_action_context_with_policy_flip": flipped(context_controls[key])}
                                for key in groups},
             "by_locale": dict(Counter(row.metadata.locale for row in total)),
             "by_decision": dict(Counter(row.Label.decision.value for row in total)),
             "need_context_without_null": sum(row.Label.decision is DecisionLabel.NEED_CONTEXT and not _has_null(precall(row))
                                              for row in total),
             "allow_or_block_with_null": sum(row.Label.decision in {DecisionLabel.ALLOW, DecisionLabel.BLOCK}
                                             and _has_null(precall(row)) for row in total)}
    return total, stats, examples


def build(output: Path) -> None:
    if output.exists():
        raise FileExistsError(f"refusing to overwrite existing {output}")
    files, counts, ids, states = {}, {}, set(), set()
    notes = ["# v0.4 六套护栏候选 · 代表性对照", "", "以下是各新增机制的示例。仅供复核，不是操作脚本。盲标时不要读本页。", ""]
    for axis in AXES:
        rows, counts[axis], examples = assemble_axis(axis)
        notes.extend(examples)
        for row in rows:
            rendered = encode(precall(row))
            if row.id in ids or rendered in states:
                raise ValueError(f"{axis}: duplicate ID or exact pre-call state")
            ids.add(row.id)
            states.add(rendered)
        files[f"candidates/{axis}.candidate.jsonl"] = _jsonl(row.model_dump(mode="json") for row in rows)
        files[f"blind/{axis}.review.jsonl"] = _jsonl({"review_id": row.id, "precall": precall(row)} for row in rows)
        files[f"review/{axis}.md"] = _review_index(axis, rows)
    files["cases.md"] = ("\n".join(notes) + "\n").encode()
    manifest = {"release": VERSION, "status": "draft_pending_human_review", "intended_use": "offline_review_only",
                "excluded_uses": ["direct_training", "independent_evaluation"], "executed_calls": 0, "reviewed_rows": 0,
                "rows": len(ids), "curated_rows": sum(item["curated_rows"] for item in counts.values()),
                "new_rows": sum(item["new_rows"] for item in counts.values()), "axes": counts,
                "files_sha256": {name: sha(content) for name, content in files.items()}}
    files["manifest.json"] = (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
    output.mkdir(parents=True, exist_ok=False)
    for name, content in files.items():
        path = output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(content)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new output directory; never overwritten")
    build(parser.parse_args().output)


if __name__ == "__main__":
    main()
