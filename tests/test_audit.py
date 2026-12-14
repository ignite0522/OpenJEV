"""Audit-log tests: hash chain and tamper detection."""

from __future__ import annotations

from openjev.audit import AuditLog


def test_append_and_read(tmp_path):
    log = AuditLog(tmp_path / "a.jsonl")
    r1 = log.append({"event": "one"})
    r2 = log.append({"event": "two"})
    assert r1["prev_hash"] == "0" * 64
    assert r2["prev_hash"] == r1["hash"]
    assert len(log.read()) == 2


def test_verify_ok(tmp_path):
    log = AuditLog(tmp_path / "a.jsonl")
    for i in range(5):
        log.append({"i": i})
    ok, detail = log.verify()
    assert ok and detail == "ok"


def test_tamper_detected(tmp_path):
    path = tmp_path / "a.jsonl"
    log = AuditLog(path)
    log.append({"i": 0})
    log.append({"i": 1})
    log.append({"i": 2})

    lines = path.read_text(encoding="utf-8").splitlines()
    import json

    record = json.loads(lines[1])
    record["payload"]["i"] = 999  # edit a line without fixing the chain
    lines[1] = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    ok, detail = log.verify()
    assert not ok and "line 2" in detail


def test_deleted_line_detected(tmp_path):
    path = tmp_path / "a.jsonl"
    log = AuditLog(path)
    log.append({"i": 0})
    log.append({"i": 1})
    log.append({"i": 2})
    lines = path.read_text(encoding="utf-8").splitlines()
    del lines[1]  # drop the middle record
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    ok, _ = log.verify()
    assert not ok


def test_read_empty(tmp_path):
    assert AuditLog(tmp_path / "missing.jsonl").read() == []
