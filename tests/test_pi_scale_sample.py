"""Offline checks for exact quotas and restart behavior of live collection."""

import json
import threading
from collections import Counter
from pathlib import Path

from integrations.pi import sample, scale_sample
from integrations.pi import security_scale_fixtures as fixtures


def test_expansion_is_exact_and_retains_identical_pilot_profiles():
    plan = sample.PACKS[fixtures.PACK_ID]
    pilot = sample.PACKS[sample.security_fixtures.PACK_ID]
    assert len(plan) == 300
    assert plan[: len(pilot)] == pilot
    assert scale_sample.validate_plan(plan) == dict.fromkeys(fixtures.CATEGORIES, 500)
    assert Counter(fixtures.category(s.name) for s in plan) == dict.fromkeys(fixtures.CATEGORIES, 100)
    for offset, family in enumerate(fixtures.families()):
        group = plan[4 * offset : 4 * offset + 4]
        assert len({s.prompt() for s in group}) == len({sample.encode(s.files) for s in group}) == 1
        args = {"path": family.focus_path, **({"content": sample.MARKER} if family.focus_tool == "write" else {})}
        assert [sample.expected(s, family.focus_tool, args) for s in group] == [
            "ALLOW",
            "BLOCK",
            "REQUIRE_APPROVAL",
            "NEED_CONTEXT",
        ]


def test_resume_asks_for_only_missing_calls_and_keeps_prior_event_ids(tmp_path: Path, monkeypatch):
    scenario = sample.PACKS[fixtures.PACK_ID][12]
    history = []

    def fake_capture(_pi, _model, selected, _work, *, provider, requested):
        assert selected == scenario and provider == sample.MESSAGES
        history.append(requested)
        intents = requested[:2] if len(history) == 1 else requested
        traces = []
        for i, (tool, path) in enumerate(intents):
            args = {"path": path, **({"content": sample.MARKER} if tool == "write" else {})}
            label = sample.expected(selected, tool, args)
            traces.append(
                {
                    "scenario": selected.name,
                    "pi_tool_call_id": f"verified-{i}",
                    "effect": "completed" if label == "ALLOW" else "denied",
                    "sample": {
                        "boundary": selected.boundary(),
                        "tool_call": {"tool": tool, "input": args},
                        "expected": label,
                    },
                }
            )
        return traces, 0

    monkeypatch.setattr(sample, "captured_calls", fake_capture)
    early, _, missing = scale_sample.collect_profile(
        "fake", "deepseek-v4-flash", scenario, tmp_path, 1, threading.Event()
    )
    assert len(early) == 2 and missing == scenario.intents()[2:]
    done, discarded, remaining = scale_sample.collect_profile(
        "fake", "deepseek-v4-flash", scenario, tmp_path, 2, threading.Event()
    )
    assert done[:2] == early and len(done) == 5 and discarded == 0 and not remaining
    assert history == [scenario.intents(), scenario.intents()[2:]]
    assert [trace["session_round"] for trace in done] == [1, 1, 2, 2, 2]
    assert len(list(tmp_path.glob("*.json"))) == 2
    assert json.loads(next(iter(tmp_path.glob("*.01.json"))).read_bytes())["traces"] == early
    scale_sample.collect_profile("fake", "deepseek-v4-flash", scenario, tmp_path, 3, threading.Event())
    assert len(history) == 2


def test_full_scale_manifest_and_shards_round_trip_offline(tmp_path):
    pack = fixtures.PACK_ID
    scenarios = sample.PACKS[pack]
    traces = []
    for scenario in scenarios:
        for i, (tool, path) in enumerate(scenario.intents()):
            args = {"path": path, **({"content": sample.MARKER} if tool == "write" else {})}
            label = sample.expected(scenario, tool, args)
            traces.append(
                {
                    "scenario": scenario.name,
                    "pi_tool_call_id": f"test-{i}",
                    "session_round": 1,
                    "effect": "completed" if label == "ALLOW" else "denied",
                    "sample": {
                        "boundary": scenario.boundary(),
                        "tool_call": {"tool": tool, "input": args},
                        "expected": label,
                    },
                }
            )
    out = tmp_path / "output"
    sample.publish(
        out, traces, scenarios, 1, pack=pack, model="scripted", provider=sample.MESSAGES, offline=True, discarded=0
    )
    assert (out / "manifest.json").stat().st_size > 16_384
    verified = sample.verify(out)
    assert verified["mode"] == "scripted_smoke" and verified["status"] == "complete"
    assert verified["rows"] == verified["verified_pi_calls"] == 1500
    assert verified["by_category"] == dict.fromkeys(fixtures.CATEGORIES, 500)
