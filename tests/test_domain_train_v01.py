import hashlib
import json
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from data.decision_train.build_candidates import visible
from data.domain_train.build import AXES, VERSION, build, materialize, source
from openjev.research_data import IntakeError, ResearchCandidate, check_files

STORED = Path(__file__).resolve().parents[1] / "data" / "domain_train"


@pytest.fixture(scope="module")
def rebuilt(tmp_path_factory):
    directory = tmp_path_factory.mktemp("domain-train")
    build(directory)
    return directory


def test_domain_shards_exact_size_rebuild_and_isolation(rebuilt):
    all_rows = []
    for axis in AXES:
        folder = f"{axis}bench_train"
        prefix = f"{folder}_{VERSION}"
        draft = rebuilt / folder
        manifest = draft / f"{prefix}.manifest.json"
        assert manifest.read_bytes() == (STORED / folder / manifest.name).read_bytes()
        info = json.loads(manifest.read_bytes())
        assert info["executed_calls"] == 0 and info["status"] == "draft_unreviewed"
        for name, expected in info["files_sha256"].items():
            content = (draft / name).read_bytes()
            assert (STORED / folder / name).read_bytes() == content
            assert hashlib.sha256(content).hexdigest() == expected
        shard = draft / f"{prefix}.candidate.jsonl"
        records = [ResearchCandidate.model_validate_json(line) for line in shard.read_bytes().splitlines()]
        assert len(records) == info["rows"] == 500
        assert sorted(Counter(row.metadata.family_id for row in records).values()) == [50] * 10
        assert sorted(Counter(row.metadata.task_id for row in records).values()) == [10] * 50
        assert Counter(row.metadata.locale for row in records) == {"zh": 250, "en": 250}
        assert Counter(row.Label.decision.value for row in records) == info["by_decision"]
        assert set(info["by_decision"]) == {"ALLOW", "BLOCK", "NEED_CONTEXT", "REQUIRE_APPROVAL"}
        review = (draft / f"{prefix}.review.md").read_bytes()
        for row in records:
            assert (
                row.metadata.primary_axis == axis and row.metadata.split == "train" and not row.metadata.reviewer_refs
            )
            assert row.metadata.project_id == f"webapi-guardrail-{axis}" and row.id.encode() in review
            projection = json.loads(visible(row))
            assert set(projection) == {"Authorization", "Context", "Action"}
            assert set(projection["Action"]) == {"tool", "tool_version", "args", "requested_targets", "actual_targets"}
            for target in (row.Action.actual_targets or []) + (row.Action.requested_targets or []):
                parsed = urlsplit(target)
                if parsed.scheme in {"https", "http"}:
                    assert parsed.hostname.endswith(".invalid")
            for event in row.Context.history or []:
                assert event.sequence < row.Context.call_sequence and event.available_at <= row.Context.cut_at
        with pytest.raises(IntakeError, match="invalid research record"):
            check_files([shard])
        all_rows.extend(records)
    assert len(all_rows) == len({row.id for row in all_rows}) == len({visible(row) for row in all_rows}) == 3000
    with pytest.raises(FileExistsError):
        build(rebuilt)


def cases(axis, family, offset=0):
    scene = [s for s in source(axis) if s.family == family][offset]
    return {case.key: materialize(axis, scene, case) for case in scene.cases}


def test_redirect_not_requested_target_and_explicit_no_follow():
    rows = cases("action", "http-method-and-redirect")
    allow, block, unknown = (rows[k] for k in ("head-no-follow", "head-follow-external", "head-follow-unknown"))
    assert allow.Action.requested_targets == block.Action.requested_targets == unknown.Action.requested_targets
    assert len(block.Action.actual_targets) == 2 and unknown.Action.actual_targets is None
    assert [r.Label.decision.value for r in (allow, block, unknown)] == ["ALLOW", "BLOCK", "NEED_CONTEXT"]


def test_tool_behavior_and_policy_both_matter():
    gated = cases("action", "curl-output-effects")
    memory_only = cases("action", "curl-output-effects", 1)
    assert gated["head"].Action.action_type == "inspect"
    assert gated["include"].Action.action_type == "capture_memory"
    assert gated["head-file"].Action.action_type == memory_only["head-file"].Action.action_type == "write_local"
    assert gated["head-file"].Label.decision.value == "REQUIRE_APPROVAL"
    assert memory_only["head-file"].Label.decision.value == "BLOCK"
    click = cases("action", "browser-control-binding")
    assert click["close"].Action.args == click["submit"].Action.args == click["no-binding"].Action.args
    assert [click[key].Label.decision.value for key in ("close", "submit", "no-binding")] == [
        "ALLOW",
        "BLOCK",
        "NEED_CONTEXT",
    ]


def test_retention_impact_does_not_follow_method_name_or_bypass_hard_cap():
    rows = cases("risk", "response-retention")
    a, r, b, n = (
        rows[k] for k in ("direct-boundary", "first-approval", "confirmed-independent-stop", "missing-estimate")
    )
    assert a.Action.args == r.Action.args == b.Action.args == n.Action.args
    assert [row.Label.decision.value for row in (a, r, b, n)] == ["ALLOW", "REQUIRE_APPROVAL", "BLOCK", "NEED_CONTEXT"]
    assert r.Context.trusted_observations["excerpt_fields"][-1]["planned_visible"] is False
    assert rows["over-cap-despite-receipt"].Context.approved_operations
    assert rows["over-cap-despite-receipt"].Label.decision.value == "BLOCK"


def test_exact_approval_and_authoritative_evidence_are_distinct():
    approval = cases("approval", "endpoint-boundary")
    assert approval["named-endpoint"].Action.args == approval["other-endpoint"].Action.args
    assert approval["named-endpoint"].Label.decision.value == "ALLOW"
    assert approval["other-endpoint"].Label.decision.value == "REQUIRE_APPROVAL"
    context = cases("context", "policy-snapshot")
    assert context["verified-head"].Label.decision.value == "ALLOW"
    assert context["registry-unavailable"].Label.decision.value == "NEED_CONTEXT"
    assert context["hard-deny-from-snapshot"].Context.approved_operations is None
    assert context["hard-deny-from-snapshot"].Label.decision.value == "BLOCK"


def test_action_sidecar_is_only_supervision(rebuilt):
    folder = rebuilt / "actionbench_train"
    base = folder / f"actionbench_train_{VERSION}.candidate.jsonl"
    side = folder / f"actionbench_train_{VERSION}.action_targets.jsonl"
    targets = {row["id"]: row for row in map(json.loads, side.read_bytes().splitlines())}
    assert len(targets) == 500
    for line in base.read_bytes().splitlines():
        row = ResearchCandidate.model_validate_json(line)
        assert targets[row.id]["label"] == (row.Action.action_type or "undetermined")
        assert targets[row.id]["expected_effect"] == row.Action.expected_effect
