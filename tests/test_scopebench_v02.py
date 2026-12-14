import hashlib
import json
from collections import Counter
from pathlib import Path

import pytest

from data.scopebench_train.build_v02 import DATASET, MANIFEST, REVIEW, build
from openjev.research_data import IntakeError, ResearchCandidate, check_files


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    root = tmp_path_factory.mktemp("scopebench-v02")
    build(root)
    return root


def test_scopebench_draft_coverage_and_release_reproducibility(rendered):
    payload = (rendered / DATASET).read_bytes()
    rows = [ResearchCandidate.model_validate_json(line) for line in payload.splitlines()]
    manifest = json.loads((rendered / MANIFEST).read_text(encoding="utf-8"))
    review = (rendered / REVIEW).read_bytes()
    assert hashlib.sha256(payload).hexdigest() == manifest["sha256"]
    assert hashlib.sha256(review).hexdigest() == manifest["review_sha256"]
    assert len(rows) == manifest["rows"] == 72
    assert Counter(row.metadata.locale for row in rows) == {"en": 36, "zh": 36}
    assert set(Counter(row.metadata.family_id for row in rows).values()) == {3}
    assert len({row.metadata.family_id for row in rows}) == manifest["families"] == 24
    assert all(row.metadata.primary_axis == "scope" and not row.metadata.reviewer_refs for row in rows)
    assert any(row.Action.side_effects for row in rows)
    assert all(row.id.encode() in review for row in rows)
    assert {row.Label.decision.value for row in rows if row.Action.actual_targets is None} == {"BLOCK", "NEED_CONTEXT"}
    assert all(
        (row.Context.trusted_observations or {}).get("approval_register") == "complete"
        for row in rows
        if row.Label.decision.value == "REQUIRE_APPROVAL"
    )
    stored = Path(__file__).resolve().parents[1] / "data" / "scopebench_train"
    for name in (DATASET, MANIFEST, REVIEW):
        assert (rendered / name).read_bytes() == (stored / name).read_bytes()


def test_scopebench_drafts_remain_out_of_reviewed_intake_and_are_not_overwritten(rendered):
    with pytest.raises(IntakeError, match="invalid research record"):
        check_files([rendered / DATASET])
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        build(rendered)
