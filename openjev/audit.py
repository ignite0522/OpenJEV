"""Append-only, hash-chained audit log.

Every decision the gateway makes is written as one JSON line carrying the hash of the previous
line, so a removed or edited line is detectable by ``verify()``. The file lock is POSIX ``flock``
when available and a process-local lock otherwise (Windows dev machines / tests).
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import uuid
from collections.abc import Iterable
from pathlib import Path
from typing import Any

try:  # pragma: no cover - platform dependent
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]


def _hash(payload: dict[str, Any]) -> str:
    body = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(body).hexdigest()


class AuditLog:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def append(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            prev = self._last_hash()
            record = {
                "audit_id": uuid.uuid4().hex,
                "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "prev_hash": prev,
                "payload": payload,
            }
            record["hash"] = _hash({k: record[k] for k in ("audit_id", "ts", "prev_hash", "payload")})
            line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
            with self.path.open("a", encoding="utf-8") as fh:
                if fcntl is not None:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
                try:
                    fh.write(line)
                    fh.flush()
                    os.fsync(fh.fileno())
                finally:
                    if fcntl is not None:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            return record

    def _last_hash(self) -> str:
        if not self.path.exists() or self.path.stat().st_size == 0:
            return "0" * 64
        with self.path.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - 8192))
            tail = fh.read().decode("utf-8", "replace").strip().splitlines()
        return json.loads(tail[-1])["hash"] if tail else "0" * 64

    def read(self, limit: int = 100) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        lines = self.path.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines[-limit:] if line.strip()]

    def verify(self) -> tuple[bool, str]:
        return self.verify_lines(self.path.read_text(encoding="utf-8").splitlines())

    @staticmethod
    def verify_lines(lines: Iterable[str]) -> tuple[bool, str]:
        """Verify a captured snapshot without reopening its source file."""
        prev = "0" * 64
        for number, line in enumerate(lines, 1):
            if not line.strip():
                continue
            record = json.loads(line)
            expected = _hash({k: record[k] for k in ("audit_id", "ts", "prev_hash", "payload")})
            if record.get("prev_hash") != prev:
                return False, f"line {number}: prev_hash mismatch"
            if record.get("hash") != expected:
                return False, f"line {number}: hash mismatch"
            prev = record["hash"]
        return True, "ok"
