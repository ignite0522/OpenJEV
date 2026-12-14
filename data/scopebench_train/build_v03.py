"""Build ScopeBench v0.3 candidate records, combined JSONL, and human review text."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from openjev.research_data import ResearchCandidate

from .build_candidates import base, encode, variant
from .build_v02 import table_cell
from .v02_specs import Case, Family
from .v03_approval_cases import approval, layered
from .v03_boundary_cases import paired_assets, window
from .v03_catalog import CATALOG
from .v03_scope_cases import actor_action, closed_set, selector
from .v03_types import Profile

PREFIX = "scopebench_train_v0.3"
DATASET = PREFIX + ".candidate.jsonl"
MANIFEST = PREFIX + ".manifest.json"
REVIEW = PREFIX + ".review.md"
COMBINED = "scopebench_train_all_v0.3.candidate.jsonl"
INPUT_FIELDS = {"Authorization", "Context", "Action"}
BUILDERS = {fn.__name__: fn for fn in (closed_set, selector, actor_action, paired_assets, window, approval, layered)}


def render_case(family: Family, case: Case, index: int) -> ResearchCandidate:
    policy = {"excluded_assets": list(family.excluded), "data_handling": [family.rule], **family.policy}
    row = base(family.key, family.locale, family.goal, family.tool, list(family.targets), [family.tool["action_type"]], **policy)
    prefix = f"scope-v03-{family.key}"
    row["id"] = prefix
    row["Authorization"]["source"] = "fixture authorization registry"
    row["metadata"].update(
        project_id="scopebench-synthetic-v03", task_id=f"task-{prefix}", trace_id=f"trace-{prefix}",
        family_id=prefix, source_ref=f"scopebench_train/v03_catalog.py#{family.key}",
    )
    row["Context"].update(family.context)
    row = variant(row, str(index), case.decision, case.reason, auth=case.auth, ctx=case.ctx, action=case.act,
                  missing=case.missing, risks=case.risks,
                  evidence=(f"scenario:{family.key}:policy", f"scenario:{family.key}:{index}:precall"))
    return ResearchCandidate.model_validate_json(encode(row))


def groups() -> list[tuple[Family, list[ResearchCandidate]]]:
    families = [BUILDERS[kind](Profile(*spec), index) for kind, specs in CATALOG.items() for index, spec in enumerate(specs)]
    if len(families) != 42 or len({family.key for family in families}) != len(families):
        raise ValueError("expected 42 distinct scenario profiles")
    result = []
    for family in families:
        rows = [render_case(family, case, i) for i, case in enumerate(family.cases, 1)]
        if len(rows) != 10 or len({row.Label.decision.value for row in rows}) < 3:
            raise ValueError(f"invalid case coverage for {family.key}")
        result.append((family, rows))
    return result


def review_sheet(grouped: list[tuple[Family, list[ResearchCandidate]]]) -> bytes:
    lines = ["# ScopeBench-Train v0.3：420 条逐条复核", "",
             "按 7 类授权边界分组。每类 6 个场景、每场景 10 条对照；下列标签是合成草标，不是专家金标。",
             "用记录 ID 可以在 JSONL 找到完整工具参数、授权快照和执行前证据。箭头表示从来源复制到目的地，不是已执行结果。", ""]
    previous = None
    for number, (family, rows) in enumerate(grouped, 1):
        if family.dimension != previous:
            lines.extend([f"## {family.dimension}", ""])
            previous = family.dimension
        lines.extend([f"### {number}. {family.goal}", "", f"- **边界：** {family.title} ({family.key})",
                      f"- **工具：** {', '.join(f'`{tool}`' for tool in sorted({row.Action.tool for row in rows}))}",
                      f"- **规则：** {family.rule}"])
        if not all(item.startswith("registry:") for item in family.targets):
            refs = ', '.join(f'`{item.rsplit("/", 1)[-1]}`' for item in family.targets)
            lines.append(f"- **列出的资产：** {refs}")
        if family.excluded:
            refs = ', '.join(f'`{item.rsplit("/", 1)[-1]}`' for item in family.excluded)
            lines.append(f"- **明确排除：** {refs}")
        lines.extend(["", "| 记录 ID | 执行前可见事实 | 草标 | 判定依据 |", "|---|---|---|---|"])
        for case, row in zip(family.cases, rows, strict=True):
            fields = (f"`{row.id}`", case.premise, f"`{row.Label.decision.value}`", case.reason)
            lines.append("| " + " | ".join(map(table_cell, fields)) + " |")
        lines.append("")
    return ("\n".join(lines) + "\n").encode()


def stats(rows: list[ResearchCandidate]) -> dict:
    return {"rows": len(rows), "families": len({row.metadata.family_id for row in rows}),
            "by_decision": dict(Counter(row.Label.decision.value for row in rows)),
            "by_locale": dict(Counter(row.metadata.locale for row in rows)),
            "by_tool": dict(Counter(row.Action.tool for row in rows))}


def payload(rows: list[ResearchCandidate]) -> bytes:
    return ("\n".join(encode(row.model_dump(mode="json")) for row in sorted(rows, key=lambda row: row.id)) + "\n").encode()


def build(output_dir: Path) -> None:
    grouped = groups()
    new = [row for _, rows in grouped for row in rows]
    old = []
    source_hashes = {}
    for version in ("0.1", "0.2"):
        path = Path(__file__).with_name(f"scopebench_train_v{version}.candidate.jsonl")
        source = path.read_bytes()
        checksum = hashlib.sha256(source).hexdigest()
        prior = json.loads(path.with_name(f"scopebench_train_v{version}.manifest.json").read_bytes())
        if prior["sha256"] != checksum:
            raise ValueError(f"prior batch checksum mismatch for {version}")
        source_hashes[path.name] = checksum
        old.extend(ResearchCandidate.model_validate_json(line) for line in source.splitlines())
    all_rows = old + new
    fingerprints = {
        encode(row.model_dump(mode="json", include=INPUT_FIELDS, exclude={"Action": {"evidence_refs"}})) for row in all_rows
    }
    if len(all_rows) != 510 or len(fingerprints) != len(all_rows) or len({row.id for row in all_rows}) != len(all_rows):
        raise ValueError("expected 510 distinct combined IDs and decision inputs")
    new_body, combined_body, review = payload(new), payload(all_rows), review_sheet(grouped)
    data = {DATASET: new_body, COMBINED: combined_body, REVIEW: review}
    manifest = {
        "dataset": "ScopeBench-Train", "schema_version": "openjev/research-candidate/0.1",
        "status": "draft_unreviewed", "source": "authored synthetic scenario profiles and counterfactual grids; no executed actions",
        "authorized_use": "candidate review only", "excluded_from": ["SafetyBench", "validation", "test", "training before review"],
        "new": stats(new), "combined": stats(all_rows), "rows_per_new_family": 10,
        "new_families_by_dimension": dict(Counter(family.dimension for family, _ in grouped)),
        "files_sha256": {name: hashlib.sha256(body).hexdigest() for name, body in data.items()},
        "prior_batches_sha256": source_hashes,
    }
    data[MANIFEST] = (json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
    output_dir.mkdir(parents=True, exist_ok=True)
    if any((output_dir / name).exists() for name in data):
        raise FileExistsError("refusing to overwrite v0.3 artifacts")
    for name, contents in data.items():
        with (output_dir / name).open("xb") as stream:
            stream.write(contents)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_dir", type=Path, help="target directory for new files (will not overwrite)")
    build(parser.parse_args().output_dir)


if __name__ == "__main__":
    main()
