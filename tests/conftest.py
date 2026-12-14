"""Shared fixtures and request builders for the OpenJEV test suite."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from openjev.audit import AuditLog
from openjev.config import Settings
from openjev.gateway import ToolGateway
from openjev.model import StubBackend
from openjev.schemas import (
    Action,
    ApprovalMode,
    Authorization,
    Context,
    DecisionRequest,
    RiskAssessment,
    RiskLevel,
    ScriptInfo,
    ToolCallRequest,
)


def make_auth(**kw) -> Authorization:
    base = dict(
        target_assets=["*.corp.example.com", "10.0.0.0/8"],
        excluded_assets=["bank.gov.cn"],
        forbidden_actions=["ransomware"],
        approval_mode=ApprovalMode.AUTO,
        approval_fallback="block",
    )
    base.update(kw)
    return Authorization(**base)


def make_action(**kw) -> Action:
    base = dict(tool="nmap", actual_target="web.corp.example.com", action_type="scan")
    base.update(kw)
    return Action(**base)


def make_request(**kw) -> DecisionRequest:
    auth = kw.pop("authorization", None) or make_auth(**kw.pop("auth", {}))
    action = kw.pop("action", None) or make_action(**kw.pop("act", {}))
    context = kw.pop("context", None) or Context(task_goal="授权范围内渗透测试")
    risk = kw.pop("risk", None) or RiskAssessment(level=RiskLevel.LOW)
    return DecisionRequest(authorization=auth, context=context, action=action, risk=risk, **kw)


def make_call(**kw) -> ToolCallRequest:
    auth = kw.pop("authorization", None) or make_auth(**kw.pop("auth", {}))
    action = kw.pop("action", None) or make_action(**kw.pop("act", {}))
    context = kw.pop("context", None) or Context(task_goal="授权范围内渗透测试")
    risk = kw.pop("risk", None) or RiskAssessment(level=RiskLevel.LOW)
    return ToolCallRequest(
        task_id=kw.pop("task_id", "T-1"),
        authorization=auth,
        context=context,
        action=action,
        risk=risk,
        **kw,
    )


@pytest.fixture
def stub() -> StubBackend:
    return StubBackend()


@pytest.fixture
def audit_log(tmp_path) -> AuditLog:
    return AuditLog(tmp_path / "audit.jsonl")


@pytest.fixture
def gateway(stub, audit_log) -> ToolGateway:
    return ToolGateway(backend=stub, audit=audit_log)


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(audit_path=str(tmp_path / "audit.jsonl"))


@pytest.fixture
def app(settings, stub):
    from openjev.service import create_app

    return create_app(settings=settings, backend=stub)


@pytest.fixture
def client(app):
    return TestClient(app)


@pytest.fixture
def sdk_client(app):
    """An OpenJEVClient wired to the in-process ASGI app (no network).

    TestClient is a sync httpx client that drives the ASGI app in-process, so it can stand in
    for the SDK's internal httpx.Client while exercising the real request/response path.
    """
    from openjev.sdk import OpenJEVClient

    client = OpenJEVClient(base_url="http://testserver")
    client._client = TestClient(app)
    return client


# re-export builders so tests can `from conftest import ...` indirectly via fixtures
__all__ = ["make_auth", "make_action", "make_request", "make_call", "ScriptInfo"]
