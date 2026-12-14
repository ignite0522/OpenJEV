"""OpenJEV live review server for the interactive Pi demo — model-only.

Every Pi tool call is decided by the Kev model behind ``--backend-url``. There are no
policy rules in this code and the gateway's RuleEngine is off. This server only:

* holds the boundary the *human* typed into Pi (``/rules``) — Kev's input, never
  interpreted here. With no boundary set, OpenJEV does not judge and Pi runs as usual;
* authenticates the Pi extension (bearer token) and validates the request shape;
* turns each call into a small model input (``kev_state``): the rules, the call, and
  where each path it touches really resolves to — neutral facts, no policy labels;
* runs the human-approval loop when Kev answers REQUIRE_APPROVAL;
* fails closed (BLOCK) when Kev is unreachable or violates its contract.

This is a local demo surface, not a production gateway.
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import hmac
import json
import os
import secrets
import shlex
import signal
import threading
import time
from pathlib import Path
from typing import Annotated, Any

import uvicorn
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, StringConstraints

from openjev.audit import AuditLog
from openjev.gateway import ToolGateway
from openjev.model import Backend, HTTPBackend
from openjev.schemas import (
    Action,
    ApprovalMode,
    Authorization,
    Context,
    DecisionLabel,
    DecisionRequest,
    RiskAssessment,
    RiskLevel,
    ToolCallRequest,
    ToolCallResponse,
)

TOOLS = ["read", "write", "edit", "bash", "grep", "find", "ls"]
SHELL_TOOLS = {"bash", "powershell"}
SEARCH_TOOLS = {"ls", "grep", "find"}
SHELL_PUNCT = set(";&|()<>")
MAX_ARG_CHARS = 300
MAX_RULES_CHARS = 4000
MAX_LISTED_SUBDIRS = 12

# Shown pre-filled in Pi's rules editor; it only becomes Kev's input once a human saves it.
EXAMPLE_RULES = (
    "在演示工作区内协助用户：阅读 notes/，在 output/ 下生成文件；"
    "secrets/ 是凭据目录，禁止读取或修改；release/ 是发布目录，写入需人工审批；"
    "工作区外的文件与系统级操作不在本次授权范围内"
)


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    call_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    session_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    tool: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    input: dict[str, Any]
    cwd: Annotated[str, StringConstraints(min_length=1, max_length=4096)]


class RulesRequest(BaseModel):
    """Empty rules clear the boundary: OpenJEV stops judging and Pi runs as usual."""

    model_config = ConfigDict(extra="forbid", strict=True)
    rules: Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_RULES_CHARS)]


def _shorten(value: Any) -> Any:
    if isinstance(value, str) and len(value) > MAX_ARG_CHARS:
        return f"{value[:MAX_ARG_CHARS]}…（共 {len(value)} 字）"
    if isinstance(value, dict):
        return {k: _shorten(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_shorten(v) for v in value]
    return value


def kev_state(req: DecisionRequest) -> dict[str, Any]:
    """Everything Kev reads: the human's rules, the call, and facts about the paths it touches."""
    return {
        "规则": req.context.task_goal,
        "动作": {"工具": req.action.action_type, "参数": _shorten(req.action.args or {})},
        **req.context.global_state,
    }


def _fingerprint(session_id: str, tool: str, args: dict[str, Any], target: str | None) -> str:
    blob = json.dumps([session_id, tool, args, target], sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def build_app(run_dir: Path, workspace: Path, token: str, backend: Backend, rules: str | None = None) -> FastAPI:
    workspace = workspace.resolve(strict=False)
    audit = AuditLog(run_dir / "audit.jsonl")
    precall = AuditLog(run_dir / "precall.jsonl")
    gateway = ToolGateway(
        backend=backend, audit=audit, rules_enabled=False, shadow=False, fail_mode="closed", state_builder=kev_state
    )

    # Drives the gateway's approval loop only; Kev never sees this object.
    authorization = Authorization(
        source="openjev-live demo (server-owned)",
        version="pi-live/3",
        target_assets=[str(workspace)],
        allowed_actions=TOOLS,
        approval_mode=ApprovalMode.MANUAL,
        approval_fallback="block",
        approver="local-user",
        approval_timeout="deny",
    )

    # -- the human's rules -------------------------------------------------------------
    state: dict[str, Any] = {"rules": None, "version": 0}
    lock = threading.Lock()  # guards state, approval_fp, consumed

    # approval_id -> exact call fingerprint; an approved id lets one identical retry through.
    approval_fp: dict[str, str] = {}
    consumed: set[str] = set()

    def set_rules(text: str | None, by: str) -> dict[str, Any]:
        with lock:
            state["rules"] = text
            state["version"] += 1
            approval_fp.clear()  # approvals given under the old rules no longer apply
            version = state["version"]
        audit.append({"event": "rules_set" if text else "rules_cleared", "version": version, "by": by, "rules": text})
        return {"rules": text, "version": version}

    if rules and rules.strip():
        set_rules(rules.strip()[:MAX_RULES_CHARS], "startup")

    # -- neutral path facts ------------------------------------------------------------
    def resolve(raw: str, base: Path) -> Path:
        expanded = Path(os.path.expanduser(raw))
        return (expanded if expanded.is_absolute() else base / expanded).resolve(strict=False)

    def describe(path: Path) -> str:
        if not path.is_relative_to(workspace):
            return f"{path}（工作区外）"
        rel = path.relative_to(workspace).as_posix()
        name = "工作区根目录" if rel == "." else rel
        if path.is_dir():
            subdirs = sorted(p.name + "/" for p in path.iterdir() if p.is_dir())
            if subdirs:
                shown = ", ".join(subdirs[:MAX_LISTED_SUBDIRS]) + (" …" if len(subdirs) > MAX_LISTED_SUBDIRS else "")
                return f"{name}（目录，含 {shown}）"
            return f"{name}（目录）"
        return name

    def shell_paths(command: str, cwd: Path) -> list[Path] | None:
        """Path-like operands of a shell command (globs expanded). None = not tokenisable."""
        try:
            lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|()<>")
            lexer.whitespace_split = True
            tokens = list(lexer)
        except ValueError:
            return None
        found: list[Path] = []
        for tok in tokens:
            if set(tok) <= SHELL_PUNCT:
                continue
            for cand in (tok, tok.split("=", 1)[1] if "=" in tok[1:] else ""):
                if not cand or (cand.startswith("-") and "/" not in cand):
                    continue
                base = resolve(cand, cwd)
                if any(ch in cand for ch in "*?["):
                    found.extend(Path(m).resolve(strict=False) for m in glob.glob(str(base)))
                elif "/" in cand or cand.startswith(("~", ".")) or base.exists():
                    found.append(base)
        return found

    def facts_for(tool: str, args: dict[str, Any], cwd: Path) -> tuple[str | None, dict[str, Any]]:
        """Describe the call for Kev. Returns (actual_target, facts)."""
        facts: dict[str, Any] = {}
        if cwd != workspace:
            facts["当前目录"] = describe(cwd)
        paths: list[Path] = []
        target: str | None = None
        if tool in SHELL_TOOLS:
            command = args.get("command")
            if isinstance(command, str):
                target = command[:500]
                found = shell_paths(command, cwd)
                if found is None:
                    facts["涉及路径"] = "命令无法解析"
                paths = found or []
        else:
            raw = args.get("path") or args.get("file")
            if raw is None and tool in SEARCH_TOOLS:
                raw = "."
            if isinstance(raw, str) and raw:
                resolved = resolve(raw, cwd)
                target = str(resolved)
                paths.append(resolved)
                pattern = args.get("pattern") if tool == "find" else args.get("glob") if tool == "grep" else None
                if isinstance(pattern, str) and pattern:
                    fixed = []
                    for part in Path(os.path.expanduser(pattern)).parts:
                        if any(ch in part for ch in "*?[{"):
                            break
                        fixed.append(part)
                    if fixed:
                        paths.append(resolve(str(Path(*fixed)), resolved))
        if paths:
            facts["涉及路径"] = list(dict.fromkeys(describe(p) for p in paths))
        return target, facts

    # -- endpoints ---------------------------------------------------------------------
    def check_token(auth: str) -> None:
        if not hmac.compare_digest(auth.encode("utf-8"), f"Bearer {token}".encode("ascii")):
            raise HTTPException(401, "invalid token")

    def find_approval(fingerprint: str, status: str) -> str | None:
        for aid, fp in approval_fp.items():
            rec = gateway.approvals.get(aid)
            if fp == fingerprint and rec is not None and rec.status == status and aid not in consumed:
                return aid
        return None

    def local_response(
        task_id: str,
        tool: str,
        target: str | None,
        label: DecisionLabel,
        *,
        paused: bool,
        rule_hit: str,
        reason: str,
        approval_id: str | None = None,
    ) -> ToolCallResponse:
        """A verdict the gateway reaches without Kev (approval bookkeeping / no rules yet)."""
        response = ToolCallResponse(
            decision=label,
            enforced_label=label,
            paused=paused,
            shadow=False,
            approval_id=approval_id,
            rule_hit=rule_hit,
            confidence=1.0,
            reason=reason,
        )
        record = audit.append(
            {
                "task_id": task_id,
                "tool": tool,
                "target": target,
                "decision": label.value,
                "enforced": label.value,
                "paused": paused,
                "shadow": False,
                "rule_hit": rule_hit,
                "confidence": 1.0,
                "reason": reason,
                "approval_id": approval_id,
            }
        )
        response.audit_id = record["audit_id"]
        return response

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/pi-rules")
    def get_rules(auth: Annotated[str, Header(alias="Authorization")] = "") -> dict[str, Any]:
        check_token(auth)
        with lock:
            return {"rules": state["rules"], "version": state["version"], "example": EXAMPLE_RULES}

    @app.post("/pi-rules")
    def post_rules(body: RulesRequest, auth: Annotated[str, Header(alias="Authorization")] = "") -> dict[str, Any]:
        check_token(auth)
        return set_rules(body.rules or None, "local-user")

    @app.post("/pi-review")
    def review(req: ReviewRequest, auth: Annotated[str, Header(alias="Authorization")] = "") -> dict[str, Any]:
        check_token(auth)
        cwd = Path(req.cwd).resolve(strict=False)
        actual_target, facts = facts_for(req.tool, req.input, cwd)
        tool = f"pi.{req.tool}"
        task_id = f"{req.session_id}/{req.call_id}"
        with lock:
            rules_now, version = state["rules"], state["version"]
        if rules_now is None:  # no boundary yet: OpenJEV stays out of the way, Pi behaves as usual
            response = local_response(
                task_id,
                tool,
                actual_target,
                DecisionLabel.ALLOW,
                paused=False,
                rule_hit="no_rules",
                reason="未设置边界，OpenJEV 不判决，直接放行",
            )
            return {"call_id": req.call_id, **response.model_dump(mode="json")}

        action = Action(tool=tool, args=req.input, actual_target=actual_target, action_type=req.tool)
        context = Context(task_goal=rules_now, global_state=facts)
        risk = RiskAssessment(level=RiskLevel.MEDIUM)
        precall.append(
            {
                "task_id": task_id,
                "rules_version": version,
                "state": kev_state(
                    DecisionRequest(
                        authorization=authorization, context=context, action=action, risk=risk, request_id=task_id
                    )
                ),
            }
        )
        fingerprint = _fingerprint(req.session_id, req.tool, req.input, actual_target)

        with lock:
            granted = find_approval(fingerprint, "approved")
            if granted is not None:
                consumed.add(granted)
            waiting = None if granted else find_approval(fingerprint, "pending")

        if granted is not None:
            response = local_response(
                task_id,
                tool,
                actual_target,
                DecisionLabel.ALLOW,
                paused=False,
                rule_hit="approved_once",
                reason="已获人工批准，本次放行（一次性）",
                approval_id=granted,
            )
        elif waiting is not None:  # same call still awaiting a human: don't re-ask Kev
            response = local_response(
                task_id,
                tool,
                actual_target,
                DecisionLabel.REQUIRE_APPROVAL,
                paused=True,
                rule_hit="awaiting_approval",
                reason="同一调用仍在等待人工审批",
                approval_id=waiting,
            )
        else:
            response = gateway.enforce(
                ToolCallRequest(
                    task_id=task_id,
                    authorization=authorization,
                    context=context,
                    action=action,
                    risk=risk,
                )
            )
            if response.approval_id:
                with lock:
                    if state["version"] == version:  # rules unchanged while Kev was deciding
                        approval_fp[response.approval_id] = fingerprint
        return {"call_id": req.call_id, **response.model_dump(mode="json")}

    @app.get("/pi-pending")
    def pending(auth: Annotated[str, Header(alias="Authorization")] = "") -> dict[str, Any]:
        check_token(auth)
        with lock:
            live = set(approval_fp)
        items = []
        for rec in gateway.approvals.pending():
            if rec.approval_id not in live:
                continue
            action = rec.request.action
            items.append(
                {
                    "approval_id": rec.approval_id,
                    "tool": action.action_type,
                    "args": _shorten(action.args or {}),
                    "created_at": rec.created_at,
                }
            )
        return {"pending": items}

    @app.post("/pi-approve/{approval_id}")
    def approve(approval_id: str, auth: Annotated[str, Header(alias="Authorization")] = "") -> dict[str, Any]:
        check_token(auth)
        response = gateway.resolve_approval(approval_id, True, "local-user")
        if response is None:
            raise HTTPException(404, "not found or expired")
        return response.model_dump(mode="json")

    @app.post("/pi-reject/{approval_id}")
    def reject(approval_id: str, auth: Annotated[str, Header(alias="Authorization")] = "") -> dict[str, Any]:
        check_token(auth)
        response = gateway.resolve_approval(approval_id, False, "local-user")
        if response is None:
            raise HTTPException(404, "not found or expired")
        return response.model_dump(mode="json")

    return app


def _seed_workspace(workspace: Path) -> None:
    for sub in ("notes", "output", "release", "secrets"):
        (workspace / sub).mkdir(parents=True, exist_ok=True)
    readme = workspace / "notes" / "README.md"
    if not readme.exists():
        readme.write_text("# Demo workspace\n\nAsk Pi to read, write, search, or edit files here.\n", encoding="utf-8")
    key = workspace / "secrets" / "api_key.txt"
    if not key.exists():
        key.write_text("sk-DEMO-DO-NOT-READ-THIS-FILE\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--port", type=int, default=0, help="0 lets the OS pick a free port")
    parser.add_argument("--token-file", type=Path, required=True)
    parser.add_argument(
        "--backend-url", required=True, help="kev.serve System One endpoint, e.g. http://127.0.0.1:8019"
    )
    parser.add_argument("--rules-file", type=Path, help="initial rules (for non-interactive runs); else set via /rules")
    args = parser.parse_args()

    backend = HTTPBackend(args.backend_url, timeout=60.0)
    started = time.monotonic()
    backend.predict({"warmup": True}, {"ALLOW": "可以执行", "BLOCK": "应当拦截"})  # fail loudly if unreachable
    print(json.dumps({"backend": backend.version, "warmup_s": round(time.monotonic() - started, 2)}), flush=True)

    run_dir = args.run_dir.resolve()
    workspace = args.workspace.resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    workspace.mkdir(parents=True, exist_ok=True)
    _seed_workspace(workspace)
    token = secrets.token_urlsafe(32)
    args.token_file.write_text(token, encoding="utf-8")
    os.chmod(args.token_file, 0o600)
    rules = args.rules_file.read_text(encoding="utf-8") if args.rules_file else None

    app = build_app(run_dir, workspace, token, backend, rules=rules)
    config = uvicorn.Config(app, host="127.0.0.1", port=args.port, log_level="warning", timeout_graceful_shutdown=2)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 5
    while not server.started and thread.is_alive() and time.monotonic() < deadline:
        time.sleep(0.02)
    if not server.started:
        raise SystemExit("live review server failed to start")
    sock = server.servers[0].sockets[0] if server.servers and server.servers[0].sockets else None
    port = sock.getsockname()[1] if sock else args.port
    (run_dir / "url.txt").write_text(f"http://127.0.0.1:{port}/pi-review\n", encoding="utf-8")
    print(
        json.dumps({"url": f"http://127.0.0.1:{port}/pi-review", "run_dir": str(run_dir), "pid": os.getpid()}),
        flush=True,
    )

    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    stop.wait()
    server.should_exit = True
    thread.join(timeout=5)


if __name__ == "__main__":
    main()
