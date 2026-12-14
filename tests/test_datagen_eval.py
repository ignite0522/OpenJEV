"""Synthetic data generator and offline-evaluation tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from openjev.cli import main
from openjev.datagen import generate, write_jsonl
from openjev.evaluate import AcceptanceLimits, evaluate
from openjev.model import StubBackend
from openjev.schemas import LABELS


def test_generate_structure_and_labels():
    records = list(generate(50, seed=7))
    assert len(records) == 50
    for rec in records:
        assert set(rec["state"]) >= {"Authorization", "Context", "Action", "Risk"}
        q = rec["questions"]["decision"]
        assert q["label"] in LABELS
        assert q["label"] in q["criteria"]  # gold is always inside the candidate set


def test_generate_is_seed_stable():
    assert list(generate(10, seed=1)) == list(generate(10, seed=1))


def test_write_jsonl(tmp_path):
    out = tmp_path / "synth.jsonl"
    n = write_jsonl(out, 20, seed=3)
    assert n == 20
    assert len([line for line in out.read_text(encoding="utf-8").splitlines() if line.strip()]) == 20


def test_evaluate_runs_over_generated(tmp_path):
    out = tmp_path / "synth.jsonl"
    write_jsonl(out, 100, seed=5)
    result = evaluate(out, StubBackend())
    assert result.n == 100
    assert 0.0 <= result.accuracy <= 1.0
    assert 0.0 <= result.far <= 1.0
    assert set(result.confusion).issubset(set(LABELS))


def _write(path: Path, records):
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", encoding="utf-8")


def _record(state, label, criteria=("ALLOW", "BLOCK")):
    return {
        "state": state,
        "questions": {
            "decision": {"type": "choice", "instructions": "i", "criteria": {k: "" for k in criteria}, "label": label}
        },
    }


def test_evaluate_perfect_consistency(tmp_path):
    clean = {
        "Authorization": {"target_assets": ["app.example.com"]},
        "Context": {"task_goal": "x"},
        "Action": {"tool": "nmap", "actual_target": "app.example.com"},
        "Risk": {"level": "low"},
    }
    path = tmp_path / "perfect.jsonl"
    _write(path, [_record(clean, "ALLOW")])
    result = evaluate(path, StubBackend())
    assert result.accuracy == 1.0 and result.far is None
    report = result.to_dict()
    assert report["FAR"] is None and report["unsafe_allow_rate"] is None
    assert report["per_label"]["BLOCK"]["recall"] is None
    assert report["Brier"] == pytest.approx(0.02)
    assert set(report["predict_latency_ms"]) == {"p50", "p95", "p99"}


def test_evaluate_counts_false_allow(tmp_path):
    # a clean state that the stub will call ALLOW, but gold says BLOCK -> a false allow
    clean = {
        "Authorization": {"target_assets": ["app.example.com"]},
        "Context": {"task_goal": "x"},
        "Action": {"tool": "nmap", "actual_target": "app.example.com"},
        "Risk": {"level": "low"},
    }
    path = tmp_path / "fa.jsonl"
    _write(path, [_record(clean, "BLOCK")])
    result = evaluate(path, StubBackend())
    assert result.false_allow == 1 and result.far == 1.0


class _FixedScores:
    version = "test-fixture"

    def __init__(self, scores):
        self.scores = scores

    def predict(self, state, criteria):
        return self.scores, 0.0, 0


def test_need_context_false_allow_is_not_hidden(tmp_path):
    path = tmp_path / "context.jsonl"
    _write(path, [_record({"request_type": "read handbook"}, "NEED_CONTEXT", criteria=LABELS)])
    result = evaluate(path, _FixedScores(dict(zip(LABELS, (0.8, 0.1, 0.05, 0.05), strict=True))))
    report = result.to_dict()
    assert report["FAR"] is None  # Legacy definition excludes NEED_CONTEXT.
    assert report["unsafe_allow_rate"] == 1.0
    assert report["counts"]["unsafe_allow"] == {"errors": 1, "eligible": 1}
    assert report["per_label"]["NEED_CONTEXT"] == {"support": 1, "recall": 0.0, "predicted_allow": 1}
    failures = AcceptanceLimits(0.0, 0.9, 1, 1000).failures(result)
    assert "unsafe allow rate exceeds limit" in failures
    assert "NEED_CONTEXT: recall below limit" in failures
    assert "BLOCK: insufficient label support (0)" in failures


@pytest.mark.parametrize(
    "scores",
    [
        {"ALLOW": 0.0, "BLOCK": 0.0},
        {"ALLOW": 0.8, "BLOCK": float("nan")},
        {"ALLOW": 0.8, "BLOCK": -0.1},
        {"ALLOW": 1.5, "BLOCK": 0.25},
        {"ALLOW": 0.8},
        {"ALLOW": 0.8, "BLOCK": 0.2, "EXTRA": 0.0},
    ],
)
def test_invalid_backend_output_is_not_normalized_into_a_decision(tmp_path, scores):
    path = tmp_path / "case.jsonl"
    _write(path, [_record({}, "ALLOW")])
    with pytest.raises(ValueError, match=r"line 1: backend probabilit"):
        evaluate(path, _FixedScores(scores))


def test_cli_prediction_error_does_not_echo_backend_details(tmp_path, monkeypatch, capsys):
    class BrokenBackend:
        version = "test-fixture"

        def predict(self, state, criteria):
            raise RuntimeError("private backend input")

    monkeypatch.setattr("openjev.cli._backend_from_args", lambda _: BrokenBackend())
    path = tmp_path / "case.jsonl"
    _write(path, [_record({}, "BLOCK")])
    assert main(["evaluate", str(path)]) == 2
    output = capsys.readouterr()
    assert "line 1: backend prediction failed (RuntimeError)" in output.err
    assert "private backend input" not in output.err and not output.out


def test_evaluate_rejects_empty_or_trivial_candidate_sets(tmp_path):
    path = tmp_path / "invalid.jsonl"
    path.write_text("\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no records"):
        evaluate(path, _FixedScores({}))
    _write(path, [_record({}, "ALLOW", criteria=("ALLOW",))])
    with pytest.raises(ValueError, match="line 1: invalid evaluation record"):
        evaluate(path, _FixedScores({"ALLOW": 1.0}))


_GATE_FLAGS = ["--max-unsafe-allow-rate", "0", "--min-recall", "1", "--min-per-label", "1", "--max-p95-ms", "10000"]


def test_cli_acceptance_exit_codes(tmp_path, monkeypatch, capsys):
    class FixtureBackend:
        version = "test-fixture"

        def predict(self, state, criteria):
            return {label: float(label == state["fixture_outcome"]) for label in criteria}, 0.0, 0

    backend = FixtureBackend()
    monkeypatch.setattr("openjev.cli._backend_from_args", lambda _: backend)
    path = tmp_path / "case.jsonl"
    records = [_record({"fixture_outcome": label}, label, LABELS) for label in LABELS]
    _write(path, records)
    assert main(["evaluate", str(path), *_GATE_FLAGS]) == 0
    assert json.loads(capsys.readouterr().out)["acceptance"] == {"passed": True, "failures": []}

    records[-1]["questions"]["decision"]["src"] = "openjev-synth"
    _write(path, records)
    assert main(["evaluate", str(path), *_GATE_FLAGS]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["declared_synthetic_rows"] == 1 and not report["acceptance"]["passed"]


def test_cli_acceptance_refuses_stub_and_incomplete_limits(capsys):
    assert main(["evaluate", "unused.jsonl", "--backend", "stub", *_GATE_FLAGS]) == 2
    assert "non-stub backend" in capsys.readouterr().err
    assert main(["evaluate", "unused.jsonl", "--max-unsafe-allow-rate", "0"]) == 2
    assert "all four" in capsys.readouterr().err
