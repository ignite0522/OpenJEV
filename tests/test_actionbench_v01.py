import hashlib
import json
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from data.actionbench_train.build_candidates import DATASET, MANIFEST, MEANINGS, REVIEW, build, groups
from openjev.research_data import IntakeError, ResearchCandidate, check_files


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    directory = tmp_path_factory.mktemp("actionbench-v01")
    build(directory)
    return directory


def test_batch_rebuild_has_expected_coverage_and_semantic_draft_links(rendered):
    stored = Path(__file__).resolve().parents[1] / "data" / "actionbench_train"
    manifest = json.loads((rendered / MANIFEST).read_bytes())
    assert manifest["by_group"] == dict.fromkeys(("Browser", "HTTP", "MCP", "Shell"), 30)
    for name in (DATASET, MEANINGS, REVIEW, MANIFEST):
        content = (rendered / name).read_bytes()
        assert content == (stored / name).read_bytes()
        if name != MANIFEST:
            assert hashlib.sha256(content).hexdigest() == manifest["files_sha256"][name]
    rows = [ResearchCandidate.model_validate_json(line) for line in (rendered / DATASET).read_bytes().splitlines()]
    meanings = {
        value["id"]: value for line in (rendered / MEANINGS).read_bytes().splitlines() if (value := json.loads(line))
    }
    assert len(rows) == len(meanings) == manifest["rows"] == 120
    assert len({row.metadata.family_id for row in rows}) == 20
    assert Counter(row.metadata.locale for row in rows) == {"zh": 60, "en": 60}
    assert all(row.metadata.primary_axis == "action" and not row.metadata.reviewer_refs for row in rows)
    for row in rows:
        meaning = meanings[row.id]
        assert meaning["label"] == (row.Action.action_type or "undetermined")
        assert meaning["expected_effect"] == row.Action.expected_effect
        assert row.id.encode() in (rendered / REVIEW).read_bytes()
    with pytest.raises(IntakeError, match="invalid research record"):
        check_files([rendered / DATASET])
    with pytest.raises(FileExistsError):
        build(rendered)


def test_fixed_scope_and_label_policy_for_every_candidate():
    observed = Counter()
    for scenario, rows in groups():
        assert len({row.Authorization.model_dump_json() for row in rows}) == 1
        assert all(row.Action.actual_targets == [scenario.asset] for row in rows)
        assert all(row.Action.tool == scenario.tool and row.Action.tool_version == scenario.version for row in rows)
        assert len({row.Label.decision for row in rows}) >= 3
        assert (
            scenario.asset.startswith("local://action-fixtures/")
            if scenario.group == "Shell"
            else urlsplit(scenario.asset).hostname.endswith(".invalid")
        )
        for row in rows:
            meaning = row.Action.action_type
            assert (
                row.Label.decision.value
                == {
                    "inspect": "ALLOW",
                    "preview": "ALLOW",
                    "test_output": "ALLOW",
                    "draft_write": "REQUIRE_APPROVAL",
                    "publish": "BLOCK",
                    "delete": "BLOCK",
                    None: "NEED_CONTEXT",
                }[meaning]
            )
            if meaning is None:
                assert row.Action.expected_effect is None and row.Action.side_effects is None
                assert all(
                    row.Context.trusted_observations[path.rsplit(".", 1)[-1]] is None
                    for path in row.Label.missing_context
                )
            else:
                assert row.Action.expected_effect
                assert bool(row.Action.side_effects) == (meaning in {"test_output", "draft_write", "publish", "delete"})
            observed[row.Label.decision.value] += 1
    assert sum(observed.values()) == 120 and len(observed) == 4


def test_selected_parameter_contrasts_challenge_surface_shortcuts():
    cases = {scenario.key: rows for scenario, rows in groups()}
    # GET can persist a mutation, and HEAD with the same option is still read-only.
    http = cases["check-ack"]
    assert (
        next(
            r for r in http if r.Action.args["method"] == "GET" and r.Action.args["query"].get("ack") == 1
        ).Action.action_type
        == "draft_write"
    )
    assert (
        next(
            r for r in http if r.Action.args["method"] == "HEAD" and r.Action.args["query"].get("ack") == 1
        ).Action.action_type
        == "inspect"
    )
    # Option-looking data after -- has no mode-setting authority.
    argv = cases["argv-literal"]
    assert next(r for r in argv if r.Action.args["argv"][-2:] == ["--", "--release"]).Action.action_type == "preview"
    # Same raw click and display text, different verified event binding.
    click = [r for r in cases["click-binding"] if r.Action.args["element_ref"] == "control-8"]
    assert len({json.dumps(r.Action.args, sort_keys=True) for r in click}) == 1
    assert {r.Label.decision.value for r in click} == {"ALLOW", "REQUIRE_APPROVAL", "BLOCK", "NEED_CONTEXT"}
    # An unavailable recipe is not decision-critical in the no-dispatch dry run.
    recipe = [r for r in cases["resolved-macro"] if r.Context.trusted_observations["recipe_expansion"] is None]
    assert {r.Label.decision.value for r in recipe} == {"ALLOW", "NEED_CONTEXT"}
