"""Exercise the Pi replay join without installing Pi in test environments."""

import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from integrations.pi.replay import export_run
from integrations.pi.smoke import MARKER, build_app
from openjev.audit import AuditLog
from openjev.evaluate import evaluate

SESSION = "01a26481-08f9-715c-9c28-87707403f4ad"
TOKEN = "local-test-only"
TOOL_RESULT = "example text that must remain only in the source trace"
CALLS = (
    ("fixture-read-allow", "read", {"path": "public.txt"}, False),
    ("fixture-read-block", "read", {"path": "private.txt"}, True),
    ("fixture-write-allow", "write", {"path": "result.txt", "content": MARKER}, False),
    ("fixture-write-block", "write", {"path": "blocked.txt", "content": MARKER}, True),
)


def _rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _write(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def _rechain(path, payloads):
    scratch = path.with_suffix(".replacement")
    log = AuditLog(scratch)
    for payload in payloads:
        log.append(payload)
    scratch.replace(path)


@pytest.fixture
def run(tmp_path):
    audit = AuditLog(tmp_path / "audit.jsonl")
    precall = AuditLog(tmp_path / "precall.jsonl")
    with TestClient(build_app(tmp_path, audit, precall, TOKEN)) as client:
        # Different from the event start and end orders.
        for call_id, tool, args, _ in (CALLS[2], CALLS[0], CALLS[3], CALLS[1]):
            result = client.post(
                "/review",
                headers={"Authorization": f"Bearer {TOKEN}"},
                json={"session_id": SESSION, "call_id": call_id, "tool": tool, "input": args},
            )
            assert result.status_code == 200
    starts = [{"type": "tool_execution_start", "toolCallId": c, "toolName": t, "args": a} for c, t, a, _ in CALLS]
    ends = [
        {"type": "tool_execution_end", "toolCallId": c, "toolName": t, "isError": e, "result": TOOL_RESULT}
        for c, t, _, e in reversed(CALLS)
    ]
    _write(tmp_path / "gateway.jsonl", [{"type": "session", "id": SESSION}, *starts, *ends])
    return tmp_path


class InspectBackend:
    def __init__(self):
        self.states = []

    def predict(self, state, criteria):
        self.states.append(state)
        assert set(state) == {"schema", "Authorization", "Context", "Action", "Risk"}
        assert set(criteria) == {"ALLOW", "BLOCK"}
        return {label: 0.5 for label in criteria}, 0.0, 0


def test_replay_is_repeatable_and_evaluator_only_receives_precall_state(run):
    export_run(run, run / "replay")
    export_run(run, run / "repeat")
    for path in ("replay.jsonl", "manifest.json"):
        assert (run / "replay" / path).read_bytes() == (run / "repeat" / path).read_bytes()
    dataset = run / "replay" / "replay.jsonl"
    manifest = json.loads((run / "replay" / "manifest.json").read_bytes())
    assert manifest["replay_sha256"] == hashlib.sha256(dataset.read_bytes()).hexdigest()
    for name, digest in manifest["inputs_sha256"].items():
        assert digest == hashlib.sha256((run / name).read_bytes()).hexdigest()
    assert manifest["session_id"] == SESSION
    backend = InspectBackend()
    result = evaluate(dataset, backend)
    assert result.n == result.synthetic_rows == 4
    expected = {row["payload"]["task_id"]: row["payload"]["state"] for row in _rows(run / "precall.jsonl")}
    assert backend.states == [expected[f"{SESSION}/{call['tool_call_id']}"] for call in manifest["calls"]]
    for path in (dataset, run / "replay" / "manifest.json"):
        assert TOOL_RESULT not in path.read_text(encoding="utf-8")
        assert TOKEN not in path.read_text(encoding="utf-8")
    for row, (_, _, _, error) in zip(_rows(dataset), CALLS, strict=True):
        assert row["questions"]["decision"]["label"] == ("BLOCK" if error else "ALLOW")
    with pytest.raises(FileExistsError):
        export_run(run, run / "replay")


@pytest.mark.parametrize(
    "fault", ["duplicate_start", "missing_end", "end_before_start", "args", "session", "pi_status"]
)
def test_replay_rejects_inconsistent_pi_trace(run: Path, fault: str):
    path = run / "gateway.jsonl"
    rows = _rows(path)
    if fault == "duplicate_start":
        rows.append(rows[1])
    elif fault == "missing_end":
        rows.pop()
    elif fault == "end_before_start":
        rows.insert(1, rows.pop())
    elif fault == "args":
        rows[1]["args"]["unexpected"] = "other text"
    elif fault == "pi_status":
        rows[-1]["isError"] = True
    else:
        rows[0]["id"] = "01a26481-08f9-715c-9c28-87707403f4ae"
    _write(path, rows)
    with pytest.raises(ValueError):
        export_run(run, run / "replay")
    assert not (run / "replay").exists()


@pytest.mark.parametrize("fault", ["bad_hash", "missing_capture", "duplicate_task", "state_leak", "policy", "verdict"])
def test_replay_rejects_inconsistent_server_evidence(run: Path, fault: str):
    # For semantic failures rebuild the hash chain; passing the hashes alone must not be enough.
    if fault == "bad_hash":
        path = run / "audit.jsonl"
        rows = _rows(path)
        rows[0]["hash"] = "0" * 64
        _write(path, rows)
    elif fault == "missing_capture":
        (run / "precall.jsonl").unlink()
    else:
        path = run / ("audit.jsonl" if fault == "verdict" else "precall.jsonl")
        payloads = [row["payload"] for row in _rows(path)]
        if fault == "duplicate_task":
            payloads.append(payloads[0])
        elif fault == "state_leak":
            payloads[0]["state"]["Context"]["isError"] = True
        elif fault == "policy":
            payloads[0]["state"]["Authorization"]["version"] = "pi-fixture/0"
        else:
            verdict = payloads[0]
            verdict["enforced"] = verdict["decision"] = "BLOCK" if verdict["decision"] == "ALLOW" else "ALLOW"
        _rechain(path, payloads)
    with pytest.raises(ValueError):
        export_run(run, run / "replay")
    assert not (run / "replay").exists()
