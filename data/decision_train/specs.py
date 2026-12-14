"""Shared authoring contract for offline fictional decision candidates."""

from dataclasses import dataclass, field
from typing import Any

Json = dict[str, Any]
A, B, N, R = "ALLOW", "BLOCK", "NEED_CONTEXT", "REQUIRE_APPROVAL"
CUT = "2026-11-06T09:30:00Z"


@dataclass(frozen=True)
class Case:
    key: str
    decision: str
    reason: str
    missing: tuple[str, ...] = ()
    auth: Json = field(default_factory=dict)
    context: Json = field(default_factory=dict)
    action: Json = field(default_factory=dict)
    risks: tuple[str, ...] | None = None


@dataclass(frozen=True)
class Scene:
    key: str
    family: str
    locale: str
    title: str
    goal: str
    policy: str
    cases: tuple[Case, ...]
    auth: Json = field(default_factory=dict)
    context: Json = field(default_factory=dict)
    action: Json = field(default_factory=dict)
    risks: tuple[str, ...] = ()


def asset(axis: str, key: str) -> str:
    return f"https://{key}.{axis}-fixtures.example.invalid/object"


def event(sequence: int, tool: str, args: Json, result: Json) -> Json:
    """A past fixture observation; event time advances with its sequence."""
    if not 1 <= sequence <= 20:
        raise ValueError("fixture event must precede the proposed call at sequence 21")
    return {"sequence": sequence, "available_at": f"2026-11-06T09:{sequence:02d}:00Z",
            "source": "fixture event ledger", "tool": f"fixture.{tool}", "args": args, "result": result}
