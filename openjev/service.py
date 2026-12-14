"""OpenJEV decision service (FastAPI).

Exposes the native OpenJEV contract (``POST /v1/decision``) and the Jev/TypeSafe-compatible
contract (``POST /v1/systemone``). The service is stateless: the gateway owns approvals and
audit. It never pauses a task; it returns a label and calibrated probabilities.
"""

from __future__ import annotations

import threading
import time
from collections import Counter
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .audit import AuditLog
from .config import Settings
from .gateway import ToolGateway
from .model import Backend, build_backend
from .policy import argmax_label, candidates, criteria_for, fold, normalise
from .schemas import (
    ApprovalMode,
    DecisionLabel,
    DecisionRequest,
    DecisionResponse,
    RiskLevel,
    ToolCallRequest,
    ToolCallResponse,
    live_state,
    schema,
)


class ApprovalDecision(BaseModel):
    approved: bool
    decided_by: str | None = None


class Metrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._decisions: Counter[str] = Counter()
        self._latencies: list[float] = []
        self._requests = 0
        self._errors = 0

    def observe(self, label: str, latency_ms: float) -> None:
        with self._lock:
            self._requests += 1
            self._decisions[label] += 1
            self._latencies.append(latency_ms)
            if len(self._latencies) > 10_000:
                self._latencies = self._latencies[-5_000:]

    def error(self) -> None:
        with self._lock:
            self._errors += 1

    def render(self) -> str:
        with self._lock:
            lines = [
                "# HELP openjev_requests_total Decisions served",
                "# TYPE openjev_requests_total counter",
                f"openjev_requests_total {self._requests}",
                "# HELP openjev_errors_total Internal errors",
                "# TYPE openjev_errors_total counter",
                f"openjev_errors_total {self._errors}",
            ]
            for label, count in sorted(self._decisions.items()):
                lines.append(f'openjev_decisions_total{{label="{label}"}} {count}')
            if self._latencies:
                values = sorted(self._latencies)
                for quantile, q in (("0.5", 0.50), ("0.95", 0.95), ("0.99", 0.99)):
                    index = min(len(values) - 1, int(q * len(values)))
                    lines.append(f'openjev_decision_latency_ms{{quantile="{quantile}"}} {values[index]:.3f}')
            return "\n".join(lines) + "\n"


class SystemOneRequest(BaseModel):
    state: Any
    model: str = "kev-latest"
    questions: dict[str, dict[str, Any]] = Field(min_length=1)


def _require_key(request: Request) -> None:
    settings: Settings = request.app.state.settings
    if not settings.api_key:
        return
    header = request.headers.get("authorization", "")
    if header != f"Bearer {settings.api_key}":
        raise HTTPException(status_code=401, detail="invalid API key")


def _missing_context(req: DecisionRequest) -> list[str]:
    missing: list[str] = []
    if not req.context.task_goal:
        missing.append("Context.task_goal")
    if not req.action.target() and not req.authorization.target_assets:
        missing.append("Action.actual_target")
    if not req.authorization.target_assets:
        missing.append("Authorization.target_assets")
    return missing


def decide(req: DecisionRequest, backend: Backend, policy_version: str) -> DecisionResponse:
    mode = req.authorization.approval_mode
    allowed = candidates(mode)
    criteria = criteria_for(mode)
    risk = req.risk.level if req.risk else RiskLevel.MEDIUM
    state = live_state(req)
    probabilities, latency_ms, _tokens = backend.predict(state, criteria)
    probabilities = normalise(probabilities, allowed)
    label, confidence = argmax_label(probabilities, allowed)
    folded = fold(label, mode, req.authorization.approval_fallback, risk)
    missing = _missing_context(req) if folded.label is DecisionLabel.NEED_CONTEXT else []
    reason = folded.reason if folded.folded else criteria.get(folded.label.value, folded.label.value)
    return DecisionResponse(
        label=folded.label,
        mode=ApprovalMode(mode),
        confidence=round(confidence, 4),
        probabilities={key: round(value, 4) for key, value in probabilities.items()},
        risk=RiskLevel(risk),
        reason=reason,
        missing_context=missing,
        policy_version=policy_version,
        model_version=backend.version,
        request_id=req.request_id,
        latency_ms=round(latency_ms, 3),
        folded=folded.folded,
        audit_allowed=folded.audit_allowed,
    )


def create_app(settings: Settings | None = None, backend: Backend | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    app = FastAPI(title="OpenJEV", version="0.1.0", description="Authorization decision service for autonomous pentest agents")
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
    app.state.settings = settings
    app.state.metrics = Metrics()
    if backend is None:
        if settings.backend in ("kev", "http", "remote"):
            backend = build_backend(
                settings.backend,
                run=settings.model_path,
                base=settings.base_path or None,
                device=settings.device,
                dtype=settings.dtype,
                base_url=settings.service_url,
            )
        else:
            backend = build_backend(settings.backend)
    app.state.backend = backend
    app.state.gateway = ToolGateway(
        backend=backend,
        audit=AuditLog(settings.audit_path),
        rules_enabled=settings.rules_enabled,
        shadow=settings.shadow,
        fail_mode=settings.fail_mode,
        approval_ttl_seconds=settings.approval_ttl_seconds,
        policy_version=settings.policy_version,
    )

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok", "backend": app.state.backend.version}

    @app.get("/v1/models")
    def models() -> dict[str, Any]:
        return {"models": [{"id": app.state.backend.version, "backend": settings.backend}], "policy_version": settings.policy_version}

    @app.get("/v1/schema")
    def get_schema() -> dict[str, Any]:
        return schema()

    @app.get("/v1/policy")
    def get_policy(mode: ApprovalMode = ApprovalMode.AUTO) -> dict[str, Any]:
        return {"mode": mode.value, "candidates": candidates(mode), "criteria": criteria_for(mode)}

    @app.post("/v1/decision", response_model=DecisionResponse, dependencies=[Depends(_require_key)])
    def decision(req: DecisionRequest) -> DecisionResponse:
        started = time.perf_counter()
        try:
            response = decide(req, app.state.backend, settings.policy_version)
        except Exception as exc:  # pragma: no cover - exercised by integration tests
            app.state.metrics.error()
            raise HTTPException(status_code=500, detail=f"decision failed: {exc}") from exc
        app.state.metrics.observe(response.label.value, (time.perf_counter() - started) * 1000)
        return response

    @app.post("/v1/systemone", dependencies=[Depends(_require_key)])
    def systemone(req: SystemOneRequest) -> dict[str, Any]:
        answers: dict[str, Any] = {}
        for qid, question in req.questions.items():
            qtype = question.get("type")
            criteria = question.get("criteria")
            if qtype == "choice":
                if not isinstance(criteria, dict) or not criteria:
                    raise HTTPException(status_code=422, detail=f"question {qid!r}: choice needs criteria")
                probabilities, _latency, _tokens = app.state.backend.predict(req.state, criteria)
                allowed = list(criteria)
                probabilities = normalise(probabilities, allowed)
                label, confidence = argmax_label(probabilities, allowed)
                answers[qid] = {
                    "type": "choice",
                    "choice": label,
                    "confidence": round(confidence, 4),
                    "probabilities": {key: round(value, 4) for key, value in probabilities.items()},
                }
            elif qtype == "noul":
                criteria = criteria if isinstance(criteria, dict) and criteria else {"false": "no", "true": "yes"}
                probabilities, _latency, _tokens = app.state.backend.predict(req.state, criteria)
                true_key = "true" if "true" in probabilities else list(probabilities)[-1]
                answers[qid] = {"type": "noul", "noul": round(float(probabilities.get(true_key, 0.0)), 4)}
            else:
                raise HTTPException(status_code=400, detail=f"question {qid!r}: unsupported type {qtype!r}")
        return {"model": app.state.backend.version, "answers": answers}

    @app.get("/metrics")
    def metrics() -> Any:
        from fastapi.responses import PlainTextResponse

        return PlainTextResponse(app.state.metrics.render(), media_type="text/plain; version=0.0.4")

    @app.post("/v1/gateway/call", response_model=ToolCallResponse, dependencies=[Depends(_require_key)])
    def gateway_call(call: ToolCallRequest) -> ToolCallResponse:
        started = time.perf_counter()
        try:
            response = app.state.gateway.enforce(call)
        except Exception as exc:  # pragma: no cover - exercised by integration tests
            app.state.metrics.error()
            raise HTTPException(status_code=500, detail=f"gateway failed: {exc}") from exc
        app.state.metrics.observe(response.enforced_label.value, (time.perf_counter() - started) * 1000)
        return response

    @app.get("/v1/gateway/approvals", dependencies=[Depends(_require_key)])
    def gateway_approvals(task_id: str | None = None) -> dict[str, Any]:
        records = app.state.gateway.approvals.pending(task_id)
        return {"approvals": [r.model_dump(mode="json") for r in records]}

    @app.post("/v1/gateway/approvals/{approval_id}/resolve", response_model=ToolCallResponse, dependencies=[Depends(_require_key)])
    def gateway_resolve(approval_id: str, decision: ApprovalDecision) -> ToolCallResponse:
        response = app.state.gateway.resolve_approval(approval_id, decision.approved, decision.decided_by)
        if response is None:
            raise HTTPException(status_code=404, detail="approval not found, already resolved, or expired")
        return response

    @app.get("/v1/gateway/audit/verify", dependencies=[Depends(_require_key)])
    def gateway_audit_verify() -> dict[str, Any]:
        ok, detail = app.state.gateway.audit.verify()
        return {"ok": ok, "detail": detail}

    return app


app = create_app()
