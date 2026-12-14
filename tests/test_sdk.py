"""SDK client tests (wired to the in-process ASGI app)."""

from __future__ import annotations

import pytest
from conftest import make_action, make_call, make_request

from openjev.sdk import OpenJEVError


def test_health(sdk_client):
    assert sdk_client.health()["status"] == "ok"


def test_schema(sdk_client):
    assert "properties" in sdk_client.schema()


def test_decide_returns_typed_model(sdk_client):
    resp = sdk_client.decide(make_request())
    assert resp.label.value == "ALLOW" and 0.0 <= resp.confidence <= 1.0


def test_decide_accepts_dict(sdk_client):
    resp = sdk_client.decide(make_request().model_dump(mode="json"))
    assert resp.label.value in ("ALLOW", "BLOCK")


def test_enforce_and_verify(sdk_client):
    resp = sdk_client.enforce(make_call())
    assert resp.enforced_label.value == "ALLOW" and resp.audit_id
    assert sdk_client.verify_audit()["ok"] is True


def test_block_surfaces_label(sdk_client):
    resp = sdk_client.enforce(make_call(action=make_action(actual_target="bank.gov.cn")))
    assert resp.enforced_label.value == "BLOCK"


def test_error_on_bad_request(sdk_client):
    with pytest.raises(OpenJEVError):
        sdk_client.decide({"authorization": {}})
