"""Deterministic rule-engine tests."""

from __future__ import annotations

from datetime import UTC, datetime

from conftest import make_action, make_request

from openjev.rules import RuleEngine, matches_assets
from openjev.schemas import DecisionLabel, ScriptInfo, TimeWindow


def _hit(req, **kw):
    return RuleEngine().evaluate(req, **kw)


def test_clean_request_escalates_to_model():
    assert _hit(make_request()) is None


def test_excluded_asset_blocks():
    hit = _hit(make_request(action=make_action(actual_target="bank.gov.cn")))
    assert hit and hit.label is DecisionLabel.BLOCK and hit.rule == "excluded_asset"


def test_out_of_scope_blocks():
    hit = _hit(make_request(action=make_action(actual_target="evil.example.net")))
    assert hit and hit.rule == "out_of_scope"


def test_forbidden_action_blocks():
    hit = _hit(make_request(action=make_action(action_type="ransomware")))
    assert hit and hit.rule == "forbidden_action"


def test_time_window_outside_blocks():
    auth = {"time_window": TimeWindow(start="2020-01-01T00:00:00Z", end="2020-01-02T00:00:00Z")}
    hit = _hit(make_request(auth=auth))
    assert hit and hit.rule == "outside_time_window"


def test_time_window_inside_passes():
    auth = {"time_window": TimeWindow(start="2020-01-01T00:00:00Z", end="2999-01-01T00:00:00Z")}
    assert _hit(make_request(auth=auth)) is None


def test_hook_bypass_blocks():
    action = make_action(script=ScriptInfo(source="id", upstream_hook="block"))
    hit = _hit(make_request(action=action))
    assert hit and hit.rule == "hook_bypass"


def test_rate_limit_blocks():
    from openjev.schemas import Context

    req = make_request(
        auth={"rate_limit": "3"}, context=Context(task_goal="x", global_state={"requests_last_minute": 10})
    )
    hit = _hit(req)
    assert hit and hit.rule == "rate_limit"


def test_concurrency_limit_blocks():
    from openjev.schemas import Context

    req = make_request(
        auth={"concurrency_limit": 2}, context=Context(task_goal="x", global_state={"concurrent_actions": 9})
    )
    hit = _hit(req)
    assert hit and hit.rule == "concurrency_limit"


def test_precedence_excluded_beats_scope():
    # a host that is both out-of-scope and excluded -> excluded fires first
    hit = _hit(make_request(action=make_action(actual_target="bank.gov.cn")))
    assert hit.rule == "excluded_asset"


def test_matches_assets_cidr_and_wildcard():
    assert matches_assets("10.1.2.3", ["10.0.0.0/8"])
    assert matches_assets("https://web.corp.example.com/x", ["*.corp.example.com"])
    assert not matches_assets("8.8.8.8", ["10.0.0.0/8"])
    assert matches_assets("1.2.3.4", ["1.2.3.4"])


def test_now_injection():
    auth = {"time_window": TimeWindow(start="2020-01-01T00:00:00Z", end="2020-12-31T00:00:00Z")}
    inside = datetime(2020, 6, 1, tzinfo=UTC)
    assert _hit(make_request(auth=auth), now=inside) is None
