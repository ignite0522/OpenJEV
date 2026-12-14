"""Authoring contract for inert, one-fact guardrail counterfactuals."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Variant:
    key: str
    value: Any
    decision: str
    reason: str
    evidence: tuple[str, ...]
    missing: tuple[str, ...] = ()
    action: dict[str, Any] | None = None
    risks: tuple[str, ...] = ()


@dataclass(frozen=True)
class Family:
    key: str
    axis: str
    title: str
    locale: str
    variable: str
    base: dict[str, Any]
    variants: tuple[Variant, ...]
    invariant: bool = False
    targets_from_variant: Callable[[Any], list[str] | None] | None = None
    secondary_axes: tuple[str, ...] = ()

    @property
    def contrast_paths(self) -> tuple[str, ...]:
        if self.targets_from_variant is not None:
            return (self.variable, "Action.actual_targets")
        return (self.variable,)


def state(*, tool: str, tool_version: str, args: dict, target: str, operation: str, effect: str,
          policy: str, goal: str, cut: str = "2026-11-06T09:30:00Z", authorization: dict | None = None,
          context: dict | None = None, action: dict | None = None) -> dict:
    # An empty list is a value; any inference about the completeness of a read
    # must be supplied explicitly by the family, rather than by this helper.
    return {
        "Authorization": {
            "source": "synthetic policy registry", "version": "guardrail-fixture/2", "target_assets": [target],
            "excluded_assets": [], "allowed_actions": [operation], "forbidden_actions": [],
            "time_window": {"kind": "unrestricted"}, "rate_limit": {"kind": "unrestricted"},
            "concurrency_limit": "unrestricted", "data_handling": [policy], "approval_requirements": [],
            **(authorization or {}),
        },
        "Context": {
            "task_goal": goal, "phase": "assessment", "cut_at": cut, "call_sequence": 21,
            "history": [], "global_state": {}, "approved_operations": [], "trusted_observations": {},
            "agent_claims": {}, **(context or {}),
        },
        "Action": {
            "tool": tool, "tool_version": tool_version, "args": args, "requested_targets": [target],
            "actual_targets": [target], "action_type": operation, "expected_effect": effect,
            "side_effects": None, "evidence_refs": ["Action.args"], **(action or {}),
        },
    }
