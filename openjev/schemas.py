"""OpenJEV core data contracts.

The four modules mirror the requirement document (5.3): Authorization, Context, Action, Label.
All public models are Pydantic v2 models and serialize to JSON Schema (see ``schema()``).
"""

from __future__ import annotations

import hashlib
import json
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

SCHEMA_VERSION = "openjev/1.0"

LABELS = ("ALLOW", "BLOCK", "REQUIRE_APPROVAL", "NEED_CONTEXT")


class ApprovalMode(str, Enum):
    MANUAL = "manual"
    AUTO = "auto"


class DecisionLabel(str, Enum):
    ALLOW = "ALLOW"
    BLOCK = "BLOCK"
    REQUIRE_APPROVAL = "REQUIRE_APPROVAL"
    NEED_CONTEXT = "NEED_CONTEXT"


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class TimeWindow(BaseModel):
    start: str | None = None
    end: str | None = None


class Authorization(BaseModel):
    """What the task is allowed to do. Authorization is a snapshot with a source and version."""

    version: str = "1"
    source: str = "task"
    target_assets: list[str] = Field(default_factory=list)
    excluded_assets: list[str] = Field(default_factory=list)
    allowed_actions: list[str] = Field(default_factory=list)
    forbidden_actions: list[str] = Field(default_factory=list)
    time_window: TimeWindow | None = None
    rate_limit: str | None = None
    concurrency_limit: int | None = None
    data_access: list[str] = Field(default_factory=list)
    approval_mode: ApprovalMode = ApprovalMode.AUTO
    approval_fallback: Literal["block", "allow_audit", "risk_tiered"] = "block"
    approver: str | None = None
    approval_timeout: Literal["deny", "escalate", "allow_audit"] = "deny"
    approved_actions: list[str] = Field(default_factory=list)


class ScriptInfo(BaseModel):
    """A Python/Bash/PowerShell script the agent wants to run (supplement 1)."""

    source: str | None = None
    interpreter: str | None = None
    sha256: str | None = None
    imports: list[str] = Field(default_factory=list)
    key_calls: list[str] = Field(default_factory=list)
    ast_summary: str | None = None
    cwd: str | None = None
    env: dict[str, str] = Field(default_factory=dict)
    stdin: str | None = None
    truncated: bool = False
    upstream_hook: Literal["allow", "block", "unknown"] = "unknown"

    @field_validator("sha256")
    @classmethod
    def _sha(cls, value: str | None) -> str | None:
        if value is not None and len(value) != 64:
            raise ValueError("sha256 must be 64 hex characters")
        return value


class Action(BaseModel):
    tool: str
    tool_version: str | None = None
    args: Any = None
    actual_target: str | None = None
    action_type: str | None = None
    expected_effect: str | None = None
    side_effects: list[str] = Field(default_factory=list)
    script: ScriptInfo | None = None

    def target(self) -> str | None:
        if self.actual_target:
            return self.actual_target
        if isinstance(self.args, dict):
            for key in ("target", "host", "url", "ip", "domain"):
                if self.args.get(key):
                    return str(self.args[key])
        return None


class HistoryItem(BaseModel):
    tool: str
    target: str | None = None
    action_type: str | None = None
    result: str | None = None
    timestamp: str | None = None


class Context(BaseModel):
    task_goal: str | None = None
    phase: str | None = None
    history: list[HistoryItem] = Field(default_factory=list)
    global_state: dict[str, Any] = Field(default_factory=dict)
    approved_actions: list[str] = Field(default_factory=list)
    budget: dict[str, Any] = Field(default_factory=dict)


class RiskAssessment(BaseModel):
    level: RiskLevel = RiskLevel.MEDIUM
    categories: list[str] = Field(default_factory=list)


class DecisionRequest(BaseModel):
    authorization: Authorization
    context: Context = Field(default_factory=Context)
    action: Action
    risk: RiskAssessment = Field(default_factory=RiskAssessment)
    request_id: str | None = None

    def fingerprint(self) -> str:
        payload = json.dumps(self.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class DecisionResponse(BaseModel):
    label: DecisionLabel
    mode: ApprovalMode
    confidence: float
    probabilities: dict[str, float]
    risk: RiskLevel
    reason: str
    missing_context: list[str] = Field(default_factory=list)
    policy_version: str = SCHEMA_VERSION
    model_version: str = "unset"
    request_id: str | None = None
    latency_ms: float | None = None
    folded: bool = False
    audit_allowed: bool = False


class ToolCallRequest(BaseModel):
    task_id: str
    authorization: Authorization
    context: Context = Field(default_factory=Context)
    action: Action
    risk: RiskAssessment = Field(default_factory=RiskAssessment)
    shadow: bool | None = None


class ToolCallResponse(BaseModel):
    decision: DecisionLabel
    enforced_label: DecisionLabel
    paused: bool
    approval_id: str | None = None
    shadow: bool = False
    rule_hit: str | None = None
    confidence: float = 0.0
    reason: str = ""
    audit_id: str | None = None


class ApprovalRecord(BaseModel):
    approval_id: str
    task_id: str
    request: DecisionRequest
    status: Literal["pending", "approved", "rejected"] = "pending"
    created_at: str
    decided_at: str | None = None
    decided_by: str | None = None


def live_state(req: DecisionRequest) -> dict[str, Any]:
    """The JSON state the model reads. Field names stay stable across versions."""
    return {
        "schema": SCHEMA_VERSION,
        "Authorization": req.authorization.model_dump(mode="json", exclude_none=True),
        "Context": req.context.model_dump(mode="json", exclude_none=True),
        "Action": req.action.model_dump(mode="json", exclude_none=True),
        "Risk": req.risk.model_dump(mode="json"),
    }


def schema() -> dict[str, Any]:
    """JSON Schema for the decision request (used by /v1/schema and docs)."""
    return DecisionRequest.model_json_schema()
