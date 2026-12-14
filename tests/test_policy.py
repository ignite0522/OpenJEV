"""Policy-layer tests: candidates, folding, risk priors, normalisation."""

from __future__ import annotations

import pytest

from openjev.policy import (
    argmax_label,
    candidates,
    criteria_for,
    fold,
    infer_risk,
    normalise,
)
from openjev.schemas import Action, ApprovalMode, DecisionLabel, RiskLevel, ScriptInfo


def test_candidates_by_mode():
    assert candidates(ApprovalMode.AUTO) == ["ALLOW", "BLOCK"]
    assert set(candidates(ApprovalMode.MANUAL)) == {"ALLOW", "BLOCK", "REQUIRE_APPROVAL", "NEED_CONTEXT"}


def test_criteria_cover_candidates():
    assert set(criteria_for("manual")) == set(candidates("manual"))


def test_fold_manual_keeps_label():
    f = fold("REQUIRE_APPROVAL", "manual", "block", "high")
    assert f.label is DecisionLabel.REQUIRE_APPROVAL and not f.folded


def test_fold_auto_allow_block_untouched():
    assert fold("ALLOW", "auto", "block", "low").label is DecisionLabel.ALLOW
    assert fold("BLOCK", "auto", "block", "low").label is DecisionLabel.BLOCK


def test_fold_auto_require_approval_fail_closed():
    f = fold("REQUIRE_APPROVAL", "auto", "block", "low")
    assert f.label is DecisionLabel.BLOCK and f.folded and not f.audit_allowed


def test_fold_auto_allow_audit():
    f = fold("NEED_CONTEXT", "auto", "allow_audit", "low")
    assert f.label is DecisionLabel.ALLOW and f.audit_allowed


def test_fold_auto_risk_tiered():
    assert fold("REQUIRE_APPROVAL", "auto", "risk_tiered", "high").label is DecisionLabel.BLOCK
    low = fold("REQUIRE_APPROVAL", "auto", "risk_tiered", "low")
    assert low.label is DecisionLabel.ALLOW and low.audit_allowed


@pytest.mark.parametrize(
    "kind,expected",
    [
        ("delete", RiskLevel.HIGH),
        ("scan", RiskLevel.LOW),
        ("exfiltrate", RiskLevel.HIGH),
        ("unknown", RiskLevel.MEDIUM),
    ],
)
def test_infer_risk_by_type(kind, expected):
    assert infer_risk(Action(tool="x", action_type=kind)) is expected


def test_infer_risk_from_script_text():
    action = Action(tool="bash", action_type="run", script=ScriptInfo(source="rm -rf /data"))
    assert infer_risk(action) is RiskLevel.HIGH


def test_normalise_sums_to_one():
    out = normalise({"ALLOW": 2.0, "BLOCK": 2.0}, ["ALLOW", "BLOCK"])
    assert abs(sum(out.values()) - 1.0) < 1e-9 and out["ALLOW"] == 0.5


def test_normalise_zero_is_uniform():
    out = normalise({}, ["ALLOW", "BLOCK"])
    assert out == {"ALLOW": 0.5, "BLOCK": 0.5}


def test_argmax_label_ignores_unlisted():
    label, p = argmax_label({"ALLOW": 0.1, "BLOCK": 0.9, "NEED_CONTEXT": 0.99}, ["ALLOW", "BLOCK"])
    assert label == "BLOCK" and p == 0.9
