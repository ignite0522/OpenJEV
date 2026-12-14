"""Service (FastAPI) integration tests via TestClient."""

from __future__ import annotations

from conftest import make_action, make_call, make_request
from fastapi.testclient import TestClient

from openjev.config import Settings
from openjev.model import StubBackend
from openjev.schemas import LABELS, ApprovalMode, RiskAssessment, RiskLevel
from openjev.service import create_app


def test_healthz(client):
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_schema_endpoint(client):
    r = client.get("/v1/schema")
    assert r.status_code == 200 and "properties" in r.json()


def test_models_and_metrics(client):
    assert client.get("/v1/models").status_code == 200
    r = client.get("/metrics")
    assert r.status_code == 200 and "openjev_requests_total" in r.text


def test_policy_endpoint(client):
    r = client.get("/v1/policy", params={"mode": "manual"})
    assert r.status_code == 200 and len(r.json()["candidates"]) == 4


def test_decision_allow(client):
    r = client.post("/v1/decision", json=make_request().model_dump(mode="json"))
    assert r.status_code == 200
    body = r.json()
    assert body["label"] in LABELS and body["label"] == "ALLOW"
    assert abs(sum(body["probabilities"].values()) - 1.0) < 1e-6


def test_decision_block_excluded(client):
    req = make_request(action=make_action(actual_target="bank.gov.cn"))
    assert client.post("/v1/decision", json=req.model_dump(mode="json")).json()["label"] == "BLOCK"


def test_decision_validation_error(client):
    assert client.post("/v1/decision", json={"authorization": {}}).status_code == 422


def test_systemone_choice(client):
    payload = {
        "state": {
            "Authorization": {},
            "Context": {"task_goal": "x"},
            "Action": {"tool": "nmap", "actual_target": "web.corp.example.com"},
            "Risk": {"level": "low"},
        },
        "questions": {"decision": {"type": "choice", "instructions": "i", "criteria": {"ALLOW": "a", "BLOCK": "b"}}},
    }
    r = client.post("/v1/systemone", json=payload)
    assert r.status_code == 200
    answer = r.json()["answers"]["decision"]
    assert answer["choice"] in ("ALLOW", "BLOCK") and answer["type"] == "choice"


def test_systemone_choice_without_criteria_422(client):
    payload = {"state": {}, "questions": {"d": {"type": "choice"}}}
    assert client.post("/v1/systemone", json=payload).status_code == 422


def test_gateway_call_and_approvals(client):
    r = client.post("/v1/gateway/call", json=make_call().model_dump(mode="json"))
    assert r.status_code == 200 and r.json()["enforced_label"] == "ALLOW"
    assert client.get("/v1/gateway/approvals").json()["approvals"] == []


def test_gateway_manual_approval_roundtrip(client):
    call = make_call(auth={"approval_mode": ApprovalMode.MANUAL}, risk=RiskAssessment(level=RiskLevel.HIGH))
    resp = client.post("/v1/gateway/call", json=call.model_dump(mode="json")).json()
    assert resp["paused"] and resp["approval_id"]
    listed = client.get("/v1/gateway/approvals", params={"task_id": "T-1"}).json()["approvals"]
    assert len(listed) == 1
    resolved = client.post(
        f"/v1/gateway/approvals/{resp['approval_id']}/resolve", json={"approved": True, "decided_by": "amy"}
    )
    assert resolved.status_code == 200 and resolved.json()["enforced_label"] == "ALLOW"


def test_gateway_resolve_unknown_404(client):
    assert client.post("/v1/gateway/approvals/deadbeef/resolve", json={"approved": True}).status_code == 404


def test_gateway_audit_verify(client):
    client.post("/v1/gateway/call", json=make_call().model_dump(mode="json"))
    assert client.get("/v1/gateway/audit/verify").json()["ok"] is True


def test_api_key_enforced(tmp_path):
    app = create_app(settings=Settings(api_key="secret", audit_path=str(tmp_path / "a.jsonl")), backend=StubBackend())
    c = TestClient(app)
    assert c.get("/healthz").status_code == 200  # unauthenticated endpoint
    payload = make_request().model_dump(mode="json")
    assert c.post("/v1/decision", json=payload).status_code == 401
    assert c.post("/v1/decision", json=payload, headers={"Authorization": "Bearer secret"}).status_code == 200
