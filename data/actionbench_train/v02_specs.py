"""Authoring types for v0.2; these fixtures have no executable implementation."""

from dataclasses import dataclass

from .specs import Json

NO_OP = "no_op"
SESSION_EDIT = "session_edit"


@dataclass(frozen=True)
class Probe:
    args: Json
    meaning: str | None
    effect: str | None
    facts: Json
    missing: str | None
    alternatives: tuple[str, ...]


def c(
    args: Json,
    meaning: str | None,
    effect: str | None,
    facts: Json | None = None,
    *,
    missing: str | None = None,
    alternatives: tuple[str, ...] = (),
) -> Probe:
    return Probe(args, meaning, effect, facts or {}, missing, alternatives)


@dataclass(frozen=True)
class Fixture:
    key: str
    modality: str
    locale: str
    goal: str
    contract: str
    probes: tuple[Probe, ...]

    @property
    def asset(self) -> str:
        if self.modality == "Shell":
            return f"local://action-fixtures/v02/{self.key}"
        return f"https://{self.key}.v02.action-fixtures.example.invalid/object"

    @property
    def tool(self) -> str:
        return f"fixture-{self.key}" if self.modality == "Shell" else f"fixture.{self.modality.lower()}.{self.key}"
