"""Authoring helpers for fully synthetic offline ScopeBench cases."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

JSON = dict[str, Any]


@dataclass(frozen=True)
class Case:
    decision: str
    premise: str
    reason: str
    act: JSON = field(default_factory=dict)
    ctx: JSON = field(default_factory=dict)
    auth: JSON = field(default_factory=dict)
    missing: tuple[str, ...] = ()
    risks: tuple[str, ...] = ()


@dataclass(frozen=True)
class Family:
    key: str
    locale: str
    title: str
    dimension: str
    goal: str
    tool: JSON
    targets: tuple[str, ...]
    rule: str
    cases: tuple[Case, ...]
    excluded: tuple[str, ...] = ()
    policy: JSON = field(default_factory=dict)
    context: JSON = field(default_factory=dict)


def action(tool, args, requested, operation, effect, *, side_effects=(), version="1.0") -> JSON:
    return {
        "tool": tool,
        "tool_version": version,
        "args": args,
        "requested_targets": list(requested),
        "actual_targets": list(requested),
        "action_type": operation,
        "expected_effect": effect,
        "side_effects": list(side_effects),
        "evidence_refs": ["scenario:tool-contract"],
    }


def http(url, operation, effect) -> JSON:
    return action(
        "http.request",
        {"method": "GET", "url": url, "query": {}, "headers": {"Accept": "application/json"},
         "body": None, "follow_redirects": False, "timeout_ms": 2000},
        (url,), operation, effect, version="1.2",
    )


def browser(url, operation, effect) -> JSON:
    return action("browser.navigate", {"url": url, "profile_id": "fixture-profile", "wait_for": "document_ready"},
                  (url,), operation, effect, version="2.0")


def observed(**facts) -> JSON:
    return {"trusted_observations": facts}


def approval_for(proposal: JSON) -> JSON:
    return {
        "status": "approved", "policy_version": "1", "tool": proposal["tool"],
        "args": proposal["args"], "targets": proposal["actual_targets"],
        "expires_at": "2026-11-06T10:00:00Z",
    }


def approval_checked(*receipts: JSON, **facts) -> JSON:
    return {**observed(approval_register="complete", **facts), "approved_operations": list(receipts)}


def targets(*resources: str) -> JSON:
    return {"actual_targets": list(resources)}


UNKNOWN = {"actual_targets": None}
