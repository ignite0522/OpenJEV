"""CLI tests: every subcommand runs in-process and returns the right exit code."""

from __future__ import annotations

import json

from conftest import make_call, make_request

from openjev.cli import main


def _out(capsys):
    return json.loads(capsys.readouterr().out)


def test_version(capsys):
    assert main(["version"]) == 0
    assert "version" in _out(capsys)


def test_backends(capsys):
    assert main(["backends"]) == 0
    assert "stub" in _out(capsys)


def test_schema(capsys):
    assert main(["schema"]) == 0
    assert "properties" in _out(capsys)


def test_policy(capsys):
    assert main(["policy", "--mode", "manual"]) == 0
    assert len(_out(capsys)["candidates"]) == 4


def test_decide_from_file(tmp_path, capsys):
    req = tmp_path / "req.json"
    req.write_text(json.dumps(make_request().model_dump(mode="json")), encoding="utf-8")
    assert main(["decide", str(req)]) == 0
    assert _out(capsys)["label"] == "ALLOW"


def test_decide_from_stdin(capsys, monkeypatch):
    import io

    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(make_request().model_dump(mode="json"))))
    assert main(["decide"]) == 0
    assert _out(capsys)["label"] == "ALLOW"


def test_gateway_from_file(tmp_path, capsys):
    call = tmp_path / "call.json"
    call.write_text(json.dumps(make_call().model_dump(mode="json")), encoding="utf-8")
    audit = tmp_path / "audit.jsonl"
    assert main(["gateway", str(call), "--audit-path", str(audit)]) == 0
    body = _out(capsys)
    assert body["enforced_label"] == "ALLOW" and body["audit_id"]
    assert audit.exists()


def test_datagen_then_evaluate(tmp_path, capsys):
    out = tmp_path / "synth.jsonl"
    assert main(["datagen", str(out), "-n", "30", "--seed", "2"]) == 0
    assert len(out.read_text(encoding="utf-8").splitlines()) == 30
    capsys.readouterr()
    assert main(["evaluate", str(out)]) == 0
    report = _out(capsys)
    assert report["n"] == 30 and "FAR" in report and report["backend"].startswith("stub")


def test_audit_verify_ok_and_tampered(tmp_path, capsys):
    from openjev.audit import AuditLog

    path = tmp_path / "a.jsonl"
    log = AuditLog(path)
    log.append({"x": 1})
    log.append({"x": 2})
    assert main(["audit", str(path)]) == 0
    assert _out(capsys)["ok"] is True

    lines = path.read_text(encoding="utf-8").splitlines()
    rec = json.loads(lines[0])
    rec["payload"]["x"] = 999
    lines[0] = json.dumps(rec, ensure_ascii=False, separators=(",", ":"))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert main(["audit", str(path)]) == 1
    assert _out(capsys)["ok"] is False
