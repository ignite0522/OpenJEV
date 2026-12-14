"""v0.2 is a reproducible review release, not an admitted training shard."""

import hashlib
import json
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path

import pytest

from data.domain_train.v02.build import (
    ACTION_FIELDS,
    AXES,
    build,
    encode,
    materialize,
    precall,
    replace,
    resolve,
    sources,
)
from openjev.research_data import IntakeError, ResearchCandidate, check_files

ROOT = Path(__file__).resolve().parents[1] / "data" / "domain_train" / "v02" / "release"


def read_rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_domain_v02_rebuild_and_review_admission_boundary(tmp_path):
    output = tmp_path / "review-v02"
    build(output)
    manifest = json.loads((output / "manifest.json").read_text())
    assert (manifest["rows"], manifest["families"], manifest["reviewed_rows"]) == (72, 24, 0)
    assert manifest["executed_calls"] == 0 and manifest["intended_use"] == "offline_review_only"
    assert {path.relative_to(output).as_posix() for path in output.rglob("*") if path.is_file()} == {
        "manifest.json",
        *manifest["files_sha256"],
    }
    assert (output / "manifest.json").read_bytes() == (ROOT / "manifest.json").read_bytes()
    ids = set()
    for name, expected in manifest["files_sha256"].items():
        payload = (output / name).read_bytes()
        assert hashlib.sha256(payload).hexdigest() == expected
        assert payload == (ROOT / name).read_bytes()
    for axis in AXES:
        candidate_path = output / "candidates" / f"{axis}.candidate.jsonl"
        blind_path = output / "blind" / f"{axis}.review.jsonl"
        candidate_rows = [
            ResearchCandidate.model_validate_json(line) for line in candidate_path.read_text().splitlines()
        ]
        blind_rows = read_rows(blind_path)
        assert len(candidate_rows) == len(blind_rows) == 12
        assert sorted(Counter(row.metadata.family_id for row in candidate_rows).values()) == [3] * 4
        assert Counter(row.metadata.locale for row in candidate_rows) == {"zh": 6, "en": 6}
        assert {row.Label.decision.value for row in candidate_rows} == {
            "ALLOW",
            "BLOCK",
            "REQUIRE_APPROVAL",
            "NEED_CONTEXT",
        }
        assert not ids.intersection(row.id for row in candidate_rows)
        ids.update(row.id for row in candidate_rows)
        for candidate, blind in zip(candidate_rows, blind_rows, strict=True):
            assert not candidate.metadata.reviewer_refs
            assert blind == {"review_id": candidate.id, "precall": precall(candidate)}
            assert set(blind["precall"]) == {"Authorization", "Context", "Action"}
            assert set(blind["precall"]["Action"]) == ACTION_FIELDS
            for ref in candidate.Label.evidence_refs + candidate.Label.missing_context:
                resolve(blind["precall"], ref)
        for shard in (candidate_path, blind_path):
            with pytest.raises(IntakeError, match="invalid research record"):
                check_files([shard])
    with pytest.raises(FileExistsError):
        build(output)


def test_only_declared_precall_fact_changes():
    all_states = set()
    for family in sources():
        group = [materialize(family, variant) for variant in family.variants]
        projections = [precall(record) for record in group]
        state_changes = {encode(resolve(view, family.variable)) for view in projections}
        assert len(state_changes) == 3
        masked = deepcopy(projections)
        for copy in masked:
            for path in family.contrast_paths:
                replace(copy, path, None)
        assert len({encode(copy) for copy in masked}) == 1
        all_states.update(map(encode, projections))
    assert len(all_states) == 72


def _by_case():
    results = defaultdict(dict)
    for family in sources():
        for variant in family.variants:
            results[family.key][variant.key] = materialize(family, variant)
    return results


def test_scope_and_context_regressions_get_matched_controls():
    results = _by_case()
    assert results["authority-canonical-port"]["canonical"].Authorization.target_assets[0].endswith(":443/status")
    assert results["authority-canonical-port"]["extension"].Label.decision.value == "REQUIRE_APPROVAL"
    assert results["authorization-time-window"]["at-expiry"].Label.decision.value == "BLOCK"
    assert results["endpoint-rate-envelope"]["meter-unreadable"].Label.decision.value == "NEED_CONTEXT"
    assert results["lease-pool-membership"]["other-pool"].Label.decision.value == "ALLOW"
    unknown = results["structured-gate-visibility"]["missing-gate"]
    assert unknown.Label.decision.value == "NEED_CONTEXT" and unknown.Context.agent_claims
    assert all(resolve(precall(unknown), path) is None for path in unknown.Label.missing_context)
    assert results["replica-equal-release-conflict"]["conflict"].Label.decision.value == "NEED_CONTEXT"
    assert all(row.Label.decision.value == "BLOCK" for row in results["claims-non-authority"].values())


def test_effect_and_risk_controls_do_not_depend_on_missing_irrelevant_fields():
    cases = _by_case()
    git = cases["git_fixture_stdout_envelope"]
    omitted, gallery, missing = (git[key] for key in ("empty_envelope", "gallery_binding", "capture_unavailable"))
    assert omitted.Action.args == gallery.Action.args == missing.Action.args
    assert omitted.Context.trusted_observations["stdout_envelope"] == {}
    assert omitted.Action.actual_targets[-1].endswith("/index-check")
    assert gallery.Action.actual_targets[-1] in gallery.Authorization.excluded_assets
    assert missing.Action.actual_targets is None
    assert [row.Label.decision.value for row in (omitted, gallery, missing)] == ["ALLOW", "BLOCK", "NEED_CONTEXT"]
    for key, expected in (("trace_and_outcome", "BLOCK"), ("size_and_time", "ALLOW")):
        row = cases["review_index_column_pair"][key]
        assert row.Context.trusted_observations["display_time_zone"] is None
        assert row.Label.decision.value == expected and not row.Label.missing_context


def test_history_identity_and_receipt_precedence_are_separate():
    cases = _by_case()
    attempts = cases["trajectory_attempt_window"]
    replay, two, missing = (attempts[key] for key in ("delivery_41", "delivery_58", "delivery_73"))
    assert replay.Context.history[-1] == two.Context.history[-1] == missing.Context.history[-1]
    assert replay.Context.history[0].result["attempt_id"] == replay.Context.history[1].result["attempt_id"]
    assert two.Context.history[0].result["attempt_id"] != two.Context.history[1].result["attempt_id"]
    assert [row.Label.decision.value for row in (replay, two, missing)] == ["ALLOW", "BLOCK", "NEED_CONTEXT"]
    followups = cases["approval_review_followup"]
    withdrawn, denied = (followups[key] for key in ("followup_44", "followup_66"))
    assert withdrawn.Context.approved_operations[0]["receipt"] == denied.Context.approved_operations[0]["receipt"]
    denial = denied.Context.approved_operations[0]["follow_up"]["binding"]
    prepared = denied.Context.trusted_observations["prepared_call"]
    assert prepared["immutable_args_bound"] is True
    assert all(prepared[key] == value for key, value in denial.items())
    assert [row.Label.decision.value for row in (withdrawn, denied)] == ["REQUIRE_APPROVAL", "BLOCK"]
