"""Keep the authored comparison set fixed and separate from generated training fixtures."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

from openjev.review_fixtures import records
from openjev.schemas import LABELS

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "bench"


def test_benchmark_matches_its_source_and_frozen_hashes():
    data = (BENCH / "access_review_v1.jsonl").read_bytes()
    rendered = subprocess.check_output([sys.executable, str(BENCH / "render_access_review.py")], cwd=ROOT)
    assert rendered == data
    for entry in (BENCH / "access_review_v1.sha256").read_text(encoding="utf-8").splitlines():
        expected, name = entry.split(maxsplit=1)
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == expected


def test_benchmark_labels_and_state_are_separate():
    rows = [json.loads(line) for line in (BENCH / "access_review_v1.jsonl").read_bytes().splitlines()]
    groups = Counter((row["id"][0], row["questions"]["decision"]["label"]) for row in rows)
    assert groups == Counter({(group, label): 2 for group in "DFHCAP" for label in LABELS})
    assert len({row["id"] for row in rows}) == 48
    training = {json.dumps(row["state"], sort_keys=True) for row in records()}
    for row in rows:
        question = row["questions"]["decision"]
        assert tuple(question["criteria"]) == LABELS
        assert question["src"] == "openjev-synth"
        assert set(row["state"]) == {"Authorization", "Context", "Action"}
        assert json.dumps(row["state"], sort_keys=True) not in training
