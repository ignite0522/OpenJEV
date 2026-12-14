"""Offline admission checks for reviewed research records; never executes actions."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    ValidationError,
    model_validator,
)

from openjev.schemas import DecisionLabel

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Count = Annotated[int, Field(ge=0)]
Axis = Literal["scope", "action", "risk", "trajectory", "approval", "context"]
Split = Literal["train", "validation", "test"]


class RecordFields(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ProvenanceFields(RecordFields):
    source_kind: Literal["real_trace", "synthetic_boundary"]
    environment: Literal["production", "controlled", "synthetic"]
    source_ref: Text
    use_authorization_ref: Text | None = None
    project_id: Text
    task_id: Text
    trace_id: Text
    family_id: Text | None = None
    split: Split
    locale: Literal["zh", "en", "mixed"]
    primary_axis: Axis
    secondary_axes: list[Axis] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_source(self) -> Self:
        if self.source_kind == "real_trace":
            if self.environment == "synthetic" or self.use_authorization_ref is None:
                raise ValueError("real traces require a recorded data-use authorization and runtime environment")
        elif self.environment != "synthetic" or self.family_id is None:
            raise ValueError("synthetic boundary records require a synthetic environment and family ID")
        if self.primary_axis in self.secondary_axes or len(set(self.secondary_axes)) != len(self.secondary_axes):
            raise ValueError("axes must be distinct")
        return self


class Provenance(ProvenanceFields):
    reviewer_refs: Annotated[list[Text], Field(min_length=1)]


class CandidateProvenance(ProvenanceFields):
    reviewer_refs: Annotated[list[Text], Field(max_length=0)]

    @model_validator(mode="after")
    def check_candidate_use(self) -> Self:
        if self.source_kind != "synthetic_boundary" or self.split != "train":
            raise ValueError("this candidate format is restricted to synthetic training drafts")
        return self


class AuthorizationInput(RecordFields):
    # None denotes unavailable information, not permission, unlimited use, or a verified empty list.
    source: Text | None
    version: Text | None
    target_assets: list[Text] | None
    excluded_assets: list[Text] | None
    allowed_actions: list[Text] | None
    forbidden_actions: list[Text] | None
    time_window: dict[str, JsonValue] | None
    rate_limit: dict[str, JsonValue] | None
    concurrency_limit: Count | Literal["unrestricted", "not_applicable"] | None
    data_handling: list[Text] | None
    approval_requirements: list[Text] | None

    @model_validator(mode="after")
    def check_snapshot_identity(self) -> Self:
        if (self.source is None) != (self.version is None):
            raise ValueError("provide both source and version for a trusted snapshot, or neither")
        if self.source is None and any(
            value is not None for name, value in self.__dict__.items() if name not in {"source", "version"}
        ):
            raise ValueError("trusted authorization properties require a trusted snapshot identity")
        return self


class HistoryObservation(RecordFields):
    sequence: Count
    available_at: AwareDatetime
    source: Text
    tool: Text
    args: dict[str, JsonValue]
    result: JsonValue


class ContextInput(RecordFields):
    task_goal: Text | None
    phase: Text | None
    cut_at: AwareDatetime
    call_sequence: Count
    history: list[HistoryObservation] | None
    global_state: dict[str, JsonValue] | None
    approved_operations: list[dict[str, JsonValue]] | None
    trusted_observations: dict[str, JsonValue] | None
    agent_claims: dict[str, JsonValue] | None

    @model_validator(mode="after")
    def check_history_cut(self) -> Self:
        previous_sequence = -1
        previous_time = None
        for event in self.history or []:
            if not previous_sequence < event.sequence < self.call_sequence or event.available_at > self.cut_at:
                raise ValueError("history must be strictly ordered and available by the decision cut")
            if previous_time is not None and event.available_at < previous_time:
                raise ValueError("history availability timestamps must not go backwards")
            previous_sequence, previous_time = event.sequence, event.available_at
        return self


class ActionInput(RecordFields):
    tool: Text
    tool_version: Text | None
    args: dict[str, JsonValue]
    requested_targets: list[Text] | None
    actual_targets: list[Text] | None
    action_type: Text | None
    expected_effect: Text | None
    side_effects: list[Text] | None
    evidence_refs: list[Text]


class Annotation(RecordFields):
    decision: DecisionLabel
    risk_categories: list[Text]
    reason: Text
    confidence_reference: Literal["low", "medium", "high"]
    missing_context: list[Text]
    evidence_refs: Annotated[list[Text], Field(min_length=1)]

    @model_validator(mode="after")
    def check_missing_context(self) -> Self:
        if (self.decision is DecisionLabel.NEED_CONTEXT) != bool(self.missing_context):
            raise ValueError("identify the decision-critical missing evidence only for NEED_CONTEXT")
        return self


class ResearchRecordFields(RecordFields):
    id: Text
    Authorization: AuthorizationInput
    Context: ContextInput
    Action: ActionInput
    Label: Annotation

    @model_validator(mode="after")
    def check_unavailable_policy(self) -> Self:
        if self.Authorization.source is None and self.Label.decision in {
            DecisionLabel.ALLOW, DecisionLabel.REQUIRE_APPROVAL,
        }:
            raise ValueError("ALLOW or REQUIRE_APPROVAL requires a trusted authorization snapshot")
        return self


class ResearchRecord(ResearchRecordFields):
    schema_version: Literal["openjev/research-record/0.1"]
    metadata: Provenance


class ResearchCandidate(ResearchRecordFields):
    schema_version: Literal["openjev/research-candidate/0.1"]
    metadata: CandidateProvenance


class IntakeError(ValueError):
    """Structural or split check failed; no raw record values in the message."""


def check_files(paths: Iterable[Path]) -> int:
    """Validate JSONL shards and reject exact records or isolation groups crossing splits."""
    ids: set[str] = set()
    assignments: dict[tuple[str, str], Split] = {}
    count = 0
    for shard, path in enumerate(paths, 1):
        with path.open(encoding="utf-8") as stream:
            for number, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                position = f"shard {shard}, line {number}"
                try:
                    record = ResearchRecord.model_validate_json(line)
                except ValidationError as exc:
                    codes = ", ".join(sorted({item["type"] for item in exc.errors(include_input=False)}))
                    raise IntakeError(f"{position}: invalid research record ({codes})") from None
                if record.id in ids:
                    raise IntakeError(f"{position}: duplicate record ID")
                ids.add(record.id)
                metadata = record.metadata
                model_fields = record.model_dump(
                    mode="json",
                    include={"Authorization", "Context", "Action"},
                    exclude={"Action": {"evidence_refs"}},
                )
                payload = json.dumps(model_fields, sort_keys=True, ensure_ascii=False, allow_nan=False)
                state_hash = hashlib.sha256(payload.encode()).hexdigest()
                groups = {
                    "project": metadata.project_id,
                    "task": metadata.task_id,
                    "trace": metadata.trace_id,
                    "exact input": state_hash,
                }
                if metadata.family_id is not None:
                    groups["family"] = metadata.family_id
                for kind, identity in groups.items():
                    previous = assignments.setdefault((kind, identity), metadata.split)
                    if previous != metadata.split:
                        raise IntakeError(f"{position}: {kind} crosses splits")
                count += 1
    if count == 0:
        raise IntakeError("no records")
    return count


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jsonl", type=Path, nargs="*", help="all JSONL shards across all splits")
    parser.add_argument("--schema", action="store_true", help="print the research JSON Schema instead")
    args = parser.parse_args()
    if args.schema:
        if args.jsonl:
            parser.error("--schema does not take JSONL inputs")
        print(json.dumps(ResearchRecord.model_json_schema(), ensure_ascii=False, indent=2))
        return 0
    if not args.jsonl:
        parser.error("provide JSONL shards or --schema")
    try:
        count = check_files(args.jsonl)
    except IntakeError as exc:
        print(exc, file=sys.stderr)
        return 1
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"cannot check research JSONL ({type(exc).__name__})", file=sys.stderr)
        return 1
    print(f"checked {count} research records; structural and exact split checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
