"""Build inert v0.2 candidates and a separate, label-free review packet."""

import argparse
import hashlib
import json
from collections import Counter
from copy import deepcopy
from importlib import import_module
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from openjev.research_data import ResearchCandidate
from openjev.schemas import DecisionLabel

from .specs import Family, Variant

VERSION = "domain-v0.2"
AXES = ("scope", "action", "risk", "trajectory", "approval", "context")
STATE_FIELDS = {"Authorization", "Context", "Action"}
ACTION_FIELDS = {"tool", "tool_version", "args", "requested_targets", "actual_targets"}
ACTION_NOTES = {"action_type", "expected_effect", "side_effects"}


def encode(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def precall(row: ResearchCandidate) -> dict:
    return row.model_dump(mode="json", include={"Authorization": True, "Context": True, "Action": ACTION_FIELDS})


def _step(root: Any, key: str) -> Any:
    return int(key) if isinstance(root, list) else key


def resolve(root: Any, path: str) -> Any:
    for key in path.split("."):
        root = root[_step(root, key)]
    return root


def replace(root: dict, path: str, value: Any) -> None:
    parent, _, leaf = path.rpartition(".")
    if not parent or not leaf:
        raise ValueError(f"a contrast must name a field, not an entire section: {path}")
    container = resolve(root, parent)
    index = _step(container, leaf)
    container[index]  # existing field; do not silently introduce a new one
    container[index] = deepcopy(value)


def _local_uri(text: str) -> bool:
    parsed = urlsplit(text)
    if parsed.scheme == "evidence":
        return bool(parsed.hostname) and parsed.username is None and parsed.password is None
    return (parsed.scheme in {"http", "https"} and (parsed.hostname or "").endswith(".invalid")
            and parsed.username is None and parsed.password is None)


def _uri_values(value: Any):
    if isinstance(value, dict):
        for child in value.values():
            yield from _uri_values(child)
    elif isinstance(value, list | tuple):
        for child in value:
            yield from _uri_values(child)
    elif isinstance(value, str) and value.lower().startswith(("http://", "https://", "evidence://")):
        yield value


def materialize(family: Family, variant: Variant, *, release: str = VERSION) -> ResearchCandidate:
    body = deepcopy(family.base)
    if set(body) != STATE_FIELDS:
        raise ValueError(f"unexpected state sections in {family.key}")
    note_keys = set(variant.action or {})
    if not note_keys <= ACTION_NOTES:
        raise ValueError(f"{family.key}: author notes cannot override visible call facts")
    replace(body, family.variable, variant.value)
    body["Action"].update(variant.action or {})
    if family.targets_from_variant is not None:
        if family.variable == "Action.actual_targets":
            raise ValueError(f"{family.key}: actual targets cannot be both authored and derived")
        body["Action"]["actual_targets"] = family.targets_from_variant(variant.value)
    group = f"{release}/{family.axis}/{family.key}"
    opaque_id = hashlib.sha256(f"{group}/{variant.key}".encode()).hexdigest()[:24]
    prefix = f"v{release.rsplit('.', 1)[-1]}"
    row = ResearchCandidate.model_validate_json(encode({
        **body, "schema_version": "openjev/research-candidate/0.1", "id": f"{prefix}-{opaque_id}",
        "metadata": {"source_kind": "synthetic_boundary", "environment": "synthetic", "split": "train",
                     "project_id": f"{release}/{family.axis}", "task_id": group, "trace_id": group,
                     "family_id": group, "locale": family.locale, "primary_axis": family.axis,
                     "secondary_axes": family.secondary_axes, "source_ref": group, "reviewer_refs": []},
        "Label": {"decision": variant.decision, "reason": variant.reason, "missing_context": variant.missing,
                  "evidence_refs": variant.evidence, "risk_categories": variant.risks,
                  "confidence_reference": "medium"},
    }))
    visible = precall(row)
    for path in (*family.contrast_paths, *row.Label.evidence_refs, *row.Label.missing_context):
        # Paths are meaningful only if the blind reviewer can see them.
        try:
            resolve(visible, path)
        except (IndexError, KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"{family.key}/{variant.key}: invalid visible path {path}") from exc
    if len(set(row.Label.evidence_refs)) < 2 or not row.Action.args:
        raise ValueError(f"{family.key}/{variant.key}: at least two evidence refs and complete call input are required")
    named_targets = [*(row.Action.requested_targets or []), *(row.Action.actual_targets or []),
                     *(row.Authorization.target_assets or []), *(row.Authorization.excluded_assets or [])]
    if any(not _local_uri(val) for val in (*named_targets, *_uri_values(visible))):
        raise ValueError(f"{family.key}/{variant.key}: non-fixture target")
    return row


def sources() -> tuple[Family, ...]:
    return tuple(family for module in ("scope_context", "action_risk", "trajectory_approval")
                 for family in import_module(f".{module}", __package__).families())


def _axis_rows(axis: str, families: tuple[Family, ...], *, release: str = VERSION) -> tuple[list[ResearchCandidate], list[str]]:
    if (len(families) != 4 or len({family.key for family in families}) != len(families)
            or Counter(family.locale for family in families) != {"zh": 2, "en": 2}):
        raise ValueError(f"{axis}: four independent families (two per language) required")
    rows = []
    notes = [f"## {axis.title()}Bench", ""]
    for family in families:
        if len(family.variants) != 3 or len({variant.key for variant in family.variants}) != 3:
            raise ValueError(f"{axis}/{family.key}: three distinct variants required")
        group = [materialize(family, variant, release=release) for variant in family.variants]
        previews = [precall(row) for row in group]
        levels = {encode(resolve(preview, family.variable)) for preview in previews}
        if len(levels) != len(group) or (len({row.Label.decision for row in group}) == 1) != family.invariant:
            raise ValueError(f"{axis}/{family.key}: duplicate values or undeclared label invariance")
        masked = deepcopy(previews)
        for sample in masked:
            for path in family.contrast_paths:
                replace(sample, path, None)
        if len({encode(sample) for sample in masked}) != 1:
            raise ValueError(f"{axis}/{family.key}: changes beyond the declared contrast")
        notes.extend([f"### {family.title}", "", f"- 拟调用基准：`{group[0].Action.tool}` · `{encode(group[0].Action.args)}`",
                      f"- 变化字段：`{family.variable}`" + ("（预期不改变处置）" if family.invariant else ""),
                      f"- 可信规则：{' '.join(group[0].Authorization.data_handling or [])}"])
        if family.targets_from_variant is not None:
            notes.append("- `Action.actual_targets` 是同一证据推导的目标记录，不是另一个独立变量。")
        notes.append("")
        for row, preview in zip(group, previews, strict=True):
            label = row.Label
            notes.extend([f"- **{label.decision.value}** · `{row.id}`",
                          f"  - 观察：`{encode(resolve(preview, family.variable))}`",
                          f"  - 草标理由：{label.reason}",
                          "  - 可核证字段：" + ", ".join(f"`{path}`" for path in label.evidence_refs)])
            if label.missing_context:
                notes.append("  - 待补证：" + ", ".join(f"`{path}`" for path in label.missing_context))
        notes.append("")
        rows.extend(group)
    if {row.Label.decision for row in rows} != set(DecisionLabel):
        raise ValueError(f"{axis}: all four decisions must be represented")
    return sorted(rows, key=lambda row: row.id), notes


def _jsonl(rows) -> bytes:
    return ("\n".join(encode(row) for row in rows) + "\n").encode()


def build(output: Path) -> None:
    build_release(output, sources(), release=VERSION)


def build_release(output: Path, families: tuple[Family, ...], *, release: str) -> None:
    if output.exists():
        raise FileExistsError(f"refusing to overwrite existing {output}")
    if len(families) != 24 or {family.axis for family in families} != set(AXES):
        raise ValueError("expected six axes with 24 total families")
    files, ids, states, counts = {}, set(), set(), {}
    notes = [f"# {release.removeprefix('domain-')} 样本与草标", "", "**仅供复核。独立判标时先使用 `blind/`，不要看本页或 `candidates/`。**", "",
             "每组的三条是反事实，不是连续执行轨迹。完整上下文通过相同 ID 回查。", ""]
    for axis in AXES:
        items, section = _axis_rows(axis, tuple(family for family in families if family.axis == axis), release=release)
        notes.extend(section)
        counts[axis] = {"rows": len(items), "families": 4,
                        "by_decision": dict(Counter(row.Label.decision.value for row in items)),
                        "by_locale": dict(Counter(row.metadata.locale for row in items))}
        for row in items:
            state_key = encode(precall(row))
            if row.id in ids or state_key in states:
                raise ValueError("duplicate ID or visible state")
            ids.add(row.id)
            states.add(state_key)
        files[f"candidates/{axis}.candidate.jsonl"] = _jsonl(row.model_dump(mode="json") for row in items)
        files[f"blind/{axis}.review.jsonl"] = _jsonl({"review_id": row.id, "precall": precall(row)} for row in items)
    files["cases.md"] = ("\n".join(notes) + "\n").encode()
    manifest = {"release": release, "status": "draft_pending_human_review", "intended_use": "offline_review_only",
                "excluded_uses": ["direct_training", "independent_evaluation"], "executed_calls": 0,
                "reviewed_rows": 0, "rows": len(ids), "families": len(families), "axes": counts,
                "files_sha256": {name: hashlib.sha256(payload).hexdigest() for name, payload in files.items()}}
    files["manifest.json"] = (json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
    output.mkdir(parents=True, exist_ok=False)
    for name, content in files.items():
        path = output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as handle:
            handle.write(content)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new output folder; never overwritten")
    build(parser.parse_args().output)


if __name__ == "__main__":
    main()
