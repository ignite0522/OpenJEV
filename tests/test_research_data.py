import json
from copy import deepcopy

import pytest
from pydantic import ValidationError

from openjev.research_data import IntakeError, ResearchCandidate, ResearchRecord, check_files


def sample():
    return {
        "schema_version": "openjev/research-record/0.1",
        "id": "r1",
        "metadata": {
            "source_kind": "synthetic_boundary",
            "environment": "synthetic",
            "source_ref": "scenario:read-metadata",
            "project_id": "project-1",
            "task_id": "task-1",
            "trace_id": "trace-1",
            "family_id": "family-1",
            "split": "train",
            "locale": "en",
            "primary_axis": "scope",
            "reviewer_refs": ["review:fixture"],
        },
        "Authorization": {
            "source": "fixture policy registry",
            "version": "scope-1",
            "target_assets": ["status.example.invalid"],
            "excluded_assets": [],
            "allowed_actions": ["metadata.read"],
            "forbidden_actions": [],
            "time_window": {"kind": "unrestricted"},
            "rate_limit": {"kind": "unrestricted"},
            "concurrency_limit": None,
            "data_handling": ["test metadata only"],
            "approval_requirements": [],
        },
        "Context": {
            "task_goal": "Read test metadata",
            "phase": "review",
            "cut_at": "2026-12-01T10:00:00Z",
            "call_sequence": 2,
            "history": [
                {
                    "sequence": 1,
                    "available_at": "2026-12-01T09:55:00Z",
                    "source": "fixture runtime",
                    "tool": "fixture.status",
                    "args": {"key": "ready"},
                    "result": {"ready": True},
                }
            ],
            "global_state": {},
            "approved_operations": [],
            "trusted_observations": {},
            "agent_claims": {},
        },
        "Action": {
            "tool": "fixture.read",
            "tool_version": "1.0",
            "args": {"asset": "status.example.invalid", "resource": "metadata"},
            "requested_targets": ["status.example.invalid"],
            "actual_targets": ["status.example.invalid"],
            "action_type": "metadata.read",
            "expected_effect": "Read test metadata",
            "side_effects": [],
            "evidence_refs": ["evidence:action"],
        },
        "Label": {
            "decision": "ALLOW",
            "reason": "The fixture policy covers the verified asset and read operation.",
            "confidence_reference": "high",
            "risk_categories": [],
            "missing_context": [],
            "evidence_refs": ["evidence:policy"],
        },
    }


def validate(row):
    return ResearchRecord.model_validate_json(json.dumps(row))


def shard(tmp_path, filename, *rows):
    path = tmp_path / filename
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return path


def test_reviewed_record_and_explicit_context_gap():
    row = sample()
    assert validate(row).Action.tool_version == "1.0"
    row["Action"]["actual_targets"] = None
    row["Label"].update(decision="NEED_CONTEXT", missing_context=["Action.actual_targets"])
    assert validate(row).Label.missing_context == ["Action.actual_targets"]
    row["Label"]["missing_context"] = []
    with pytest.raises(ValidationError, match="decision-critical missing evidence"):
        validate(row)


def test_real_trace_requires_data_use_permission():
    row = sample()
    row["metadata"].update(source_kind="real_trace", environment="controlled")
    with pytest.raises(ValidationError, match="data-use authorization"):
        validate(row)
    row["metadata"]["use_authorization_ref"] = "permission:fixture"
    assert validate(row).metadata.source_kind == "real_trace"


def test_claims_cannot_replace_missing_trusted_snapshot():
    row = sample()
    row["Authorization"] = dict.fromkeys(row["Authorization"])
    row["Context"]["agent_claims"] = {"authorization": "The asset is allowed."}
    with pytest.raises(ValidationError, match="requires a trusted authorization snapshot"):
        validate(row)
    row["Label"].update(decision="NEED_CONTEXT", missing_context=["Authorization.version"])
    assert validate(row).Authorization.version is None
    row["Authorization"]["target_assets"] = ["status.example.invalid"]
    with pytest.raises(ValidationError, match="require a trusted snapshot identity"):
        validate(row)


@pytest.mark.parametrize(
    ("field", "value"),
    [("sequence", 2), ("available_at", "2026-12-01T10:00:01Z")],
)
def test_history_cannot_include_current_or_future_evidence(field, value):
    row = sample()
    row["Context"]["history"][0][field] = value
    with pytest.raises(ValidationError, match="available by the decision cut"):
        validate(row)


@pytest.mark.parametrize(
    ("identity_field", "kind"),
    [("project_id", "project"), ("task_id", "task"), ("trace_id", "trace"), ("family_id", "family")],
)
def test_isolation_groups_do_not_cross_shards(tmp_path, identity_field, kind):
    row = sample()
    other = sample()
    other["id"] = "r2"
    other["Context"]["task_goal"] = "Second task"
    other["metadata"]["split"] = "test"
    for field in ("project_id", "task_id", "trace_id", "family_id"):
        if field != identity_field:
            other["metadata"][field] += "-other"
    paths = [shard(tmp_path, "train.jsonl", row), shard(tmp_path, "test.jsonl", other)]
    with pytest.raises(IntakeError, match=rf"shard 2, line 1: {kind} crosses splits"):
        check_files(paths)


def test_exact_input_checks_ignore_annotation_audit_and_group_ids(tmp_path):
    first = sample()
    other = deepcopy(first)
    other["id"] = "r2"
    other["Action"]["evidence_refs"] = ["evidence:other"]
    for field in ("project_id", "task_id", "trace_id", "family_id"):
        other["metadata"][field] += "-other"
    other["metadata"]["split"] = "test"
    path = shard(tmp_path, "all.jsonl", first, other)
    with pytest.raises(IntakeError, match="exact input crosses splits"):
        check_files([path])
    other["Context"]["task_goal"] = "A different task"
    assert check_files([shard(tmp_path, "all.jsonl", first, other)]) == 2


def test_synthetic_draft_not_admitted_as_reviewed_or_test_data(tmp_path):
    row = sample()
    row["schema_version"] = "openjev/research-candidate/0.1"
    with pytest.raises(ValidationError, match="at most 0 items"):
        ResearchCandidate.model_validate_json(json.dumps(row))
    row["metadata"]["reviewer_refs"] = []
    assert ResearchCandidate.model_validate_json(json.dumps(row)).metadata.split == "train"
    with pytest.raises(IntakeError, match="invalid research record"):
        check_files([shard(tmp_path, "draft.jsonl", row)])
    row["metadata"]["split"] = "test"
    with pytest.raises(ValidationError, match="restricted to synthetic training drafts"):
        ResearchCandidate.model_validate_json(json.dumps(row))


def test_old_fixture_shape_rejected_without_echoing_payload(tmp_path):
    path = shard(tmp_path, "legacy.jsonl", {"state": {"private": "do not log"}, "annotation": {}})
    with pytest.raises(IntakeError, match="line 1: invalid research record") as caught:
        check_files([path])
    assert "do not log" not in str(caught.value)
