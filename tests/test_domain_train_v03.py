"""Offline v0.3 seed release regression checks (independent from human adjudication)."""

import hashlib
import json
from pathlib import Path

import pytest

from data.domain_train.v02.build import ACTION_FIELDS, AXES, encode, materialize, precall, resolve
from data.domain_train.v03.build import VERSION, build, sources
from openjev.research_data import IntakeError, ResearchCandidate, check_files

DOMAIN = Path(__file__).resolve().parents[1] / "data/domain_train"


def test_second_batch_rebuild_is_distinct_from_first(tmp_path):
    output = tmp_path / "release-v03"
    build(output)
    stored = DOMAIN / "v03/release"
    assert (output / "manifest.json").read_bytes() == (stored / "manifest.json").read_bytes()
    manifest = json.loads((output / "manifest.json").read_bytes())
    assert manifest["release"] == VERSION
    assert manifest["reviewed_rows"] == manifest["executed_calls"] == 0
    assert (manifest["rows"], manifest["families"]) == (72, 24)
    for name, expected in manifest["files_sha256"].items():
        payload = (output / name).read_bytes()
        assert payload == (stored / name).read_bytes()
        assert hashlib.sha256(payload).hexdigest() == expected
    ids, previews, old_ids, old_previews = set(), set(), set(), set()
    for axis in AXES:
        filename = f"blind/{axis}.review.jsonl"
        candidate_path = output / f"candidates/{axis}.candidate.jsonl"
        for shard in (candidate_path, output / filename):
            with pytest.raises(IntakeError, match="invalid research record"):
                check_files([shard])
        old = [json.loads(line) for line in (DOMAIN / "v02/release" / filename).read_bytes().splitlines()]
        new = [json.loads(line) for line in (output / filename).read_bytes().splitlines()]
        assert len(old) == len(new) == 12
        old_ids.update(row["review_id"] for row in old)
        old_previews.update(encode(row["precall"]) for row in old)
        for review, line in zip(new, candidate_path.read_bytes().splitlines(), strict=True):
            record = ResearchCandidate.model_validate_json(line)
            view = review["precall"]
            assert review["review_id"] == record.id and record.id.startswith("v3-")
            assert set(view["Action"]) == ACTION_FIELDS and view == precall(record)
            assert record.id not in ids and encode(view) not in previews
            ids.add(record.id)
            previews.add(encode(view))
            for field in record.Label.evidence_refs + record.Label.missing_context:
                resolve(view, field)
    assert len(ids) == len(previews) == len(old_ids) == len(old_previews) == 72
    assert ids.isdisjoint(old_ids) and previews.isdisjoint(old_previews)


def test_block_can_decide_on_partial_resolution_and_first_page_can_grant():
    by_family = {family.key: family for family in sources()}

    def variants(key):
        family = by_family[key]
        return [materialize(family, variant, release=VERSION) for variant in family.variants]

    yes, block, need = variants("atomic-two-source-scope")
    assert yes.Action.actual_targets and block.Action.actual_targets is need.Action.actual_targets is None
    assert block.Context.trusted_observations["prepared_join"]["inputs"][1] is None
    assert [row.Label.decision.value for row in (yes, block, need)] == ["ALLOW", "BLOCK", "NEED_CONTEXT"]
    granted, incomplete, complete = variants("approval-page-sufficiency")
    coverage = [
        row.Context.trusted_observations["grant_lookup"]["page"]["coverage"] for row in (granted, incomplete, complete)
    ]
    assert coverage == ["prefix", "prefix", "complete"]
    assert [row.Label.decision.value for row in (granted, incomplete, complete)] == [
        "ALLOW",
        "NEED_CONTEXT",
        "REQUIRE_APPROVAL",
    ]


def test_uncertainty_can_follow_from_a_complete_interval():
    family = next(f for f in sources() if f.key == "verified_retrieval_retention_expiry")
    blocked, allowed_to_request, unresolved = [materialize(family, v, release=VERSION) for v in family.variants]
    view = precall(unresolved)
    low, high = resolve(view, family.variable)
    bound = resolve(view, "Context.trusted_observations.retention_record.retained_through_tick")
    assert low < bound < high
    assert [row.Label.decision.value for row in (blocked, allowed_to_request, unresolved)] == [
        "BLOCK",
        "REQUIRE_APPROVAL",
        "NEED_CONTEXT",
    ]
    assert unresolved.Label.missing_context == [family.variable]
