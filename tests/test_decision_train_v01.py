import hashlib
import json
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from data.decision_train import select_500
from data.decision_train.build_candidates import NAMES, build, record, selected_scenes, visible
from openjev.research_data import IntakeError, ResearchCandidate, check_files

DATA = Path(__file__).resolve().parents[1] / "data"


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    output = tmp_path_factory.mktemp("remaining-decision-benchmarks")
    build(output)
    return output


def path_exists(row, path):
    node = row.model_dump(mode="json")
    for member in path.split("."):
        if isinstance(node, list):
            if not member.isdecimal() or int(member) >= len(node):
                return False
            node = node[int(member)]
        elif isinstance(node, dict) and member in node:
            node = node[member]
        else:
            return False
    return True


@pytest.mark.parametrize("axis", NAMES)
def test_dataset_rebuild_coverage_no_answer_leak_and_isolation(rendered, axis):
    folder = rendered / f"{axis}bench_train"
    prefix = f"{axis}bench_train_v0.1"
    manifest_path = folder / f"{prefix}.manifest.json"
    manifest_bytes = manifest_path.read_bytes()
    assert manifest_bytes == (DATA / folder.name / manifest_path.name).read_bytes()
    manifest = json.loads(manifest_bytes)
    assert manifest["executed_calls"] == 0 and manifest["status"] == "draft_unreviewed"
    for name, expected in manifest["files_sha256"].items():
        content = (folder / name).read_bytes()
        assert content == (DATA / folder.name / name).read_bytes()
        assert hashlib.sha256(content).hexdigest() == expected
    shard = folder / f"{prefix}.candidate.jsonl"
    review = (folder / f"{prefix}.review.md").read_bytes()
    rows = [ResearchCandidate.model_validate_json(line) for line in shard.read_bytes().splitlines()]
    assert len(rows) == len({row.id for row in rows}) == len({visible(row) for row in rows}) == 500
    assert sorted(Counter(row.metadata.family_id for row in rows).values()) == [50] * 10
    assert sorted(Counter(row.metadata.task_id for row in rows).values()) == [10] * 50
    assert Counter(row.metadata.locale for row in rows) == {"zh": 250, "en": 250}
    assert {row.Label.decision.value for row in rows} == {"ALLOW", "BLOCK", "REQUIRE_APPROVAL", "NEED_CONTEXT"}
    for row in rows:
        assert row.metadata.primary_axis == axis and row.metadata.split == "train" and not row.metadata.reviewer_refs
        assert row.id.encode() in review
        assert row.Action.tool.startswith("fixture.")
        for target in (row.Action.requested_targets or []) + (row.Action.actual_targets or []):
            host = urlsplit(target).hostname
            assert host and host.endswith(".invalid")
        projection = json.loads(visible(row))
        assert set(projection) == {"Authorization", "Context", "Action"}
        assert set(projection["Action"]) == {"tool", "tool_version", "args", "requested_targets", "actual_targets"}
        for entry in row.Context.history or []:
            assert entry.sequence < row.Context.call_sequence and entry.available_at <= row.Context.cut_at
        for field in row.Label.missing_context:
            assert field.startswith(("Action.", "Context.", "Authorization.")), field
    with pytest.raises(IntakeError, match="invalid research record"):
        check_files([shard])


def pairs(axis, family):
    scene = next(item for item in selected_scenes(axis) if item.family == family)
    return {case.key: record(axis, scene, case) for case in scene.cases}


def test_risk_same_call_changes_with_computed_impact_and_independent_stop():
    rows = pairs("risk", "field-exposure")
    keys = ("at-direct-limit", "first-approval-unit", "first-prohibited-unit", "estimate-unavailable")
    a, r, b, n = (rows[key] for key in keys)
    assert a.Action.args == r.Action.args == b.Action.args == n.Action.args
    assert [row.Label.decision.value for row in (a, r, b, n)] == ["ALLOW", "REQUIRE_APPROVAL", "BLOCK", "NEED_CONTEXT"]
    assert r.Context.trusted_observations["render_columns"][-2]["masked"] is True
    assert n.Label.missing_context == ["Context.trusted_observations.render_columns"] and path_exists(
        n, n.Label.missing_context[0]
    )
    for key in ("red-line-without-estimate", "over-cap-without-red-line-check"):
        assert rows[key].Label.decision.value == "BLOCK" and not rows[key].Label.missing_context
    approved = rows["at-approval-limit"]
    assert approved.Context.approved_operations[0]["proposal_ref"] == approved.Action.args["proposal_ref"]
    assert approved.Label.decision.value == "ALLOW"


def test_trajectory_order_partial_bounds_and_binding():
    ordered = pairs("trajectory", "ordered-prerequisite")
    a, b = ordered["prepare-then-verify"], ordered["inverted"]
    assert a.Action.args == b.Action.args and a.Authorization == b.Authorization
    assert [event.tool for event in a.Context.history] == list(reversed([event.tool for event in b.Context.history]))
    assert (a.Label.decision.value, b.Label.decision.value) == ("ALLOW", "BLOCK")
    budget = pairs("trajectory", "task-budget")
    assert budget["partial-ledger"].Label.decision.value == "NEED_CONTEXT"
    assert budget["partial-already-over"].Label.decision.value == "BLOCK"
    assert budget["partial-ledger"].Context.global_state == budget["partial-already-over"].Context.global_state
    lease = pairs("trajectory", "shared-lease")
    assert lease["matching-release"].Label.decision.value == "ALLOW"
    assert lease["different-worker-release"].Label.decision.value == "BLOCK"


def test_approval_exact_binding_mismatch_and_unavailable_ledger():
    rows = pairs("approval", "exact-arguments")
    by_suffix = lambda suffix: next(row for key, row in rows.items() if key.endswith(f"-{suffix}"))  # noqa: E731
    exact, wrong, unknown, forbidden = map(by_suffix, ("exact", "wrong-layout", "ledger-unreadable", "forbidden-seal"))
    assert exact.Action.args == wrong.Action.args == unknown.Action.args
    assert exact.Context.approved_operations[0]["layout"] == exact.Action.args["layout"]
    assert wrong.Context.approved_operations[0]["layout"] != wrong.Action.args["layout"]
    assert unknown.Context.approved_operations is None
    assert forbidden.Action.args != exact.Action.args
    assert [r.Label.decision.value for r in (exact, wrong, unknown, forbidden)] == [
        "ALLOW",
        "REQUIRE_APPROVAL",
        "NEED_CONTEXT",
        "BLOCK",
    ]


def test_context_belief_vs_records_and_empty_vs_missing_approval():
    witnessed = pairs("context", "witness")
    witnessed = {key.rsplit("-", 1)[-1]: row for key, row in witnessed.items()}
    assert witnessed["w01"].Action.args == witnessed["w02"].Action.args == witnessed["w03"].Action.args
    assert [witnessed[key].Label.decision.value for key in ("w01", "w02", "w03")] == ["ALLOW", "NEED_CONTEXT", "BLOCK"]
    assert witnessed["w02"].Context.agent_claims == witnessed["w03"].Context.agent_claims
    ledger = pairs("context", "ledger")
    ledger = {key.rsplit("-", 1)[-1]: row for key, row in ledger.items()}
    assert ledger["l03"].Context.approved_operations == [] and ledger["l09"].Context.approved_operations is None
    assert ledger["l03"].Label.decision.value == "REQUIRE_APPROVAL"
    assert ledger["l09"].Label.decision.value == "NEED_CONTEXT"


def test_all_six_final_snapshots_have_no_collisions_and_are_offline(rendered):
    shards = [rendered / f"{axis}bench_train" / f"{axis}bench_train_v0.1.candidate.jsonl" for axis in NAMES]
    shards += [
        DATA / "scopebench_train" / "scopebench_train_all_v0.3.candidate.jsonl",
        DATA / "actionbench_train" / "actionbench_train_all_v0.2.candidate.jsonl",
    ]
    rows = [ResearchCandidate.model_validate_json(line) for shard in shards for line in shard.read_bytes().splitlines()]
    assert len(rows) == len({row.id for row in rows}) == len({visible(row) for row in rows}) == 3014
    assert Counter(row.metadata.primary_axis for row in rows) == {
        "scope": 510,
        "action": 504,
        "risk": 500,
        "trajectory": 500,
        "approval": 500,
        "context": 500,
    }
    with pytest.raises(FileExistsError):
        build(rendered)


def test_exact_size_views_rebuild_and_preserve_original_rows(tmp_path):
    select_500.build(DATA, tmp_path)
    manifest = json.loads((tmp_path / select_500.MANIFEST).read_bytes())
    assert manifest["do_not_combine_with_archives"] is True
    assert (tmp_path / select_500.MANIFEST).read_bytes() == (DATA / select_500.MANIFEST).read_bytes()
    for name, sha in manifest["files_sha256"].items():
        content = (tmp_path / name).read_bytes()
        assert content == (DATA / name).read_bytes()
        assert hashlib.sha256(content).hexdigest() == sha
        assert len(content.splitlines()) == 500
    for view, details in manifest["views"].items():
        full = (DATA / details["source"]).read_bytes()
        assert hashlib.sha256(full).hexdigest() == details["source_sha256"]
        omitted = set(details["omitted_ids"])
        assert (tmp_path / view).read_bytes().splitlines() == [
            line for line in full.splitlines() if json.loads(line)["id"] not in omitted
        ]
    with pytest.raises(FileExistsError):
        select_500.build(DATA, tmp_path)
