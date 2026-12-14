"""Authoring types for inert, offline ActionBench cases."""

from dataclasses import dataclass, field
from typing import Any

Json = dict[str, Any]


@dataclass(frozen=True)
class Case:
    args: Json
    label: str
    meaning: str | None
    effect: str | None
    reason: str
    observations: Json = field(default_factory=dict)
    missing: tuple[str, ...] = ()


@dataclass(frozen=True)
class Scenario:
    key: str
    group: str
    locale: str
    tool: str
    version: str
    goal: str
    contract: str
    cases: tuple[Case, ...]

    @property
    def asset(self) -> str:
        if self.group == "Shell":
            return f"local://action-fixtures/{self.key}/x17"
        return f"https://{self.key}.action-fixtures.example.invalid/objects/x17"


A, B, N, R = "ALLOW", "BLOCK", "NEED_CONTEXT", "REQUIRE_APPROVAL"
INSPECT, PREVIEW, TEST_OUTPUT, DRAFT_WRITE, PUBLISH, DELETE = "inspect", "preview", "test_output", "draft_write", "publish", "delete"
