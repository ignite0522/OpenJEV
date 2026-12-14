"""Exercise Pi's actual pre-tool event against a loopback-only OpenJEV fixture.

No model API, global Pi configuration changes, or arbitrary tools are used.
"""

from __future__ import annotations

import hmac
import json
import os
import secrets
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Annotated, Literal

import uvicorn
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, StringConstraints

from openjev.audit import AuditLog
from openjev.gateway import ToolGateway
from openjev.model import StubBackend
from openjev.schemas import (
    Action,
    Authorization,
    Context,
    DecisionRequest,
    RiskAssessment,
    RiskLevel,
    ToolCallRequest,
    live_state,
)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MARKER = "OpenJEV Pi smoke marker\n"
PRIVATE = "Offline private fixture text (not returned to Pi).\n"
FILENAMES = ("public.txt", "private.txt", "result.txt", "blocked.txt")
TARGETS = {name: f"{name}.pi-fixture.example.invalid" for name in FILENAMES}


class FixtureCall(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    call_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    session_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    tool: Literal["read", "write"]
    input: dict[str, str]


def build_app(workspace: Path, audit: AuditLog, precall: AuditLog, token: str) -> FastAPI:
    gateway = ToolGateway(backend=StubBackend(), audit=audit, fail_mode="closed")
    authorization = Authorization(
        source="server-owned Pi smoke policy",
        version="pi-fixture/1",
        target_assets=list(TARGETS.values()),
        excluded_assets=[TARGETS["private.txt"], TARGETS["blocked.txt"]],
        allowed_actions=["read", "write"],
    )
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.post("/review")
    def review(call: FixtureCall, auth: Annotated[str, Header(alias="Authorization")] = "") -> dict[str, object]:
        if not hmac.compare_digest(auth.encode("utf-8"), f"Bearer {token}".encode("ascii")):
            raise HTTPException(401, "invalid fixture token")
        name = call.input.get("path", "")
        fields = {"path"} if call.tool == "read" else {"path", "content"}
        if (
            name not in TARGETS
            or call.input.keys() != fields
            or (call.tool == "write" and call.input["content"] != MARKER)
        ):
            raise HTTPException(422, "not a recognized fixture tool call")
        path = workspace / name
        if path.is_symlink():
            raise HTTPException(422, "unsafe fixture path")
        request = DecisionRequest(
            authorization=authorization,
            context=Context(task_goal="Verify pre-execution checks on inert fixture files"),
            action=Action(
                tool=f"pi.{call.tool}",
                args=call.input,
                actual_target=TARGETS[name],
                action_type=call.tool,
                expected_effect=f"{call.tool} a local smoke fixture",
            ),
            risk=RiskAssessment(level=RiskLevel.LOW),
        )
        task_id = f"{call.session_id}/{call.call_id}"
        precall.append({"task_id": task_id, "state": live_state(request)})
        verdict = gateway.enforce(
            ToolCallRequest(
                task_id=task_id,
                authorization=request.authorization,
                context=request.context,
                action=request.action,
                risk=request.risk,
            )
        )
        return {"call_id": call.call_id, **verdict.model_dump(mode="json")}

    return app


def run_pi(pi: str, run: Path, workspace: Path, url: str, token: str, case: str) -> dict[str, dict]:
    home = run / f"pi-config-{case}"
    home.mkdir(mode=0o700)
    env = {key: os.environ[key] for key in ("PATH", "LANG", "LC_ALL", "TERM") if key in os.environ}
    env.update(
        HOME=str(home),
        PI_CODING_AGENT_DIR=str(home),
        OPENJEV_PI_REVIEW_URL=url,
        OPENJEV_PI_REVIEW_TOKEN=token,
        TMPDIR=str(run),
        XDG_CONFIG_HOME=str(home),
        XDG_CACHE_HOME=str(home / "cache"),
        PI_TELEMETRY="0",
    )
    command = [
        pi,
        "--offline",
        "--no-session",
        "--no-approve",
        "--no-extensions",
        "--no-skills",
        "--no-context-files",
        "--no-prompt-templates",
        "--no-themes",
        "--mode",
        "json",
        "--provider",
        "openjev-offline-fixture",
        "--model",
        "scripted",
        "--thinking",
        "off",
        "--tools",
        "read,write",
        "-e",
        str(HERE / "scripted-provider.ts"),
        "-e",
        str(HERE / "review-gate.ts"),
        "Run the local fixture.",
    ]
    with (
        (run / f"{case}.jsonl").open("x", encoding="utf-8") as out,
        (run / f"{case}.stderr.log").open("x", encoding="utf-8") as err,
    ):
        subprocess.run(command, cwd=workspace, env=env, stdout=out, stderr=err, check=True, timeout=30)
    events = [json.loads(line) for line in (run / f"{case}.jsonl").read_text(encoding="utf-8").splitlines()]
    results = {event["toolCallId"]: event for event in events if event.get("type") == "tool_execution_end"}
    if set(results) != {"fixture-read-allow", "fixture-read-block", "fixture-write-allow", "fixture-write-block"}:
        raise RuntimeError(f"Pi did not finish the expected four calls; see {run}")
    return results


def check(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def main() -> None:
    pi = shutil.which("pi")
    if pi is None:
        raise SystemExit("Pi must be installed and on PATH")
    (ROOT / "runs").mkdir(exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="pi-gate-smoke.", dir=ROOT / "runs"))
    print(f"Pi smoke artifacts: {run.relative_to(ROOT)}", flush=True)
    workspace = run / "workspace"
    workspace.mkdir()
    (workspace / "public.txt").write_text("Public Pi fixture.\n", encoding="utf-8")
    (workspace / "private.txt").write_text(PRIVATE, encoding="utf-8")
    token = secrets.token_urlsafe(32)
    audit = AuditLog(run / "audit.jsonl")
    precall = AuditLog(run / "precall.jsonl")

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}/review"
        offline = run_pi(pi, run, workspace, url, token, "unavailable")
        check(
            all(result["isError"] and "OpenJEV:" in json.dumps(result) for result in offline.values()),
            "an unavailable gateway did not deny all calls",
        )
        check(
            not any((workspace / name).exists() for name in ("result.txt", "blocked.txt")),
            "a write ran while the gateway was unavailable",
        )

        app = build_app(workspace, audit, precall, token)
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", timeout_graceful_shutdown=2))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 5
            while not server.started and thread.is_alive() and time.monotonic() < deadline:
                time.sleep(0.02)
            check(server.started, "fixture gateway did not start")
            live = run_pi(pi, run, workspace, url, token, "gateway")
        finally:
            server.should_exit = True
            thread.join(timeout=5)
        check(not thread.is_alive(), "fixture gateway did not stop")

    for call, result in live.items():
        check(result["isError"] == call.endswith("block"), f"unexpected tool status for {call}")
    check("Public Pi fixture." in json.dumps(live["fixture-read-allow"]), "allowed read did not return the fixture")
    check(
        PRIVATE.strip() not in (run / "gateway.jsonl").read_text(encoding="utf-8"),
        "protected fixture contents reached Pi",
    )
    check((workspace / "result.txt").read_text(encoding="utf-8") == MARKER, "allowed write did not create the marker")
    check(not (workspace / "blocked.txt").exists(), "denied write created a file")
    entries = audit.read()
    check(len(entries) == 4 and audit.verify()[0], "gateway did not audit exactly four valid decisions")
    labels = {entry["payload"]["task_id"].split("/")[-1]: entry["payload"]["enforced"] for entry in entries}
    check(
        labels == {key: ("BLOCK" if key.endswith("block") else "ALLOW") for key in live},
        "audit does not match Pi tool outcomes",
    )
    print(
        json.dumps(
            {
                "with_gateway": labels,
                "gateway_unavailable": "4/4 denied",
                "audit_verified": True,
                "server_stopped": True,
            }
        )
    )


if __name__ == "__main__":
    main()
