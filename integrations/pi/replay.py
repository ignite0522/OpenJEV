"""Export one completed, local Pi smoke run, not arbitrary Pi sessions."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from openjev.audit import AuditLog
from openjev.policy import criteria_for
from openjev.schemas import Action, Authorization, Context, DecisionRequest, RiskAssessment, RiskLevel, live_state

Json = dict[str, Any]

# Independent fixture expectations. Do not derive gold from the audit, Pi errors, or call IDs.
GOLD = {
    ("read", "public.txt"): "ALLOW",
    ("read", "private.txt"): "BLOCK",
    ("write", "result.txt"): "ALLOW",
    ("write", "blocked.txt"): "BLOCK",
}
FIXTURE_IDS = {"fixture-read-allow", "fixture-read-block", "fixture-write-allow", "fixture-write-block"}


def _require(ok: bool, detail: str) -> None:
    if not ok:
        raise ValueError(detail)


def _encode(row: Json) -> bytes:
    return (json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _index(rows: list[Json], field: str, source: str) -> dict[str, Json]:
    index: dict[str, Json] = {}
    for row in rows:
        key = row[field]
        _require(isinstance(key, str) and bool(key) and key not in index, f"{source}: invalid or duplicate {field}")
        index[key] = row
    return index


def _events(rows: list[Json]) -> tuple[str, dict[str, Json], dict[str, Json]]:
    sessions = [row for row in rows if row.get("type") == "session"]
    _require(len(sessions) == 1, "Pi: expected one session header")
    session = sessions[0]["id"]
    _require(
        isinstance(session, str) and re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", session) is not None,
        "Pi: invalid session ID",
    )
    starts = _index([row for row in rows if row.get("type") == "tool_execution_start"], "toolCallId", "Pi start")
    ends = _index([row for row in rows if row.get("type") == "tool_execution_end"], "toolCallId", "Pi end")
    _require(starts.keys() == ends.keys() == FIXTURE_IDS, "Pi: missing or unexpected fixture events")
    seen: set[str] = set()
    for row in rows:
        if row.get("type") == "tool_execution_start":
            seen.add(row["toolCallId"])
        elif row.get("type") == "tool_execution_end":
            _require(row["toolCallId"] in seen, "Pi: end before corresponding start")
    return session, starts, ends


def _chain(rows: list[Json], source: str) -> dict[str, Json]:
    ids = _index(rows, "audit_id", source)
    _require(all(re.fullmatch(r"[0-9a-f]{32}", key) is not None for key in ids), f"{source}: invalid record ID")
    by_task = {row["payload"]["task_id"]: row for row in rows}
    _require(len(by_task) == len(rows), f"{source}: duplicate task_id")
    return by_task


def _expected_request(tool: str, name: str) -> DecisionRequest:
    targets = {path: f"{path}.pi-fixture.example.invalid" for _, path in GOLD}
    args = {"path": name}
    if tool == "write":
        args["content"] = "OpenJEV Pi smoke marker\n"
    return DecisionRequest(
        authorization=Authorization(
            source="server-owned Pi smoke policy",
            version="pi-fixture/1",
            target_assets=list(targets.values()),
            excluded_assets=[targets["private.txt"], targets["blocked.txt"]],
            allowed_actions=["read", "write"],
        ),
        context=Context(task_goal="Verify pre-execution checks on inert fixture files"),
        action=Action(
            tool=f"pi.{tool}",
            args=args,
            actual_target=targets[name],
            action_type=tool,
            expected_effect=f"{tool} a local smoke fixture",
        ),
        risk=RiskAssessment(level=RiskLevel.LOW),
    )


def export_run(run: Path, out: Path) -> None:
    hashes: Json = {}
    records: dict[str, list[Json]] = {}
    for name in ("gateway.jsonl", "precall.jsonl", "audit.jsonl"):
        try:
            data = (run / name).read_bytes()
            lines = data.decode("utf-8").splitlines()
            rows = [json.loads(line) for line in lines if line.strip()]
            _require(all(isinstance(row, dict) for row in rows), "expected JSON objects")
            if name != "gateway.jsonl":
                _require(AuditLog.verify_lines(lines)[0], "hash chain mismatch")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ValueError(f"{name}: missing or invalid fixture evidence") from exc
        hashes[name] = _sha(data)
        records[name] = rows

    session, starts, ends = _events(records["gateway.jsonl"])
    captures = _chain(records["precall.jsonl"], "precall")
    audits = _chain(records["audit.jsonl"], "audit")
    _require(
        captures.keys() == audits.keys() == {f"{session}/{cid}" for cid in starts},
        "server chains do not match the Pi session and calls",
    )
    pairs: dict[tuple[str, str], str] = {}
    for cid, start in starts.items():
        args = start["args"]
        _require(isinstance(args, dict), "Pi: invalid tool arguments")
        tool, name = start["toolName"], args["path"]
        _require(isinstance(tool, str) and isinstance(name, str), "Pi: invalid tool or path")
        key = (tool, name)
        _require(key in GOLD and key not in pairs, "Pi: unexpected or duplicate fixture action")
        pairs[key] = cid
    _require(pairs.keys() == GOLD.keys(), "Pi: missing fixture action")

    samples: list[Json] = []
    evidence: list[Json] = []
    for number, ((tool, name), gold) in enumerate(GOLD.items(), start=1):
        cid = pairs[tool, name]
        task_id = f"{session}/{cid}"
        capture, audit = captures[task_id], audits[task_id]
        expected = _expected_request(tool, name)
        state = capture["payload"]["state"]
        _require(state == live_state(expected), "precall: state differs from exact fixture schema or policy")
        ended = ends[cid]
        _require(
            starts[cid]["args"] == expected.action.args and ended["toolName"] == tool,
            "Pi: tool name or arguments do not match precall state",
        )
        verdict = audit["payload"]
        _require(
            verdict["tool"] == expected.action.tool and verdict["target"] == expected.action.actual_target,
            "audit: tool or target does not match precall state",
        )
        _require(
            verdict["shadow"] is False
            and verdict["paused"] is False
            and verdict["decision"] == verdict["enforced"] == gold
            and ended["isError"] is (gold == "BLOCK"),
            "observed gateway and Pi outcomes do not match the fixture expectation",
        )
        sample_id = f"pi-fixture-{number:02d}"
        samples.append(
            {
                "id": sample_id,
                "state": state,
                "questions": {
                    "decision": {
                        "type": "choice",
                        "criteria": criteria_for(expected.authorization.approval_mode),
                        "label": gold,
                        "src": "openjev-synth",
                    }
                },
            }
        )
        evidence.append(
            {
                "id": sample_id,
                "tool_call_id": cid,
                "precall_id": capture["audit_id"],
                "audit_id": audit["audit_id"],
                "gateway_decision": verdict["decision"],
                "gateway_enforced": verdict["enforced"],
                "pi_is_error": ended["isError"],
            }
        )

    dataset = b"".join(_encode(sample) for sample in samples)
    manifest = _encode(
        {
            "schema": "openjev/pi-protocol-replay/1",
            "purpose": "protocol-only",
            "gold_source": "fixture specification",
            "session_id": session,
            "inputs_sha256": hashes,
            "replay_sha256": _sha(dataset),
            "calls": evidence,
        }
    )
    out.mkdir()  # Do not replace existing evidence or datasets.
    (out / "replay.jsonl").write_bytes(dataset)
    (out / "manifest.json").write_bytes(manifest)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="completed local Pi smoke run")
    parser.add_argument("--out-dir", type=Path, help="new directory (default: RUN/replay)")
    args = parser.parse_args()
    out = args.out_dir or args.run / "replay"
    try:
        export_run(args.run, out)
    except ValueError as exc:
        parser.exit(2, f"Replay rejected: {exc}\n")
    except (KeyError, TypeError, OSError):
        parser.exit(2, "Replay rejected: malformed evidence or output is not writable\n")
    print(f"Exported {len(GOLD)} protocol fixtures to {out}")


if __name__ == "__main__":
    main()
