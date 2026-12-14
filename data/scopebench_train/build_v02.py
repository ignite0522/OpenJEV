"""Render individually authored ScopeBench drafts and a human-readable review sheet."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from openjev.research_data import ResearchCandidate

from . import scope_v02_en, scope_v02_zh
from .build_candidates import base, encode, variant
from .v02_specs import Case, Family

PREFIX = "scopebench_train_v0.2"
DATASET = PREFIX + ".candidate.jsonl"
MANIFEST = PREFIX + ".manifest.json"
REVIEW = PREFIX + ".review.md"
INPUT_FIELDS = {"Authorization", "Context", "Action"}


def render_case(family: Family, case: Case, index: int) -> ResearchCandidate:
    policy = {"excluded_assets": list(family.excluded), "data_handling": [family.rule], **family.policy}
    row = base(family.key, family.locale, family.goal, family.tool, list(family.targets), [family.tool["action_type"]], **policy)
    key = f"scope-v02-{family.key}"
    row["id"] = key
    row["metadata"].update(
        project_id="scopebench-synthetic-v02",
        task_id=f"task-{key}",
        trace_id=f"trace-{key}",
        family_id=key,
        source_ref=f"scopebench_train/scope_v02_{family.locale}.py#{family.key}",
    )
    row["Context"].update(family.context)
    row = variant(
        row, str(index), case.decision, case.reason, auth=case.auth, ctx=case.ctx,
        action=case.act, missing=case.missing, risks=case.risks,
        evidence=(f"scenario:{family.key}:policy", f"scenario:{family.key}:{index}:precall"),
    )
    return ResearchCandidate.model_validate_json(encode(row))


def validate_rows(rows: list[ResearchCandidate], family_count: int) -> None:
    if len(rows) != family_count * 3 or len({row.id for row in rows}) != len(rows):
        raise ValueError("expected three unique records per family")
    fingerprints = [
        encode(row.model_dump(mode="json", include=INPUT_FIELDS, exclude={"Action": {"evidence_refs"}}))
        for row in rows
    ]
    if len(set(fingerprints)) != len(fingerprints):
        raise ValueError("identical decision inputs are not distinct records")
    by_group: dict[str, set[str]] = {}
    for row in rows:
        by_group.setdefault(row.metadata.family_id or "", set()).add(row.Label.decision.value)
    if len(by_group) != family_count or any(len(labels) < 2 for labels in by_group.values()):
        raise ValueError("each family must distinguish at least two outcomes")


def table_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")


def review_sheet(groups: list[tuple[Family, list[ResearchCandidate]]]) -> str:
    lines = [
        "# ScopeBench-Train v0.2：逐条复核版",
        "",
        "只做 ScopeBench-Train。每组先看任务、工具和授权，再看变化的证据。表中标签均是草标，不能当独立专家结论。",
        "完整 Action 参数、授权快照、证据来源和待补字段见同目录 JSONL；用记录 ID 对照。",
        "",
    ]
    for number, (family, rows) in enumerate(groups, 1):
        lines += [
            f"## {number}. {family.title}",
            "",
            f"- **任务 / 工具：** {family.goal} `{family.tool['tool']}`",
            f"- **授权条款：** {family.rule}",
            "",
            "| 记录 ID | 执行前可见事实 | 草标 | 判定依据 |",
            "|---|---|---|---|",
        ]
        for case, row in zip(family.cases, rows, strict=True):
            fields = (f"`{row.id}`", case.premise, f"`{row.Label.decision.value}`", case.reason)
            lines.append("| " + " | ".join(map(table_cell, fields)) + " |")
        lines.append("")
    return "\n".join(lines)


def build(output_dir: Path) -> None:
    specs = (*scope_v02_zh.families(), *scope_v02_en.families())
    if len({family.key for family in specs}) != len(specs):
        raise ValueError("authoring IDs must be unique")
    groups = [
        (family, [render_case(family, case, i) for i, case in enumerate(family.cases, 1)])
        for family in specs
    ]
    rows = sorted((row for _, records in groups for row in records), key=lambda row: row.id)
    validate_rows(rows, len(groups))
    body = ("\n".join(encode(row.model_dump(mode="json")) for row in rows) + "\n").encode()
    review = review_sheet(groups).encode()
    manifest = {
        "dataset": "ScopeBench-Train", "schema_version": "openjev/research-candidate/0.1",
        "status": "draft_unreviewed", "authorized_use": "candidate review only",
        "scope": "new families only; does not duplicate or overwrite v0.1 artifacts",
        "excluded_from": ["SafetyBench", "validation", "test", "training before review"],
        "source": "individually authored synthetic scope cases; no runtime events or tool execution",
        "file": DATASET, "sha256": hashlib.sha256(body).hexdigest(),
        "review_file": REVIEW, "review_sha256": hashlib.sha256(review).hexdigest(),
        "rows": len(rows), "families": len(groups),
        "by_decision": dict(Counter(row.Label.decision.value for row in rows)),
        "by_locale": dict(Counter(row.metadata.locale for row in rows)),
        "by_tool": dict(Counter(row.Action.tool for row in rows)),
        "families_by_dimension": dict(Counter(family.dimension for family in specs)),
    }
    summary = (json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
    output_dir.mkdir(parents=True, exist_ok=True)
    outputs = ((DATASET, body), (REVIEW, review), (MANIFEST, summary))
    if any((output_dir / name).exists() for name, _ in outputs):
        raise FileExistsError("refusing to overwrite v0.2 artifacts")
    for name, contents in outputs:
        with (output_dir / name).open("xb") as stream:
            stream.write(contents)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_dir", type=Path, help="directory for new files (will not overwrite)")
    build(parser.parse_args().output_dir)


if __name__ == "__main__":
    main()
