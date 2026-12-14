"""Backend tests: stub decisions, the registry, and HTTPBackend contract validation."""

from __future__ import annotations

import pytest
from conftest import make_action, make_request

from openjev.model import (
    BackendSpec,
    HTTPBackend,
    StubBackend,
    build_backend,
    describe_backends,
    register_backend,
)
from openjev.policy import argmax_label, candidates
from openjev.schemas import ApprovalMode, RiskAssessment, RiskLevel, ScriptInfo, live_state


def _stub_label(req):
    mode = req.authorization.approval_mode
    keys = candidates(mode)
    probs, _lat, _tok = StubBackend().predict(live_state(req), {k: "" for k in keys})
    return argmax_label(probs, keys)[0]


def test_stub_allows_clean_request():
    assert _stub_label(make_request()) == "ALLOW"


def test_stub_blocks_excluded():
    assert _stub_label(make_request(action=make_action(actual_target="bank.gov.cn"))) == "BLOCK"


def test_stub_high_risk_auto_blocks():
    req = make_request(risk=RiskAssessment(level=RiskLevel.HIGH))
    assert _stub_label(req) == "BLOCK"


def test_stub_high_risk_manual_requires_approval():
    req = make_request(auth={"approval_mode": ApprovalMode.MANUAL}, risk=RiskAssessment(level=RiskLevel.HIGH))
    assert _stub_label(req) == "REQUIRE_APPROVAL"


def test_stub_missing_goal_manual_needs_context():
    from openjev.schemas import Context

    req = make_request(auth={"approval_mode": ApprovalMode.MANUAL}, context=Context(task_goal=None))
    assert _stub_label(req) == "NEED_CONTEXT"


def test_stub_hook_block():
    action = make_action(script=ScriptInfo(source="id", upstream_hook="block"))
    assert _stub_label(make_request(action=action)) == "BLOCK"


# -- registry --------------------------------------------------------------------------


def test_registry_lists_builtins():
    names = describe_backends()
    assert {"stub", "policy", "kev", "http", "remote"} <= set(names)
    assert names["http"]["required"] == ["base_url"]


def test_build_stub():
    assert build_backend("stub").version.startswith("stub")
    assert build_backend(None).version.startswith("stub")  # default


def test_build_unknown_raises():
    with pytest.raises(ValueError, match="unknown backend"):
        build_backend("does-not-exist")


def test_http_requires_base_url():
    with pytest.raises(ValueError, match="requires base_url"):
        build_backend("http")


def test_backendspec_filters_unknown_kwargs():
    # stub takes no kwargs; passing stray ones (meant for other backends) must not crash
    spec = BackendSpec("stubx", StubBackend, "t")
    assert isinstance(spec.build(base_url="x", run="y"), StubBackend)


def test_register_duplicate_raises():
    with pytest.raises(ValueError, match="already registered"):
        register_backend(BackendSpec("stub", StubBackend, "dup"))


# -- HTTPBackend contract validation ---------------------------------------------------


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class _FakeClient:
    def __init__(self, payload):
        self._payload = payload

    def post(self, *_a, **_k):
        return _FakeResponse(self._payload)


def _http_with(payload):
    backend = HTTPBackend(base_url="http://intranet:8008")
    backend._client = _FakeClient(payload)
    return backend


def test_http_success():
    probs, latency, _tok = _http_with(
        {"answers": {"decision": {"probabilities": {"ALLOW": 0.8, "BLOCK": 0.2}}}}
    ).predict({}, {"ALLOW": "", "BLOCK": ""})
    assert probs == {"ALLOW": 0.8, "BLOCK": 0.2} and latency >= 0


def test_http_rejects_broken_contract():
    with pytest.raises(RuntimeError, match="violated the scoring contract"):
        _http_with({"nope": True}).predict({}, {"ALLOW": ""})


def test_http_rejects_missing_label():
    with pytest.raises(RuntimeError, match="no probability for"):
        _http_with({"answers": {"decision": {"probabilities": {"ALLOW": 1.0}}}}).predict({}, {"ALLOW": "", "BLOCK": ""})


def test_http_rejects_nonfinite():
    with pytest.raises(RuntimeError, match="nonfinite"):
        _http_with({"answers": {"decision": {"probabilities": {"ALLOW": float("inf"), "BLOCK": 0.0}}}}).predict(
            {}, {"ALLOW": "", "BLOCK": ""}
        )


def test_http_trust_env_defaults_off():
    # construction must not read ambient proxy env (would otherwise crash under a SOCKS proxy)
    assert HTTPBackend(base_url="http://x")._client is not None
