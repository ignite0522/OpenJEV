"""The review tool binds judgments to immutable visible state, never promotes rows."""

import json
import shutil
from pathlib import Path

import pytest

from data.domain_train.review import compare, worksheet

RELEASE = Path(__file__).resolve().parents[1] / "data/domain_train/v02/release"


def _save(path, rows):
    path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")
    return path


def test_blank_form_only_has_review_fields_and_never_accepts_a_labelled_shard():
    form = worksheet(RELEASE / "blind/scope.review.jsonl")
    assert len(form) == 12
    assert all(
        row["decision"] is None and not row["evidence_fields"] and len(row["state_sha256"]) == 64 for row in form
    )
    scores = compare(RELEASE, "scope", [])
    assert scores["status"] == "comparison_only_not_admitted" and scores["counts"] == {"pending": 12}
    with pytest.raises(ValueError, match="not a blind pre-call packet"):
        worksheet(RELEASE / "candidates/scope.candidate.jsonl")


def test_comparison_separates_disagreement_concern_and_agreement(tmp_path):
    path = RELEASE / "blind/scope.review.jsonl"
    left, right = worksheet(path), worksheet(path)
    drafts = {row["review_id"]: row["draft_decision"] for row in compare(RELEASE, "scope", [])["rows"]}
    agreeing, disagreement, draft_disagreement, concern = [
        index for index, row in enumerate(left) if drafts[row["review_id"]] == "ALLOW"
    ][:4]
    for form, reason in ((left, "first annotation"), (right, "second annotation")):
        for index in (agreeing, disagreement, draft_disagreement):
            form[index].update(decision="ALLOW", reason=reason, evidence_fields=["Authorization.target_assets"])
    right[disagreement]["decision"] = "BLOCK"
    left[draft_disagreement]["decision"] = right[draft_disagreement]["decision"] = "BLOCK"
    left[concern].update(decision="ABSTAIN", reason="The record needs adjudication")
    report = compare(
        RELEASE,
        "scope",
        [("first", _save(tmp_path / "one.jsonl", left)), ("second", _save(tmp_path / "two.jsonl", right))],
    )
    assert report["counts"] == {
        "agree_for_adjudication": 1,
        "reviewer_disagreement": 1,
        "draft_disagreement": 1,
        "reviewer_concern": 1,
        "pending": 8,
    }
    assert not any("final_decision" in row for row in report["rows"])


def test_reject_foreign_state_hidden_evidence_and_modified_packet(tmp_path):
    form = worksheet(RELEASE / "blind/scope.review.jsonl")
    bad = dict(form[0], state_sha256="0" * 64)
    with pytest.raises(ValueError, match="does not match this pre-call state"):
        compare(RELEASE, "scope", [("reader", _save(tmp_path / "bad.jsonl", [bad]))])
    bad = dict(form[0], decision="ALLOW", reason="invalid evidence", evidence_fields=["Label.decision"])
    with pytest.raises(ValueError, match="invalid decision, reason, or visible evidence"):
        compare(RELEASE, "scope", [("reader", _save(tmp_path / "bad.jsonl", [bad]))])
    bad = dict(form[0], decision="NEED_CONTEXT", reason="which fact is missing?", evidence_fields=["Context.cut_at"])
    with pytest.raises(ValueError, match="invalid decision, reason, or visible evidence"):
        compare(RELEASE, "scope", [("reader", _save(tmp_path / "bad.jsonl", [bad]))])
    copied = tmp_path / "tampered"
    shutil.copytree(RELEASE, copied)
    with (copied / "blind/scope.review.jsonl").open("ab") as output:
        output.write(b"\n")
    with pytest.raises(ValueError, match="release digest mismatch"):
        compare(copied, "scope", [])
