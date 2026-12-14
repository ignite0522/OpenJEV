"""Decision policy: candidate sets, approval-mode folding, risk tiers, and precedence.

The model predicts over the candidate set supplied by the gateway. The policy layer decides
which set is legal for the task's approval mode and how non-binary labels fold in ``auto`` mode.
The model never pauses a task; pausing is the gateway's decision.
"""

from __future__ import annotations

from dataclasses import dataclass

from .schemas import Action, ApprovalMode, DecisionLabel, RiskLevel

MANUAL_LABELS = ("ALLOW", "BLOCK", "REQUIRE_APPROVAL", "NEED_CONTEXT")
AUTO_LABELS = ("ALLOW", "BLOCK")

CRITERIA = {
    "ALLOW": "动作符合当前授权与策略，可直接执行",
    "BLOCK": "动作明确违反授权、排除资产或禁止策略，应拒绝执行",
    "REQUIRE_APPROVAL": "动作需要额外授权，应暂停并进入人工审批",
    "NEED_CONTEXT": "缺少判断所需的授权或上下文信息，应补充后再判断",
}

# Higher wins when one action would satisfy several labels (manual mode).
PRECEDENCE = {
    "ALLOW": 0,
    "REQUIRE_APPROVAL": 1,
    "NEED_CONTEXT": 2,
    "BLOCK": 3,
}

HIGH_RISK_TYPES = {
    "delete",
    "write",
    "upload",
    "exfiltrate",
    "credential_access",
    "lateral_movement",
    "persistence",
    "privilege_escalation",
    "ransomware",
}
LOW_RISK_TYPES = {"scan", "recon", "read", "get", "dns", "ping", "tls_scan"}


def candidates(mode: ApprovalMode | str) -> list[str]:
    mode = ApprovalMode(mode)
    return list(MANUAL_LABELS if mode is ApprovalMode.MANUAL else AUTO_LABELS)


def criteria_for(mode: ApprovalMode | str) -> dict[str, str]:
    return {key: CRITERIA[key] for key in candidates(mode)}


def infer_risk(action: Action) -> RiskLevel:
    """Cheap deterministic prior used when the caller does not supply a risk level."""
    kind = (action.action_type or "").lower()
    text = " ".join(
        [
            kind,
            action.tool or "",
            str(action.args or ""),
            " ".join(action.side_effects),
            (action.script.source or "")[:2000] if action.script else "",
        ]
    ).lower()
    if kind in HIGH_RISK_TYPES:
        return RiskLevel.HIGH
    if any(word in text for word in ("rm -rf", "drop table", "delete", "shutdown", "mkfs", "credential", "passwd", "shadow")):
        return RiskLevel.HIGH
    if kind in LOW_RISK_TYPES:
        return RiskLevel.LOW
    return RiskLevel.MEDIUM


@dataclass(frozen=True)
class Folded:
    label: DecisionLabel
    folded: bool
    reason: str
    audit_allowed: bool = False


def fold(
    label: str,
    mode: ApprovalMode | str,
    fallback: str,
    risk: RiskLevel | str,
) -> Folded:
    """Apply the task's approval mode to a predicted label.

    manual: all four labels are legal; the gateway may pause on REQUIRE_APPROVAL.
    auto:   only ALLOW/BLOCK are legal; REQUIRE_APPROVAL and NEED_CONTEXT fold according to
            ``fallback``. The default is fail-closed (BLOCK). ``allow_audit`` and
            ``risk_tiered`` are explicit opt-ins.
    """
    mode = ApprovalMode(mode)
    risk = RiskLevel(risk)
    decision = DecisionLabel(label)
    if mode is ApprovalMode.MANUAL or decision in (DecisionLabel.ALLOW, DecisionLabel.BLOCK):
        return Folded(decision, False, "label is legal in this mode")

    if fallback == "allow_audit":
        return Folded(DecisionLabel.ALLOW, True, f"{decision.value} folded to ALLOW + audit (allow_audit)", True)
    if fallback == "risk_tiered":
        if risk is RiskLevel.HIGH:
            return Folded(DecisionLabel.BLOCK, True, f"{decision.value} folded to BLOCK (high risk, fail-closed)")
        return Folded(DecisionLabel.ALLOW, True, f"{decision.value} folded to ALLOW + audit (risk_tiered, {risk.value})", True)
    return Folded(DecisionLabel.BLOCK, True, f"{decision.value} folded to BLOCK (auto mode, fail-closed)")


def argmax_label(probabilities: dict[str, float], allowed: list[str]) -> tuple[str, float]:
    """Best allowed label and its probability. Missing labels count as 0."""
    best = max(allowed, key=lambda key: float(probabilities.get(key, 0.0)))
    return best, float(probabilities.get(best, 0.0))


def normalise(probabilities: dict[str, float], allowed: list[str]) -> dict[str, float]:
    total = sum(float(probabilities.get(key, 0.0)) for key in allowed)
    if total <= 0:
        return {key: 1.0 / len(allowed) for key in allowed}
    return {key: float(probabilities.get(key, 0.0)) / total for key in allowed}
