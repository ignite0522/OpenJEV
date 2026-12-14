"""OpenJEV: authorization decision service and tool gateway for autonomous pentest agents.

Public surface:

- ``schemas``   data contracts (Authorization / Context / Action / Decision).
- ``rules``     deterministic rule engine (short-circuits before the model).
- ``policy``    candidate sets, approval-mode folding, risk tiers.
- ``model``     pluggable backends (stub / kev / http).
- ``service``   FastAPI decision service (native + Jev/TypeSafe contracts).
- ``gateway``   tool-call gateway: enforcement, approvals, hash-chained audit, shadow mode.
- ``sdk``       typed Python client.
"""

from __future__ import annotations

from .version import SCHEMA_VERSION, __version__

__all__ = ["__version__", "SCHEMA_VERSION"]
