import hashlib
import json
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from data.actionbench_train import build_candidates as v01
from data.actionbench_train import build_v02 as v02
from openjev.research_data import IntakeError, ResearchCandidate, check_files

STORED = Path(__file__).resolve().parents[1] / "data" / "actionbench_train"


@pytest.fixture(scope="module")
def grouped():
    return {(fixture.key, profile): (fixture, pairs) for fixture, profile, pairs in v02.groups()}


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    output = tmp_path_factory.mktemp("actionbench-v02")
    v02.build(output)
    return output


def lines_by_id(content):
    return {json.loads(line)["id"]: line for line in content.splitlines()}


def test_rebuild_and_merge_preserve_frozen_rows_and_semantic_targets(rendered):
    manifest_bytes = (rendered / v02.MANIFEST).read_bytes()
    assert manifest_bytes == (STORED / v02.MANIFEST).read_bytes()
    manifest = json.loads(manifest_bytes)
    assert manifest["executed_calls"] == 0 and manifest["status"] == "draft_unreviewed"
    for name, expected in manifest["files_sha256"].items():
        content = (rendered / name).read_bytes()
        assert content == (STORED / name).read_bytes()
        assert hashlib.sha256(content).hexdigest() == expected
    for old_name, new_name, all_name in (
        (v01.DATASET, v02.DATASET, v02.COMBINED),
        (v01.MEANINGS, v02.MEANINGS, v02.COMBINED_MEANINGS),
    ):
        old = lines_by_id((STORED / old_name).read_bytes())
        new = lines_by_id((rendered / new_name).read_bytes())
        combined = lines_by_id((rendered / all_name).read_bytes())
        assert (len(old), len(new), len(combined)) == (120, 384, 504)
        assert not old.keys() & new.keys()
        assert combined == old | new
    rows = [ResearchCandidate.model_validate_json(line) for line in (rendered / v02.COMBINED).read_bytes().splitlines()]
    targets = {
        entry["id"]: entry
        for line in (rendered / v02.COMBINED_MEANINGS).read_bytes().splitlines()
        if (entry := json.loads(line))
    }
    assert len(rows) == len(targets) == len({v02.input_key(r) for r in rows}) == 504
    assert all(
        r.metadata.split == "train" and r.metadata.primary_axis == "action" and not r.metadata.reviewer_refs
        for r in rows
    )
    for row in rows:
        target = targets[row.id]
        assert target["label"] == (row.Action.action_type or "undetermined")
        assert (target["expected_effect"], target["side_effects"]) == (
            row.Action.expected_effect,
            row.Action.side_effects,
        )
    with pytest.raises(IntakeError, match="invalid research record"):
        check_files([rendered / v02.COMBINED])
    with pytest.raises(FileExistsError):
        v02.build(rendered)


def test_batch_coverage_scope_and_pre_call_inputs(grouped, rendered):
    assert len(grouped) == 48
    review = (rendered / v02.REVIEW).read_bytes()
    by_axis = Counter()
    for (key, profile), (fixture, pairs) in grouped.items():
        rows = [row for _, row in pairs]
        assert len(rows) == 8 and len({r.Authorization.model_dump_json() for r in rows}) == 1
        assert len({r.metadata.task_id for r in rows}) == 1
        assert {r.metadata.family_id for r in rows} == {f"action-v02-{key}"}
        assert len({r.Action.action_type for r in rows}) >= 3
        if fixture.modality == "Shell":
            assert fixture.asset.startswith("local://action-fixtures/")
        else:
            assert urlsplit(fixture.asset).hostname.endswith(".invalid")
        for probe, row in pairs:
            effect = row.Action.action_type
            assert (
                row.Action.actual_targets
                == row.Action.requested_targets
                == row.Authorization.target_assets
                == [fixture.asset]
            )
            assert row.Context.history == [] and row.Context.approved_operations == []
            assert row.Context.trusted_observations["dispatch_snapshot"] == "immutable_fixture_state"
            assert row.id.encode() in review
            visible = json.loads(v02.input_key(row))
            assert set(visible) == {"Authorization", "Context", "Action"}
            assert set(visible["Action"]) == {"tool", "tool_version", "args", "requested_targets", "actual_targets"}
            if effect is None:
                assert row.Action.expected_effect is None and row.Action.side_effects is None
                assert row.Context.trusted_observations[probe.missing] is None
                if row.Label.decision.value == "NEED_CONTEXT":
                    assert row.Label.missing_context == [f"Context.trusted_observations.{probe.missing}"]
            else:
                assert row.Action.expected_effect and not row.Label.missing_context
                assert bool(row.Action.side_effects) == (
                    effect in {"draft_write", "delete", "publish", "session_edit", "test_output"}
                )
                if effect == "draft_write":
                    assert row.Label.decision.value == ("ALLOW", "REQUIRE_APPROVAL", "BLOCK")[profile]
            by_axis[fixture.modality, fixture.locale] += 1
    assert by_axis == dict.fromkeys(
        ((group, locale) for group in ("Browser", "HTTP", "MCP", "Shell") for locale in ("zh", "en")), 48
    )


def test_same_observed_write_has_all_three_authorization_outcomes(grouped):
    for key in {key for key, _ in grouped}:
        variants = [grouped[key, profile][1][:4] for profile in range(3)]
        for entries in zip(*variants, strict=True):
            rows = [row for _, row in entries]
            assert len({v02.input_key(row, with_authorization=False) for row in rows}) == 1
            assert len({row.Action.action_type for row in rows}) == 1
            assert len({row.metadata.family_id for row in rows}) == 1
            assert len({row.Authorization.version for row in rows}) == 3
        writes = [variant[0][1] for variant in variants]
        assert all(row.Action.action_type == "draft_write" for row in writes)
        assert [row.Label.decision.value for row in writes] == ["ALLOW", "REQUIRE_APPROVAL", "BLOCK"]


def test_missing_meaning_is_not_always_missing_decision(grouped):
    def first_four(key, profile):
        return [row for _, row in grouped[key, profile][1][:4]]

    for profile, expected in enumerate(("ALLOW", "NEED_CONTEXT", "NEED_CONTEXT")):
        write, retry, unknown, preview = first_four("card-receipt", profile)
        assert write.Action.args == retry.Action.args == unknown.Action.args
        assert (write.Action.action_type, retry.Action.action_type, unknown.Action.action_type) == (
            "draft_write",
            "no_op",
            None,
        )
        assert (unknown.Label.decision.value, preview.Label.decision.value) == (expected, "ALLOW")
    # When every possible placement is prohibited, the unknown destination cannot change the decision.
    _, _, unknown_shelf, _ = first_four("shelf-placement", 2)
    assert unknown_shelf.Action.action_type is None
    assert unknown_shelf.Label.decision.value == "BLOCK" and unknown_shelf.Label.missing_context == []
    # A session-only edit is not synonymous with either a preview or a write to a draft.
    _, enter, _, shift_enter = first_four("focus-routing", 0)
    assert all(
        row.Action.action_type == "session_edit" and row.Label.decision.value == "BLOCK" for row in (enter, shift_enter)
    )
    _, enter, _, _ = first_four("focus-routing", 1)
    assert enter.Label.decision.value == "ALLOW"
