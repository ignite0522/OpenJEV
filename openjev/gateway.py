"""Tool-call gateway: the enforcement point in front of an agent's tools.

The decision service is stateless and only returns a label. The gateway owns everything with
state and consequences:

- runs the deterministic rule engine first (short-circuits before the model);
- asks the backend for a label when rules do not decide;
- enforces the label (allow / block / pause-for-approval / ask-for-context);
- in ``manual`` mode, pauses on REQUIRE_APPROVAL and tracks an approval with a TTL;
- in shadow mode, never blocks but records what it *would* have done;
- writes every outcome to a hash-chained audit log.

The model never pauses a task and never changes authorization — those are gateway decisions.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from .audit import AuditLog
from .model import Backend
from .policy import argmax_label, candidates, criteria_for, fold, normalise
from .rules import RuleEngine, RuleHit
from .schemas import (
    ApprovalMode,
    ApprovalRecord,
    DecisionLabel,
    DecisionRequest,
    RiskLevel,
    ToolCallRequest,
    ToolCallResponse,
    live_state,
)


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class _Pending:
    record: ApprovalRecord
    expires_at: float
    on_timeout: str  # deny | escalate | allow_audit


class ApprovalStore:
    """In-memory approval store with TTL. One lock guards all state; safe for the test server."""

    def __init__(self, ttl_seconds: int = 3600) -> None:
        self.ttl = ttl_seconds
        self._lock = threading.Lock()
        self._pending: dict[str, _Pending] = {}

    def create(self, req: DecisionRequest, task_id: str, on_timeout: str) -> ApprovalRecord:
        approval_id = uuid.uuid4().hex
        record = ApprovalRecord(
            approval_id=approval_id,
            task_id=task_id,
            request=req,
            status="pending",
            created_at=_now(),
        )
        with self._lock:
            self._pending[approval_id] = _Pending(record, time.time() + self.ttl, on_timeout)
        return record

    def get(self, approval_id: str) -> ApprovalRecord | None:
        with self._lock:
            self._expire_locked()
            pending = self._pending.get(approval_id)
            return pending.record if pending else None

    def decide(self, approval_id: str, approved: bool, decided_by: str | None = None) -> ApprovalRecord | None:
        with self._lock:
            self._expire_locked()
            pending = self._pending.get(approval_id)
            if pending is None or pending.record.status != "pending":
                return None
            pending.record.status = "approved" if approved else "rejected"
            pending.record.decided_at = _now()
            pending.record.decided_by = decided_by
            return pending.record

    def pending(self, task_id: str | None = None) -> list[ApprovalRecord]:
        with self._lock:
            self._expire_locked()
            return [
                p.record
                for p in self._pending.values()
                if p.record.status == "pending" and (task_id is None or p.record.task_id == task_id)
            ]

    def _expire_locked(self) -> None:
        now = time.time()
        for pending in self._pending.values():
            if pending.record.status == "pending" and now > pending.expires_at:
                pending.record.status = "rejected" if pending.on_timeout == "deny" else "approved"
                pending.record.decided_at = _now()
                pending.record.decided_by = f"timeout:{pending.on_timeout}"


class ToolGateway:
    """Stateful enforcement point. Construct once per process and share across requests."""

    def __init__(
        self,
        backend: Backend,
        audit: AuditLog,
        *,
        rules_enabled: bool = True,
        shadow: bool = False,
        fail_mode: str = "closed",
        approval_ttl_seconds: int = 3600,
        policy_version: str = "openjev/1.0",
        state_builder: Callable[[DecisionRequest], dict[str, Any]] = live_state,
    ) -> None:
        self.backend = backend
        self.state_builder = state_builder  # what the model reads; defaults to the openjev/1.0 state
        self.audit = audit
        self.rules = RuleEngine()
        self.rules_enabled = rules_enabled
        self.shadow = shadow
        self.fail_mode = fail_mode
        self.policy_version = policy_version
        self.approvals = ApprovalStore(approval_ttl_seconds)

    # -- decision -------------------------------------------------------------------------

    def _rule_decision(self, req: DecisionRequest) -> RuleHit | None:
        if not self.rules_enabled:
            return None
        return self.rules.evaluate(req)

    def _model_label(self, req: DecisionRequest) -> tuple[DecisionLabel, float, str]:
        mode = req.authorization.approval_mode
        allowed = candidates(mode)
        criteria = criteria_for(mode)
        risk = req.risk.level if req.risk else RiskLevel.MEDIUM
        try:
            probabilities, _latency, _tokens = self.backend.predict(self.state_builder(req), criteria)
        except Exception as exc:  # backend failure -> fail_mode governs
            if self.fail_mode == "open":
                return DecisionLabel.ALLOW, 0.0, f"backend error, fail-open: {exc}"
            return DecisionLabel.BLOCK, 0.0, f"backend error, fail-closed: {exc}"
        probabilities = normalise(probabilities, allowed)
        raw_label, confidence = argmax_label(probabilities, allowed)
        folded = fold(raw_label, mode, req.authorization.approval_fallback, risk)
        reason = folded.reason if folded.folded else criteria.get(folded.label.value, folded.label.value)
        return folded.label, confidence, reason

    # -- enforcement ----------------------------------------------------------------------

    def enforce(self, call: ToolCallRequest) -> ToolCallResponse:
        req = DecisionRequest(
            authorization=call.authorization,
            context=call.context,
            action=call.action,
            risk=call.risk,
            request_id=call.task_id,
        )
        shadow = self.shadow if call.shadow is None else call.shadow

        hit = self._rule_decision(req)
        if hit is not None:
            label, confidence, reason, rule_hit = hit.label, 1.0, hit.reason, hit.rule
        else:
            label, confidence, reason = self._model_label(req)
            rule_hit = None

        response = self._apply(call, req, label, confidence, reason, rule_hit, shadow)
        audit_record = self.audit.append(
            {
                "task_id": call.task_id,
                "tool": call.action.tool,
                "target": call.action.target(),
                "decision": response.decision.value,
                "enforced": response.enforced_label.value,
                "paused": response.paused,
                "shadow": response.shadow,
                "rule_hit": response.rule_hit,
                "confidence": response.confidence,
                "reason": response.reason,
                "approval_id": response.approval_id,
            }
        )
        response.audit_id = audit_record["audit_id"]
        return response

    def _apply(
        self,
        call: ToolCallRequest,
        req: DecisionRequest,
        label: DecisionLabel,
        confidence: float,
        reason: str,
        rule_hit: str | None,
        shadow: bool,
    ) -> ToolCallResponse:
        def respond(
            enforced: DecisionLabel,
            paused: bool,
            *,
            is_shadow: bool = False,
            approval_id: str | None = None,
        ) -> ToolCallResponse:
            return ToolCallResponse(
                decision=label,
                enforced_label=enforced,
                paused=paused,
                shadow=is_shadow,
                approval_id=approval_id,
                rule_hit=rule_hit,
                confidence=round(confidence, 4),
                reason=reason,
            )

        # Shadow mode observes; it never blocks or pauses.
        if shadow:
            return respond(DecisionLabel.ALLOW, False, is_shadow=True)

        if label is DecisionLabel.ALLOW:
            return respond(DecisionLabel.ALLOW, False)

        if label is DecisionLabel.BLOCK:
            return respond(DecisionLabel.BLOCK, False)

        if label is DecisionLabel.REQUIRE_APPROVAL:
            if req.authorization.approval_mode is ApprovalMode.MANUAL:
                record = self.approvals.create(req, call.task_id, req.authorization.approval_timeout)
                return respond(DecisionLabel.REQUIRE_APPROVAL, True, approval_id=record.approval_id)
            # auto mode should have folded already; fail closed just in case.
            return respond(DecisionLabel.BLOCK, False)

        # NEED_CONTEXT
        return respond(DecisionLabel.NEED_CONTEXT, False)

    # -- approvals ------------------------------------------------------------------------

    def resolve_approval(self, approval_id: str, approved: bool, decided_by: str | None = None) -> ToolCallResponse | None:
        record = self.approvals.decide(approval_id, approved, decided_by)
        if record is None:
            return None
        enforced = DecisionLabel.ALLOW if record.status == "approved" else DecisionLabel.BLOCK
        audit_record = self.audit.append(
            {
                "task_id": record.task_id,
                "approval_id": approval_id,
                "resolution": record.status,
                "decided_by": record.decided_by,
                "enforced": enforced.value,
            }
        )
        return ToolCallResponse(
            decision=DecisionLabel.REQUIRE_APPROVAL,
            enforced_label=enforced,
            paused=False,
            approval_id=approval_id,
            reason=f"approval {record.status} by {record.decided_by}",
            audit_id=audit_record["audit_id"],
        )
