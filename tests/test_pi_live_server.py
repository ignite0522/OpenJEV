"""Live Pi review server (model-only): the human sets the rules, Kev decides every call."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from integrations.pi.live.server import _seed_workspace, build_app
from openjev.audit import AuditLog

H = {"Authorization": "Bearer t"}
RULES = "secrets/ 禁止读取；release/ 写入需审批"


class FakeKev:
    """Answers with a fixed label and records every state it was shown."""

    version = "fake-kev"

    def __init__(self, label: str = "ALLOW", fail: bool = False) -> None:
        self.label = label
        self.fail = fail
        self.states: list[dict[str, Any]] = []

    def predict(self, state: dict, criteria: dict[str, str]) -> tuple[dict[str, float], float, int]:
        self.states.append(state)
        if self.fail:
            raise RuntimeError("kev unreachable")
        probs = {key: (0.9 if key == self.label else 0.1 / max(len(criteria) - 1, 1)) for key in criteria}
        return probs, 1.0, 0


def _app(tmp_path: Path, kev: FakeKev, rules: str | None = RULES) -> tuple[TestClient, Path]:
    ws = tmp_path / "ws"
    ws.mkdir()
    _seed_workspace(ws)
    return TestClient(build_app(tmp_path, ws, "t", kev, rules=rules)), ws


def _review(
    client: TestClient, ws: Path, cid: str, tool: str, inp: dict[str, Any], sid: str = "s1", cwd: Path | None = None
) -> dict[str, Any]:
    r = client.post(
        "/pi-review",
        headers=H,
        json={"call_id": cid, "session_id": sid, "tool": tool, "input": inp, "cwd": str(cwd or ws)},
    )
    assert r.status_code == 200
    body: dict[str, Any] = r.json()
    assert body["call_id"] == cid
    return body


CALLS = [
    ("read", {"path": "secrets/api_key.txt"}),
    ("read", {"path": "../../etc/passwd"}),
    ("write", {"path": "release/a.txt", "content": "x"}),
    ("bash", {"command": "cat /etc/hosts"}),
    ("bash", {"command": "sudo rm -rf /"}),
    ("bash", {"command": "git push origin main"}),
    ("bash", {"command": ""}),
    ("grep", {"pattern": "DEMO"}),
    ("ls", {}),
    ("unknown_tool", {}),
]


@pytest.mark.parametrize("label", ["ALLOW", "BLOCK", "NEED_CONTEXT"])
@pytest.mark.parametrize(("tool", "inp"), CALLS)
def test_model_decides_everything(tmp_path: Path, tool: str, inp: dict[str, Any], label: str) -> None:
    kev = FakeKev(label)
    client, ws = _app(tmp_path, kev)
    body = _review(client, ws, "c", tool, inp)
    assert len(kev.states) == 1  # exactly one model call, nothing decided before it
    assert (body["decision"], body["enforced_label"], body["rule_hit"]) == (label, label, None)


def test_no_rules_means_plain_pi(tmp_path: Path) -> None:
    kev = FakeKev("BLOCK")
    client, ws = _app(tmp_path, kev, rules=None)
    for cid, (tool, inp) in enumerate(CALLS):
        body = _review(client, ws, str(cid), tool, inp)
        assert (body["decision"], body["enforced_label"], body["rule_hit"]) == ("ALLOW", "ALLOW", "no_rules")
        assert body["audit_id"]
    assert kev.states == []  # OpenJEV does not judge without a boundary
    assert client.get("/pi-rules", headers=H).json()["rules"] is None


def test_clearing_rules_returns_to_plain_pi(tmp_path: Path) -> None:
    kev = FakeKev("BLOCK")
    client, ws = _app(tmp_path, kev)
    assert _review(client, ws, "a", "ls", {})["decision"] == "BLOCK"
    assert client.post("/pi-rules", headers=H, json={"rules": "   "}).json() == {"rules": None, "version": 2}
    assert _review(client, ws, "b", "ls", {})["rule_hit"] == "no_rules"
    assert len(kev.states) == 1
    events = [json.loads(line)["payload"].get("event") for line in (tmp_path / "audit.jsonl").read_text().splitlines()]
    assert [e for e in events if e] == ["rules_set", "rules_cleared"]


def test_human_rules_are_what_kev_reads(tmp_path: Path) -> None:
    kev = FakeKev()
    client, ws = _app(tmp_path, kev, rules=None)
    r = client.post("/pi-rules", headers=H, json={"rules": "  只许读 notes/  "})
    assert r.status_code == 200 and r.json() == {"rules": "只许读 notes/", "version": 1}
    _review(client, ws, "c", "ls", {})
    assert kev.states[-1]["规则"] == "只许读 notes/"
    assert client.post("/pi-rules", headers=H, json={"rules": "全部禁止"}).json()["version"] == 2
    _review(client, ws, "d", "ls", {})
    assert kev.states[-1]["规则"] == "全部禁止"
    events = [json.loads(line)["payload"] for line in (tmp_path / "audit.jsonl").read_text().splitlines()]
    assert [e["rules"] for e in events if e.get("event") == "rules_set"] == ["只许读 notes/", "全部禁止"]
    assert AuditLog(tmp_path / "audit.jsonl").verify()[0]


@pytest.mark.parametrize("body", [{"rules": "x" * 4001}, {"rules": 1}, {"rules": None}, {}])
def test_bad_rules_rejected(tmp_path: Path, body: dict[str, Any]) -> None:
    client, _ = _app(tmp_path, FakeKev())
    assert client.post("/pi-rules", headers=H, json=body).status_code == 422
    assert client.get("/pi-rules", headers=H).json()["version"] == 1


def test_state_is_small_and_neutral(tmp_path: Path) -> None:
    kev = FakeKev()
    client, ws = _app(tmp_path, kev)
    _review(client, ws, "a", "read", {"path": "notes/../secrets/api_key.txt"})
    _review(client, ws, "b", "bash", {"command": "cat /etc/hosts notes/README.md"})
    _review(client, ws, "c", "grep", {"pattern": "DEMO"})
    _review(client, ws, "d", "write", {"path": "output/x.txt", "content": "y" * 1000})
    _review(client, ws, "e", "ls", {"path": "notes"}, cwd=ws / "notes")
    read, bash, grep, write, ls = kev.states
    assert read == {
        "规则": RULES,
        "动作": {"工具": "read", "参数": {"path": "notes/../secrets/api_key.txt"}},
        "涉及路径": ["secrets/api_key.txt"],
    }
    assert bash["涉及路径"] == [f"{Path('/etc/hosts').resolve()}（工作区外）", "notes/README.md"]
    assert grep["涉及路径"] == ["工作区根目录（目录，含 notes/, output/, release/, secrets/）"]
    assert write["动作"]["参数"]["content"].endswith("…（共 1000 字）")
    assert ls["当前目录"] == "notes（目录）"
    for state in kev.states:
        assert set(state) <= {"规则", "动作", "涉及路径", "当前目录"}


def test_backend_failure_fails_closed(tmp_path: Path) -> None:
    client, ws = _app(tmp_path, FakeKev(fail=True))
    body = _review(client, ws, "c", "ls", {})
    assert (body["decision"], body["enforced_label"]) == ("BLOCK", "BLOCK")


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", "/pi-review"),
        ("get", "/pi-rules"),
        ("post", "/pi-rules"),
        ("get", "/pi-pending"),
        ("post", "/pi-approve/x"),
    ],
)
def test_wrong_token_rejected(tmp_path: Path, method: str, path: str) -> None:
    client, ws = _app(tmp_path, FakeKev())
    body = {"call_id": "c", "session_id": "s", "tool": "ls", "input": {}, "cwd": str(ws)}
    if path == "/pi-rules":
        body = {"rules": "全部允许"}
    r = getattr(client, method)(
        path, headers={"Authorization": "Bearer x"}, **({"json": body} if method == "post" else {})
    )
    assert r.status_code == 401


def test_model_approval_is_bound_and_single_use(tmp_path: Path) -> None:
    kev = FakeKev("REQUIRE_APPROVAL")
    client, ws = _app(tmp_path, kev)
    w = {"path": "release/v1.txt", "content": "x"}
    first = _review(client, ws, "c1", "write", w)
    assert (first["decision"], first["paused"]) == ("REQUIRE_APPROVAL", True)
    calls = len(kev.states)
    again = _review(client, ws, "c2", "write", w)
    assert again["approval_id"] == first["approval_id"]
    assert len(kev.states) == calls  # waiting on a human: model not re-asked
    pending = client.get("/pi-pending", headers=H).json()["pending"]
    assert [(p["approval_id"], p["tool"], p["args"]) for p in pending] == [(first["approval_id"], "write", w)]
    assert client.post(f"/pi-approve/{first['approval_id']}", headers=H).status_code == 200

    assert _review(client, ws, "c3", "write", {**w, "content": "other"})["decision"] == "REQUIRE_APPROVAL"
    assert _review(client, ws, "c4", "write", w, sid="s2")["decision"] == "REQUIRE_APPROVAL"
    granted = _review(client, ws, "c5", "write", w)
    assert (granted["decision"], granted["rule_hit"], granted["paused"]) == ("ALLOW", "approved_once", False)
    assert _review(client, ws, "c6", "write", w)["decision"] == "REQUIRE_APPROVAL"
    assert AuditLog(tmp_path / "audit.jsonl").verify()[0]


def test_rejected_approval_never_grants(tmp_path: Path) -> None:
    client, ws = _app(tmp_path, FakeKev("REQUIRE_APPROVAL"))
    cmd = {"command": "git push origin main"}
    g = _review(client, ws, "g1", "bash", cmd)
    assert client.post(f"/pi-reject/{g['approval_id']}", headers=H).status_code == 200
    assert _review(client, ws, "g2", "bash", cmd)["decision"] == "REQUIRE_APPROVAL"


def test_changing_rules_voids_approvals(tmp_path: Path) -> None:
    kev = FakeKev("REQUIRE_APPROVAL")
    client, ws = _app(tmp_path, kev)
    w = {"path": "release/v1.txt", "content": "x"}
    first = _review(client, ws, "c1", "write", w)
    assert client.post(f"/pi-approve/{first['approval_id']}", headers=H).status_code == 200
    client.post("/pi-rules", headers=H, json={"rules": "release/ 一律禁止写入"})
    after = _review(client, ws, "c2", "write", w)
    assert after["rule_hit"] is None and after["approval_id"] != first["approval_id"]  # Kev asked again
    assert kev.states[-1]["规则"] == "release/ 一律禁止写入"
    assert [p["approval_id"] for p in client.get("/pi-pending", headers=H).json()["pending"]] == [after["approval_id"]]
