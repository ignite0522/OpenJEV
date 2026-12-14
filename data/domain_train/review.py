"""Local blind-review worksheets and disagreement reports; never approves or exports data."""

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

from openjev.research_data import ResearchCandidate
from openjev.schemas import DecisionLabel

from .v02.build import ACTION_FIELDS, AXES, STATE_FIELDS, encode, precall, resolve

DECISIONS = {label.value for label in DecisionLabel}
FIELDS = {"review_id", "state_sha256", "decision", "evidence_fields", "missing_context", "reason"}


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _rows(data: bytes):
    for number, line in enumerate(data.decode("utf-8").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        if not isinstance(row, dict):
            raise ValueError(f"line {number}: expected a JSON object")
        yield row


def blind_inputs(data: bytes) -> dict[str, dict]:
    result = {}
    for row in _rows(data):
        if set(row) != {"review_id", "precall"}:
            raise ValueError("not a blind pre-call packet")
        record_id, view = row["review_id"], row["precall"]
        if (not isinstance(record_id, str) or not record_id or record_id in result
                or not isinstance(view, dict) or set(view) != STATE_FIELDS
                or not isinstance(view["Action"], dict) or set(view["Action"]) != ACTION_FIELDS):
            raise ValueError("invalid or duplicate blind row")
        result[record_id] = view
    if not result:
        raise ValueError("empty blind packet")
    return result


def worksheet(blind_path: Path) -> list[dict]:
    return [{"review_id": record_id, "state_sha256": _digest(encode(view).encode()),
             "decision": None, "reason": "", "evidence_fields": [], "missing_context": []}
            for record_id, view in blind_inputs(blind_path.read_bytes()).items()]


def _valid_paths(values, view: dict) -> bool:
    if not isinstance(values, list) or not all(isinstance(path, str) and path for path in values):
        return False
    if len(set(values)) != len(values):
        return False
    for path in values:
        try:
            resolve(view, path)
        except (ValueError, IndexError, KeyError, TypeError):
            return False
    return True


def _opinions(path: Path, blind: dict[str, dict]) -> dict[str, dict]:
    result, seen = {}, set()
    for row in _rows(path.read_bytes()):
        record_id = row.get("review_id")
        if set(row) != FIELDS or not isinstance(record_id, str) or record_id not in blind or record_id in seen:
            raise ValueError("invalid, foreign, or duplicate review ID")
        seen.add(record_id)
        view = blind[record_id]
        if row["state_sha256"] != _digest(encode(view).encode()):
            raise ValueError(f"{record_id}: worksheet does not match this pre-call state")
        decision, reason = row["decision"], row["reason"]
        evidence, missing = row["evidence_fields"], row["missing_context"]
        if decision is None and reason == "" and evidence == [] and missing == []:
            continue  # untouched worksheet row
        if (not isinstance(decision, str) or decision not in DECISIONS | {"ABSTAIN"}
                or not isinstance(reason, str) or not reason.strip()
                or not _valid_paths(evidence, view) or not _valid_paths(missing, view)
                or (decision in DECISIONS and not evidence) or (decision == "NEED_CONTEXT") != bool(missing)):
            raise ValueError(f"{record_id}: invalid decision, reason, or visible evidence")
        result[record_id] = {"decision": decision, "reason": reason.strip(),
                             "evidence_fields": evidence, "missing_context": missing}
    return result


def _report_status(draft: str, opinions: list[dict]) -> str:
    labels = {opinion["decision"] for opinion in opinions}
    if "ABSTAIN" in labels:
        return "reviewer_concern"
    if len(labels) > 1:
        return "reviewer_disagreement"
    if labels and draft not in labels:
        return "draft_disagreement"
    if len(opinions) < 2:
        return "pending"
    if len({tuple(sorted(opinion["missing_context"])) for opinion in opinions}) > 1:
        return "missing_evidence_disagreement"
    return "agree_for_adjudication"


def compare(release: Path, axis: str, reviews: list[tuple[str, Path]]) -> dict:
    if axis not in AXES:
        raise ValueError("unknown dataset axis")
    aliases = {alias for alias, _ in reviews}
    if (len(aliases) != len(reviews) or any(not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", alias) for alias in aliases)
            or len({path.resolve() for _, path in reviews}) != len(reviews)):
        raise ValueError("each review must have a distinct alias and file")
    manifest = json.loads((release / "manifest.json").read_bytes())
    if manifest.get("intended_use") != "offline_review_only":
        raise ValueError("not an OpenJEV review release")

    def payload(name):
        data = (release / name).read_bytes()
        if _digest(data) != manifest["files_sha256"][name]:
            raise ValueError(f"release digest mismatch: {name}")
        return data

    blind = blind_inputs(payload(f"blind/{axis}.review.jsonl"))
    drafts = {}
    for raw in _rows(payload(f"candidates/{axis}.candidate.jsonl")):
        row = ResearchCandidate.model_validate_json(encode(raw))
        if row.metadata.primary_axis != axis or row.id in drafts or blind.get(row.id) != precall(row):
            raise ValueError("draft did not match the bound blind packet")
        drafts[row.id] = row.Label.decision.value
    if set(drafts) != set(blind):
        raise ValueError("draft and blind row IDs differ")
    ballots = {alias: _opinions(path, blind) for alias, path in reviews}
    rows = []
    for record_id, draft in drafts.items():
        votes = {alias: marks[record_id] for alias, marks in ballots.items() if record_id in marks}
        rows.append({"review_id": record_id, "draft_decision": draft, "reviews": votes,
                     "status": _report_status(draft, list(votes.values()))})
    return {"release": manifest["release"], "axis": axis, "status": "comparison_only_not_admitted",
            "counts": dict(Counter(row["status"] for row in rows)), "rows": rows}


def _review_arg(text: str) -> tuple[str, Path]:
    alias, separator, path = text.partition("=")
    if not alias or not separator or not path:
        raise argparse.ArgumentTypeError("reviews use alias=/path/to/filled.jsonl")
    return alias, Path(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    form = commands.add_parser("worksheet", help="emit a blank form from a blind JSONL only")
    form.add_argument("blind", type=Path)
    report = commands.add_parser("compare", help="compare forms to the frozen packet; does not change it")
    report.add_argument("release", type=Path)
    report.add_argument("axis", choices=AXES)
    report.add_argument("--review", type=_review_arg, action="append", default=[])
    args = parser.parse_args()
    try:
        if args.command == "worksheet":
            for row in worksheet(args.blind):
                print(encode(row))
        else:
            print(json.dumps(compare(args.release, args.axis, args.review), ensure_ascii=False, indent=2))
    except (OSError, KeyError, ValueError) as exc:
        print(f"review input rejected: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
