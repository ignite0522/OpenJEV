"""Environment-driven settings shared by the service and the gateway."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    backend: str = "stub"
    model_path: str = ""
    base_path: str = ""
    device: str = "auto"
    dtype: str = "bf16"
    api_key: str | None = None
    policy_version: str = "openjev/1.0"
    service_url: str = "http://127.0.0.1:8008"
    audit_path: str = "runs/audit.jsonl"
    shadow: bool = False
    fail_mode: str = "closed"
    rules_enabled: bool = True
    approval_ttl_seconds: int = 3600

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        source: Mapping[str, str] = env if env is not None else os.environ

        def flag(name: str, default: bool = False) -> bool:
            raw = source.get(name)
            if raw is None:
                return default
            return raw.strip().lower() in ("1", "true", "yes", "on")

        return cls(
            backend=source.get("OPENJEV_BACKEND", "stub"),
            model_path=source.get("OPENJEV_MODEL_PATH", ""),
            base_path=source.get("OPENJEV_BASE_PATH", ""),
            device=source.get("OPENJEV_DEVICE", "auto"),
            dtype=source.get("OPENJEV_DTYPE", "bf16"),
            api_key=source.get("OPENJEV_API_KEY") or None,
            policy_version=source.get("OPENJEV_POLICY_VERSION", "openjev/1.0"),
            service_url=source.get("OPENJEV_SERVICE_URL", "http://127.0.0.1:8008"),
            audit_path=source.get("OPENJEV_AUDIT_PATH", "runs/audit.jsonl"),
            shadow=flag("OPENJEV_SHADOW", False),
            fail_mode=source.get("OPENJEV_FAIL_MODE", "closed").lower(),
            rules_enabled=not flag("OPENJEV_RULES_DISABLED", False),
            approval_ttl_seconds=int(source.get("OPENJEV_APPROVAL_TTL", "3600")),
        )
