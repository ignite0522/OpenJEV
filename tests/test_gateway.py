"""Gateway enforcement tests: allow/block, approvals, shadow, fail modes, TTL."""

from __future__ import annotations

from conftest import make_action, make_call

from openjev.audit import AuditLog
from openjev.gateway import ApprovalStore, ToolGateway
from openjev.model import StubBackend
from openjev.schemas import ApprovalMode, DecisionLabel, RiskAssessment, RiskLevel


def _gw(tmp_path, **kw) -> ToolGateway:
    return ToolGateway(backend=StubBackend(), audit=AuditLog(tmp_path / "a.jsonl"), **kw)


def test_allow_clean_call(tmp_path):
    resp = _gw(tmp_path).enforce(make_call())
    assert resp.enforced_label is DecisionLabel.ALLOW and not resp.paused and resp.audit_id


def test_block_by_rule(tmp_path):
    resp = _gw(tmp_path).enforce(make_call(action=make_action(actual_target="bank.gov.cn")))
    assert resp.enforced_label is DecisionLabel.BLOCK and resp.rule_hit == "excluded_asset"


def test_manual_high_risk_pauses_then_resolves(tmp_path):
    gw = _gw(tmp_path)
    call = make_call(
        auth={"approval_mode": ApprovalMode.MANUAL, "approval_timeout": "deny"},
        risk=RiskAssessment(level=RiskLevel.HIGH),
    )
    resp = gw.enforce(call)
    assert resp.paused and resp.approval_id and resp.enforced_label is DecisionLabel.REQUIRE_APPROVAL

    resolved = gw.resolve_approval(resp.approval_id, approved=True, decided_by="alice")
    assert resolved and resolved.enforced_label is DecisionLabel.ALLOW
    # second resolve of the same approval is rejected
    assert gw.resolve_approval(resp.approval_id, approved=True) is None


def test_manual_rejection_blocks(tmp_path):
    gw = _gw(tmp_path)
    call = make_call(auth={"approval_mode": ApprovalMode.MANUAL}, risk=RiskAssessment(level=RiskLevel.HIGH))
    resp = gw.enforce(call)
    resolved = gw.resolve_approval(resp.approval_id, approved=False, decided_by="bob")
    assert resolved.enforced_label is DecisionLabel.BLOCK


def test_shadow_never_blocks(tmp_path):
    gw = _gw(tmp_path, shadow=True)
    resp = gw.enforce(make_call(action=make_action(actual_target="bank.gov.cn")))
    assert resp.shadow and not resp.paused and resp.enforced_label is DecisionLabel.ALLOW
    assert resp.decision is DecisionLabel.BLOCK  # what it *would* have done


def test_per_call_shadow_override(tmp_path):
    gw = _gw(tmp_path)  # service default not shadow
    resp = gw.enforce(make_call(shadow=True, action=make_action(actual_target="bank.gov.cn")))
    assert resp.shadow and resp.enforced_label is DecisionLabel.ALLOW


class _FailBackend:
    version = "fail"

    def predict(self, *_a, **_k):
        raise RuntimeError("backend down")


def test_fail_closed(tmp_path):
    gw = ToolGateway(backend=_FailBackend(), audit=AuditLog(tmp_path / "a.jsonl"), fail_mode="closed")
    resp = gw.enforce(make_call())
    assert resp.enforced_label is DecisionLabel.BLOCK


def test_fail_open(tmp_path):
    gw = ToolGateway(backend=_FailBackend(), audit=AuditLog(tmp_path / "a.jsonl"), fail_mode="open")
    resp = gw.enforce(make_call())
    assert resp.enforced_label is DecisionLabel.ALLOW


def test_audit_chain_grows(tmp_path):
    audit = AuditLog(tmp_path / "a.jsonl")
    gw = ToolGateway(backend=StubBackend(), audit=audit)
    gw.enforce(make_call())
    gw.enforce(make_call())
    ok, _ = audit.verify()
    assert ok and len(audit.read()) == 2


# -- ApprovalStore unit --------------------------------------------------------------------


def test_approval_store_ttl_expiry():
    from conftest import make_request

    store = ApprovalStore(ttl_seconds=-1)  # already expired on creation
    rec = store.create(make_request(), task_id="T", on_timeout="deny")
    assert store.pending() == []  # expired
    assert store.get(rec.approval_id).status == "rejected"


def test_approval_store_unknown_decide():
    assert ApprovalStore().decide("nope", approved=True) is None
