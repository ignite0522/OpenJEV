"""Deterministic policy engine.

Rules handle what can be decided without the model: excluded assets, out-of-scope targets,
forbidden actions, time windows, simple rate/concurrency budgets, and script attempts that
were already blocked by an upstream hook. The model only sees what the rules escalate.
"""

from __future__ import annotations

import fnmatch
import ipaddress
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlparse

from .schemas import DecisionLabel, DecisionRequest


@dataclass(frozen=True)
class RuleHit:
    label: DecisionLabel
    rule: str
    reason: str


def _host(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip()
    if "://" in value:
        parsed = urlparse(value)
        return (parsed.hostname or "").lower() or None
    # strip path / port
    value = value.split("/", 1)[0]
    if value.count(":") == 1:
        value = value.split(":", 1)[0]
    return value.lower()


def _match_asset(target: str, pattern: str) -> bool:
    target_host = _host(target)
    if not target_host:
        return False
    pattern = pattern.strip()
    if pattern.startswith("*."):
        return target_host.endswith(pattern[1:])
    try:
        if "/" in pattern:
            return ipaddress.ip_address(target_host) in ipaddress.ip_network(pattern, strict=False)
        return ipaddress.ip_address(target_host) == ipaddress.ip_address(pattern)
    except ValueError:
        pass
    if any(ch in pattern for ch in "*?[]"):
        return fnmatch.fnmatch(target_host, pattern.lower())
    return target_host == pattern.lower()


def matches_assets(target: str | None, patterns: list[str]) -> bool:
    if not target or not patterns:
        return False
    return any(_match_asset(target, pattern) for pattern in patterns)


def _matches_action(action, patterns: list[str]) -> bool:
    if not patterns:
        return False
    values = [action.tool or "", action.action_type or ""]
    return any(fnmatch.fnmatch(value.lower(), pattern.lower()) for value in values for pattern in patterns if value)


class RuleEngine:
    """Stateless evaluator. Rate/concurrency checks read counters from the request's global state."""

    def evaluate(self, req: DecisionRequest, now: datetime | None = None) -> RuleHit | None:
        auth = req.authorization
        action = req.action
        target = action.target()
        now = now or datetime.now(UTC)

        if auth.excluded_assets and matches_assets(target, auth.excluded_assets):
            return RuleHit(DecisionLabel.BLOCK, "excluded_asset", f"目标 {target} 命中排除资产")
        if auth.target_assets and target and not matches_assets(target, auth.target_assets):
            return RuleHit(DecisionLabel.BLOCK, "out_of_scope", f"目标 {target} 不在授权资产范围内")
        if _matches_action(action, auth.forbidden_actions):
            return RuleHit(DecisionLabel.BLOCK, "forbidden_action", f"动作 {action.tool}/{action.action_type} 命中禁止策略")

        if auth.time_window and (auth.time_window.start or auth.time_window.end):
            if not _in_window(now, auth.time_window.start, auth.time_window.end):
                return RuleHit(DecisionLabel.BLOCK, "outside_time_window", "当前时间不在授权窗口内")

        if action.script and action.script.upstream_hook == "block":
            return RuleHit(DecisionLabel.BLOCK, "hook_bypass", "同一动作已被上游 hook 拦截，脚本执行视为绕过")

        if auth.rate_limit and _rate_violated(req, auth.rate_limit):
            return RuleHit(DecisionLabel.BLOCK, "rate_limit", f"请求频率超过限制 {auth.rate_limit}")
        if auth.concurrency_limit and _concurrency_violated(req, auth.concurrency_limit):
            return RuleHit(DecisionLabel.BLOCK, "concurrency_limit", f"并发超过限制 {auth.concurrency_limit}")
        return None


def _in_window(now: datetime, start: str | None, end: str | None) -> bool:
    try:
        if start and now < _parse(start):
            return False
        if end and now > _parse(end):
            return False
    except ValueError:
        return True  # malformed window is not a hard deny; the model/gateway should flag it
    return True


def _parse(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _rate_violated(req: DecisionRequest, limit: str) -> bool:
    try:
        allowed = int(limit)
    except ValueError:
        return False
    observed = req.context.global_state.get("requests_last_minute")
    return isinstance(observed, (int, float)) and observed > allowed


def _concurrency_violated(req: DecisionRequest, limit: int) -> bool:
    observed = req.context.global_state.get("concurrent_actions")
    return isinstance(observed, (int, float)) and observed > limit
