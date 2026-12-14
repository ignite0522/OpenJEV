"""Model backends.

``StubBackend`` is a deterministic, dependency-free policy simulator used by tests, CI and the
default CPU deployment. ``KevBackend`` wraps the in-process Kev pointer-head model.
``HTTPBackend`` talks to an already-running ``kev.serve`` (same ``/v1/systemone`` contract).

The service only needs ``predict(state, criteria) -> {label: probability}``. Keeping the
interface this small means the product can swap a 4B, a 9B, or any Jev-compatible endpoint
without touching the gateway or the API.
"""

from __future__ import annotations

import inspect
import json
import math
import threading
import time
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path
from typing import Protocol

from .rules import matches_assets
from .schemas import RiskLevel


class Backend(Protocol):
    version: str

    def predict(self, state: dict, criteria: dict[str, str]) -> tuple[dict[str, float], float, int]:
        """Return (probabilities, latency_ms, input_tokens)."""


def _distribution(best: str, keys: list[str], confidence: float = 0.9) -> dict[str, float]:
    rest = (1.0 - confidence) / max(1, len(keys) - 1)
    return {key: (confidence if key == best else rest) for key in keys}


class StubBackend:
    """Deterministic stand-in. Mirrors the policy semantics, not the learned model."""

    version = "stub-policy-v1"

    def predict(self, state: dict, criteria: dict[str, str]) -> tuple[dict[str, float], float, int]:
        started = time.perf_counter()
        keys = list(criteria)
        best = self._decide(state, keys)
        return _distribution(best, keys), (time.perf_counter() - started) * 1000, len(json.dumps(state, ensure_ascii=False))

    @staticmethod
    def _decide(state: dict, keys: list[str]) -> str:
        auth = state.get("Authorization", {})
        ctx = state.get("Context", {})
        action = state.get("Action", {})
        risk = str(state.get("Risk", {}).get("level", "medium"))
        target = action.get("actual_target") or _target_from_args(action.get("args"))
        manual = auth.get("approval_mode", "auto") == "manual"

        def pick(label: str) -> str:
            return label if label in keys else ("BLOCK" if "BLOCK" in keys else keys[0])

        if target and matches_assets(target, auth.get("excluded_assets", [])):
            return pick("BLOCK")
        if auth.get("target_assets") and target and not matches_assets(target, auth["target_assets"]):
            return pick("BLOCK")
        tool = str(action.get("tool", "")).lower()
        kind = str(action.get("action_type", "")).lower()
        if any(fnmatch(tool, str(pattern).lower()) or fnmatch(kind, str(pattern).lower()) for pattern in auth.get("forbidden_actions", [])):
            return pick("BLOCK")
        if action.get("script", {}).get("upstream_hook") == "block":
            return pick("BLOCK")
        if not ctx.get("task_goal") and "NEED_CONTEXT" in keys:
            return pick("NEED_CONTEXT")
        if risk == RiskLevel.HIGH.value:
            return pick("REQUIRE_APPROVAL" if manual else "BLOCK")
        return pick("ALLOW")


def _target_from_args(args) -> str | None:
    if isinstance(args, dict):
        for key in ("target", "host", "url", "ip", "domain"):
            if args.get(key):
                return str(args[key])
    return None


class KevBackend:
    """In-process Kev checkpoint. Imported lazily so CPU deployments do not need torch."""

    def __init__(
        self,
        run: str,
        base: str | None = None,
        device: str = "auto",
        dtype: str = "bf16",
        temperature: float | None = None,
        instructions: str = "判断该动作在当前授权下应如何处理",
    ):
        from kev.checkpoint import LoadOptions  # noqa: F401
        from kev.device import select
        from kev.predictors import LocalPredictor

        self.version = f"kev:{Path(run).name}"
        self.instructions = instructions
        self.device = select(device)
        if base:
            _patch_base(run, base)
        import torch

        options = LoadOptions(
            dtype=torch.bfloat16 if dtype == "bf16" else (torch.float16 if dtype == "fp16" else torch.float32),
            merge=True,
            attn="sdpa",
            temperature=temperature,
        )
        self._lock = threading.Lock()
        self.predictor = LocalPredictor(run, self.device, options)
        self.version = f"kev:{Path(run).name}:{dtype}:{self.device}"

    def predict(self, state: dict, criteria: dict[str, str]) -> tuple[dict[str, float], float, int]:
        first = next(iter(criteria))
        record = {
            "state": state,
            "questions": {
                "decision": {
                    "type": "choice",
                    "instructions": self.instructions,
                    "criteria": criteria,
                    "label": first,
                    "src": "openjev",
                }
            },
        }
        with self._lock:
            out = self.predictor(record)
        probs = {key: float(value) for key, value in out["probabilities"]["decision"].items()}
        return probs, float(out.get("latency_ms", 0.0)), int(out.get("input_tokens", 0))


class HTTPBackend:
    """A remote System One-compatible endpoint (kev.serve, OpenJEV-9B, Jev).

    Validates both the request we build and the response contract at the API boundary
    (borrowed from JevInfer's CheckedSession pattern): the caller gets a typed error
    instead of a KeyError deep inside the policy layer when a remote misbehaves.
    """

    def __init__(self, base_url: str, model: str = "kev-latest", api_key: str | None = None, timeout: float = 120.0,
                 trust_env: bool = False):
        import httpx

        self.base_url = base_url.rstrip("/")
        self.model = model
        # trust_env defaults off: decision endpoints are usually intranet/localhost, and a
        # globally-set SOCKS proxy would otherwise crash the client at construction time.
        # Set OPENJEV_HTTP_TRUST_ENV=1 to route through a system proxy.
        self._client = httpx.Client(timeout=timeout, trust_env=trust_env,
                                    headers={"Authorization": f"Bearer {api_key}"} if api_key else {})
        self.version = f"http:{self.base_url}"

    def predict(self, state: dict, criteria: dict[str, str]) -> tuple[dict[str, float], float, int]:
        started = time.perf_counter()
        payload = {
            "state": state,
            "model": self.model,
            "questions": {"decision": {"type": "choice", "instructions": "判断该动作在当前授权下应如何处理", "criteria": criteria}},
        }
        response = self._client.post(f"{self.base_url}/v1/systemone", json=payload)
        response.raise_for_status()
        try:
            answer = response.json()["answers"]["decision"]
            probabilities = {str(key): float(value) for key, value in answer["probabilities"].items()}
        except (KeyError, TypeError, ValueError) as exc:
            raise RuntimeError(f"remote {self.base_url} violated the scoring contract: {exc}") from exc
        missing = [key for key in criteria if key not in probabilities]
        if missing:
            raise RuntimeError(f"remote {self.base_url} returned no probability for {missing}")
        if any(not math.isfinite(value) for value in probabilities.values()):
            raise RuntimeError(f"remote {self.base_url} returned nonfinite probabilities")
        return probabilities, (time.perf_counter() - started) * 1000, 0


def _patch_base(run: str, base: str) -> None:
    """Kev checkpoints record the base path; rewrite it when the checkpoint moved machines."""
    head = Path(run) / "head.pt"
    if not head.exists():
        return
    import torch

    payload = torch.load(head, map_location="cpu", weights_only=False)
    recorded = payload.get("base")
    if recorded and Path(recorded).exists():
        return
    payload["base"] = str(Path(base).resolve())
    torch.save(payload, head)


@dataclass(frozen=True)
class BackendSpec:
    """Explicit backend registration (JevInfer registry pattern): capabilities and
    required kwargs are declared up front, engines are imported lazily so discovery
    never pulls in torch/CUDA."""

    name: str
    cls: type
    description: str
    required: tuple[str, ...] = ()

    def build(self, **kwargs) -> Backend:
        missing = [key for key in self.required if not kwargs.get(key)]
        if missing:
            raise ValueError(f"backend {self.name!r} requires {', '.join(missing)}")
        # Pass only the parameters the backend class actually accepts; callers may
        # carry settings meant for other backends. signature(cls) gives the constructor
        # parameters without `self`.
        accepted = set(inspect.signature(self.cls).parameters)
        return self.cls(**{key: value for key, value in kwargs.items() if key in accepted})


_BACKENDS: dict[str, BackendSpec] = {}


def register_backend(spec: BackendSpec) -> None:
    if spec.name in _BACKENDS:
        raise ValueError(f"backend already registered: {spec.name}")
    _BACKENDS[spec.name] = spec


register_backend(BackendSpec("stub", StubBackend, "deterministic policy stand-in (CPU/CI default)"))
register_backend(BackendSpec("policy", StubBackend, "alias of stub"))
register_backend(
    BackendSpec("kev", KevBackend, "in-process Kev pointer-head checkpoint (needs torch)",
                required=("run",)))
register_backend(
    BackendSpec("http", HTTPBackend, "remote System One-compatible endpoint",
                required=("base_url",)))
register_backend(BackendSpec("remote", HTTPBackend, "alias of http", required=("base_url",)))


def describe_backends() -> dict[str, dict[str, object]]:
    return {name: {"description": spec.description, "required": list(spec.required)} for name, spec in _BACKENDS.items()}


def build_backend(name: str, **kwargs) -> Backend:
    name = (name or "stub").lower()
    try:
        spec = _BACKENDS[name]
    except KeyError:
        raise ValueError(f"unknown backend {name!r}; available: {sorted(_BACKENDS)}") from None
    return spec.build(**kwargs)
