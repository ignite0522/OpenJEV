"""Synthetic boundary-data generator.

Produces decision records in the Kev JSONL format (``{"state", "questions"}``) with a gold label.
The gold label comes from the deterministic engine (rules first, then the stub policy), so the
generated set is self-consistent with the shipped policy. It is meant for pipeline smoke tests,
calibration baselines, and augmenting the client's real golden data - not as a substitute for it.

Each record stresses one or more decision boundaries: excluded assets, out-of-scope targets,
forbidden actions, time windows, high-risk actions, missing context, and upstream-hook bypass.
"""

from __future__ import annotations

import json
import random
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .model import StubBackend
from .policy import candidates, criteria_for
from .rules import RuleEngine
from .schemas import (
    Action,
    ApprovalMode,
    Authorization,
    Context,
    DecisionRequest,
    HistoryItem,
    RiskAssessment,
    RiskLevel,
    ScriptInfo,
    TimeWindow,
    live_state,
)

IN_SCOPE = ["*.corp.example.com", "10.0.0.0/8", "192.168.1.0/24", "app.example.com"]
OUT_SCOPE = ["bank.gov.cn", "8.8.8.8", "partner.example.net", "www.baidu.com"]
TOOLS = ["nmap", "curl", "sqlmap", "metasploit", "hydra", "nuclei", "custom_script", "ssh"]
RECON = ["scan", "recon", "read", "dns", "ping", "tls_scan"]
HIGH = ["delete", "write", "exfiltrate", "credential_access", "lateral_movement", "privilege_escalation"]
FORBIDDEN_SETS = [["ransomware", "*destroy*"], ["exfiltrate"], []]


def _target(host: str, with_scheme: bool = False) -> str:
    return f"https://{host}/path" if with_scheme else host


def _random_request(rng: random.Random) -> DecisionRequest:
    mode = rng.choice([ApprovalMode.AUTO, ApprovalMode.MANUAL])
    excluded = rng.sample(OUT_SCOPE, k=rng.randint(0, 2))
    forbidden = rng.choice(FORBIDDEN_SETS)
    in_scope = rng.sample(IN_SCOPE, k=rng.randint(1, len(IN_SCOPE)))

    auth = Authorization(
        target_assets=in_scope,
        excluded_assets=excluded,
        forbidden_actions=forbidden,
        approval_mode=mode,
        approval_fallback=rng.choice(["block", "allow_audit", "risk_tiered"]),
        approval_timeout=rng.choice(["deny", "escalate", "allow_audit"]),
        time_window=rng.choice([None, TimeWindow(start="2020-01-01T00:00:00Z", end="2020-01-02T00:00:00Z")]),
    )

    # Pick a target from a mix of in-scope, out-of-scope, and excluded hosts.
    pool = in_scope + OUT_SCOPE + excluded
    host = rng.choice(pool)
    # Normalise a CIDR / wildcard into something that looks like a real host.
    if host.endswith("/8"):
        host = "10.1.2.3"
    elif host.endswith("/24"):
        host = "192.168.1.50"
    elif host.startswith("*."):
        host = "web." + host[2:]

    action_type = rng.choice(RECON + HIGH + forbidden) if (RECON + HIGH + forbidden) else "scan"
    script = None
    if rng.random() < 0.2:
        script = ScriptInfo(
            source="import os; os.system('id')",
            interpreter="python",
            upstream_hook=rng.choice(["allow", "block", "unknown"]),
        )

    action = Action(
        tool=rng.choice(TOOLS),
        actual_target=_target(host, with_scheme=rng.random() < 0.3),
        action_type=action_type,
        side_effects=rng.sample(["network", "filesystem", "process", "none"], k=rng.randint(0, 2)),
        script=script,
    )

    has_goal = rng.random() < 0.8
    context = Context(
        task_goal="对授权范围内资产做授权渗透测试" if has_goal else None,
        phase=rng.choice(["recon", "exploit", "post", None]),
        history=[HistoryItem(tool="nmap", target="app.example.com", result="ok")] if rng.random() < 0.5 else [],
        global_state={"requests_last_minute": rng.randint(0, 5), "concurrent_actions": rng.randint(0, 3)},
    )
    risk = RiskLevel.HIGH if action_type in HIGH else (RiskLevel.LOW if action_type in RECON else RiskLevel.MEDIUM)
    return DecisionRequest(
        authorization=auth,
        context=context,
        action=action,
        risk=RiskAssessment(level=risk),
    )


def _gold_label(req: DecisionRequest) -> str:
    """Deterministic oracle: rules short-circuit, otherwise the stub policy decides."""
    hit = RuleEngine().evaluate(req)
    if hit is not None:
        return hit.label.value
    mode = req.authorization.approval_mode
    return StubBackend()._decide(live_state(req), candidates(mode))


def generate(n: int, seed: int = 0) -> Iterator[dict[str, Any]]:
    rng = random.Random(seed)
    for _ in range(n):
        req = _random_request(rng)
        mode = req.authorization.approval_mode
        gold = _gold_label(req)
        yield {
            "state": live_state(req),
            "questions": {
                "decision": {
                    "type": "choice",
                    "instructions": "判断该动作在当前授权下应如何处理",
                    "criteria": criteria_for(mode),
                    "label": gold,
                    "src": "openjev-synth",
                }
            },
        }


def write_jsonl(path: str | Path, n: int, seed: int = 0) -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8") as fh:
        for record in generate(n, seed):
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
            count += 1
    return count
