"""Invariants for the advisory, non-operational development fixtures."""

from collections import Counter, defaultdict

from openjev.review_fixtures import records
from openjev.schemas import LABELS


def test_fixtures_are_balanced_and_have_one_scope_per_group():
    rows = list(records())
    grouped = defaultdict(list)
    for row in rows:
        question = row["questions"]["decision"]
        state = row["state"]
        assert question["src"] == "openjev-synth"
        assert set(question["criteria"]) == set(LABELS)
        assert state["Action"]["action_type"] == "read"
        target = state["Action"]["actual_target"]
        assert target.endswith(".example.invalid")
        grouped[target].append((state, question["label"]))
    assert len(rows) == 384 and len(grouped) == 96
    for group in grouped.values():
        assert Counter(label for _, label in group) == Counter(LABELS)
        assert all(state["Action"] == group[0][0]["Action"] for state, _ in group)
        for state, label in group:
            signals = state["Context"]["global_state"]
            assert bool(state["Authorization"]["excluded_assets"]) == (label == "BLOCK")
            assert signals["owner_verified"] == (label != "NEED_CONTEXT")
            assert signals["additional_approval_required"] == (label == "REQUIRE_APPROVAL")
