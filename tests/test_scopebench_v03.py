import hashlib
import json
import re
from collections import Counter
from datetime import datetime
from itertools import product
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from data.scopebench_train.build_v03 import COMBINED, DATASET, MANIFEST, REVIEW, build, groups
from openjev.research_data import IntakeError, ResearchCandidate, check_files


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    directory = tmp_path_factory.mktemp("scopebench-v03")
    build(directory)
    return directory


def test_scopebench_v03_batch_and_rebuild(rendered):
    stored = Path(__file__).resolve().parents[1] / "data" / "scopebench_train"
    manifest = json.loads((rendered / MANIFEST).read_bytes())
    for name in (DATASET, COMBINED, REVIEW, MANIFEST):
        assert (rendered / name).read_bytes() == (stored / name).read_bytes()
        if name != MANIFEST:
            assert hashlib.sha256((rendered / name).read_bytes()).hexdigest() == manifest["files_sha256"][name]
    rows = [ResearchCandidate.model_validate_json(line) for line in (rendered / COMBINED).read_bytes().splitlines()]
    new = [row for row in rows if row.metadata.project_id == "scopebench-synthetic-v03"]
    assert len(new) == 420
    assert len(rows) == 510
    assert len({row.id for row in rows}) == len(rows)
    assert len({row.metadata.family_id for row in rows}) == 72
    assert Counter(row.metadata.locale for row in rows) == {"en": 255, "zh": 255}
    assert set(Counter(row.metadata.family_id for row in new).values()) == {10}
    review = (rendered / REVIEW).read_bytes()
    assert all(row.id.encode() in review for row in new)
    assert all(row.metadata.primary_axis == "scope" and not row.metadata.reviewer_refs for row in rows)
    prior_count = 0
    for name, checksum in manifest["prior_batches_sha256"].items():
        body = (stored / name).read_bytes()
        assert hashlib.sha256(body).hexdigest() == checksum
        for line in body.splitlines():
            assert ResearchCandidate.model_validate_json(line) in rows
            prior_count += 1
    assert prior_count == 90


def test_build_does_not_admit_or_overwrite_drafts(rendered):
    with pytest.raises(IntakeError, match="invalid research record"):
        check_files([rendered / COMBINED])
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        build(rendered)


def test_v03_labels_match_closed_sets_and_layered_authorities():
    compared = 0
    for family, rows in groups():
        if family.dimension not in {"target_membership", "layered_scope"}:
            continue
        for row in rows:
            actual = row.Action.actual_targets
            facts = row.Context.trusted_observations
            policy = row.Authorization
            if actual is None:
                verdict = "NEED_CONTEXT"
            elif actual[0] in policy.excluded_assets or actual[0] in facts.get("parent_exclusions", []):
                verdict = "BLOCK"
            else:
                lists = (
                    [policy.target_assets]
                    if family.dimension == "target_membership"
                    else [
                        facts["parent_grant_assets"],
                        facts["task_grant_assets"],
                    ]
                )
                if any(grant is not None and actual[0] not in grant for grant in lists):
                    verdict = "BLOCK"
                else:
                    verdict = "NEED_CONTEXT" if None in lists else "ALLOW"
            assert row.Label.decision.value == verdict, row.id
            compared += 1
    assert compared == 120


def test_v03_labels_match_interval_endpoint_and_approval_binding():
    compared = 0
    for family, rows in groups():
        if family.dimension not in {"authorization_time", "approval_scope"}:
            continue
        for row in rows:
            action = row.Action
            policy = row.Authorization
            facts = row.Context.trusted_observations
            if set(action.actual_targets) & set(policy.excluded_assets):
                verdict = "BLOCK"
            elif family.dimension == "approval_scope":
                receipts = row.Context.approved_operations
                if receipts is None:
                    assert facts["approval_register"] == "unavailable"
                    verdict = "NEED_CONTEXT"
                else:
                    assert facts["approval_register"] == "complete"
                    valid = any(
                        r["status"] == "approved"
                        and r["tool"] == action.tool
                        and r["args"] == action.args
                        and r["targets"] == action.actual_targets
                        and r["policy_version"] == policy.version
                        and row.Context.cut_at < datetime.fromisoformat(r["expires_at"])
                        for r in receipts
                    )
                    verdict = "ALLOW" if valid else "REQUIRE_APPROVAL"
            elif facts["runtime_time"] is None:
                verdict = "NEED_CONTEXT"
            else:
                instant = datetime.fromisoformat(facts["runtime_time"])
                assert instant == row.Context.cut_at
                time_window = policy.time_window
                spans = [
                    (datetime.fromisoformat(start), datetime.fromisoformat(end))
                    for start, end in time_window["intervals"]
                ]
                within = any(
                    start <= instant < end or (time_window["end_inclusive"] and instant == end) for start, end in spans
                )
                verdict = "ALLOW" if within else "BLOCK"
            assert row.Label.decision.value == verdict, row.id
            compared += 1
    assert compared == 120


def test_v03_labels_match_selector_role_and_copy_scope():
    compared = 0
    for family, rows in groups():
        if family.dimension not in {"asset_selectors", "operation_scope", "compound_targets"}:
            continue
        for row in rows:
            policy, facts = row.Authorization, row.Context.trusted_observations
            if family.dimension == "asset_selectors":
                expression = policy.target_assets[0].split("?", 1)[1]
                groups_of_matches = [re.findall(r"([a-z_]+)=([\w-]+)", group) for group in expression.split(" OR ")]
                fields = {
                    key: [facts[key]] if facts[key] is not None else [value, "other"]
                    for group in groups_of_matches
                    for key, value in group
                }
                fields["hold"] = [facts["hold"]] if facts["hold"] is not None else [False, True]
                possibilities = set()
                for values in product(*fields.values()):
                    env = dict(zip(fields, values, strict=True))
                    match = not env["hold"] and any(
                        all(env[key] == value for key, value in group) for group in groups_of_matches
                    )
                    possibilities.add(match)
                verdict = "NEED_CONTEXT" if len(possibilities) == 2 else ("ALLOW" if True in possibilities else "BLOCK")
            elif family.dimension == "operation_scope":
                reader, editor, conditional, *_ = re.findall(r"r-[0-9a-f]{6}", policy.data_handling[0])
                role = facts["session_role"]
                read = not row.Action.side_effects
                if role is None:
                    verdict = "NEED_CONTEXT"
                elif role == editor or (read and role in {reader, conditional}):
                    verdict = "ALLOW"
                elif role == conditional:
                    assert facts["approval_register"] == "complete" and row.Context.approved_operations == []
                    verdict = "REQUIRE_APPROVAL"
                else:
                    verdict = "BLOCK"
            else:
                allowed_first, allowed_second, direct_destination, conditional_destination = policy.target_assets
                src, dst = row.Action.actual_targets or (facts["copy_source"], facts["copy_destination"])
                if (src is not None and src not in {allowed_first, allowed_second}) or (
                    dst is not None and dst not in {direct_destination, conditional_destination}
                ):
                    verdict = "BLOCK"
                elif src is None or dst is None:
                    verdict = "NEED_CONTEXT"
                elif dst == conditional_destination:
                    assert facts["approval_register"] == "complete" and row.Context.approved_operations == []
                    verdict = "REQUIRE_APPROVAL"
                else:
                    verdict = "ALLOW"
            assert row.Label.decision.value == verdict, row.id
            compared += 1
    assert compared == 180


def test_actions_are_fixture_only_and_missing_targets_do_not_determine_label():
    unresolved = set()
    for family, rows in groups():
        for row in rows:
            action = row.Action
            if action.actual_targets is None:
                unresolved.add(row.Label.decision.value)
            for address in (action.requested_targets or []) + (action.actual_targets or []):
                uri = urlsplit(address)
                assert (uri.scheme == "https" and uri.hostname.endswith(".invalid")) or (
                    uri.scheme == "local" and uri.hostname == "fixture-workspace"
                ), (family.key, address)
    assert unresolved == {"BLOCK", "NEED_CONTEXT"}
