"""Typed Python client for the OpenJEV service and gateway.

Thin wrapper over httpx with bounded retries on transport errors and 5xx. Returns parsed
Pydantic models so callers get the same types the service produces.
"""

from __future__ import annotations

import time
from typing import Any

import httpx

from .schemas import DecisionRequest, DecisionResponse, ToolCallRequest, ToolCallResponse


class OpenJEVError(RuntimeError):
    pass


class OpenJEVClient:
    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8008",
        api_key: str | None = None,
        timeout: float = 30.0,
        retries: int = 2,
        backoff: float = 0.2,
        trust_env: bool = False,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.retries = retries
        self.backoff = backoff
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        # trust_env defaults off: an OpenJEV endpoint is normally intranet/localhost, and a
        # globally-set SOCKS/HTTP proxy would otherwise crash the client at construction.
        self._client = httpx.Client(base_url=self.base_url, timeout=timeout, headers=headers, trust_env=trust_env)

    def __enter__(self) -> OpenJEVClient:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    # -- low level ------------------------------------------------------------------------

    def _request(self, method: str, path: str, *, json: Any = None, params: Any = None) -> Any:
        last: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                response = self._client.request(method, path, json=json, params=params)
            except httpx.TransportError as exc:
                last = exc
            else:
                if response.status_code < 500:
                    if response.status_code >= 400:
                        raise OpenJEVError(f"{method} {path} -> {response.status_code}: {response.text}")
                    return response.json()
                last = OpenJEVError(f"{method} {path} -> {response.status_code}: {response.text}")
            if attempt < self.retries:
                time.sleep(self.backoff * (2**attempt))
        raise OpenJEVError(f"{method} {path} failed after {self.retries + 1} attempts: {last}")

    # -- decision -------------------------------------------------------------------------

    def health(self) -> dict[str, Any]:
        return self._request("GET", "/healthz")

    def schema(self) -> dict[str, Any]:
        return self._request("GET", "/v1/schema")

    def decide(self, request: DecisionRequest | dict[str, Any]) -> DecisionResponse:
        payload = request.model_dump(mode="json") if isinstance(request, DecisionRequest) else request
        return DecisionResponse.model_validate(self._request("POST", "/v1/decision", json=payload))

    # -- gateway --------------------------------------------------------------------------

    def enforce(self, call: ToolCallRequest | dict[str, Any]) -> ToolCallResponse:
        payload = call.model_dump(mode="json") if isinstance(call, ToolCallRequest) else call
        return ToolCallResponse.model_validate(self._request("POST", "/v1/gateway/call", json=payload))

    def pending_approvals(self, task_id: str | None = None) -> list[dict[str, Any]]:
        params = {"task_id": task_id} if task_id else None
        return self._request("GET", "/v1/gateway/approvals", params=params)["approvals"]

    def resolve_approval(self, approval_id: str, approved: bool, decided_by: str | None = None) -> ToolCallResponse:
        payload = {"approved": approved, "decided_by": decided_by}
        data = self._request("POST", f"/v1/gateway/approvals/{approval_id}/resolve", json=payload)
        return ToolCallResponse.model_validate(data)

    def verify_audit(self) -> dict[str, Any]:
        return self._request("GET", "/v1/gateway/audit/verify")
