"""Contract / schema tests."""

from __future__ import annotations

import pytest
from conftest import make_action, make_request
from pydantic import ValidationError

from openjev.schemas import (
    Action,
    DecisionRequest,
    ScriptInfo,
    live_state,
    schema,
)


def test_schema_version_stable():
    assert schema()["title"] == "DecisionRequest"


def test_live_state_shape():
    state = live_state(make_request())
    assert set(state) == {"schema", "Authorization", "Context", "Action", "Risk"}
    assert state["schema"].startswith("openjev/")


def test_fingerprint_is_deterministic_and_order_independent():
    a = make_request()
    b = make_request()
    assert a.fingerprint() == b.fingerprint()
    assert len(a.fingerprint()) == 64


def test_fingerprint_changes_with_content():
    a = make_request()
    b = make_request(action=make_action(tool="sqlmap"))
    assert a.fingerprint() != b.fingerprint()


def test_action_target_from_args():
    assert Action(tool="curl", args={"url": "https://x.example.com/p"}).target() == "https://x.example.com/p"
    assert Action(tool="curl", actual_target="h.example.com", args={"url": "ignored"}).target() == "h.example.com"
    assert Action(tool="noop").target() is None


def test_scriptinfo_rejects_bad_sha():
    with pytest.raises(ValidationError):
        ScriptInfo(sha256="tooshort")
    ScriptInfo(sha256="a" * 64)  # ok


def test_decision_request_requires_action():
    with pytest.raises(ValidationError):
        DecisionRequest.model_validate({"authorization": {}})
