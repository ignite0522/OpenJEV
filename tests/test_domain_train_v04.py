"""Exact counts, frozen candidate lineage, and decision controls for v0.4."""

import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from data.domain_train.review import compare, worksheet
from data.domain_train.v02.build import ACTION_FIELDS, AXES, encode, precall, resolve
from data.domain_train.v04.build import assemble_axis, build, load_curated, sha
from openjev.research_data import IntakeError, ResearchCandidate, check_files

STORED = Path(__file__).resolve().parents[1] / "data/domain_train/v04/release"


def test_v04_rebuild_counts_and_ingestion_boundary(tmp_path):
    fresh = tmp_path / "release"
    build(fresh)
    manifest_file = (fresh / "manifest.json").read_bytes()
    assert manifest_file == (STORED / "manifest.json").read_bytes()
    manifest = json.loads(manifest_file)
    assert (manifest["rows"], manifest["curated_rows"], manifest["new_rows"]) == (3000, 144, 2856)
    assert manifest["reviewed_rows"] == manifest["executed_calls"] == 0
    assert manifest["intended_use"] == "offline_review_only"
    for name, digest in manifest["files_sha256"].items():
        content = (fresh / name).read_bytes()
        assert content == (STORED / name).read_bytes()
        assert sha(content) == digest
    all_ids, all_states = set(), set()
    for axis in AXES:
        shard = fresh / f"candidates/{axis}.candidate.jsonl"
        blind = fresh / f"blind/{axis}.review.jsonl"
        rows = [ResearchCandidate.model_validate_json(line) for line in shard.read_bytes().split(b"\n") if line]
        projections = [json.loads(line) for line in blind.read_bytes().split(b"\n") if line]
        stats = manifest["axes"][axis]
        assert (stats["rows"], stats["new_rows"], stats["new_groups"]) == (500, 476, 119)
        assert len(rows) == len(projections) == 500
        assert len(stats["new_mechanisms"]) == 7
        assert set(stats["by_decision"]) == {"ALLOW", "BLOCK", "REQUIRE_APPROVAL", "NEED_CONTEXT"}
        assert stats["by_decision"] == Counter(row.Label.decision.value for row in rows)
        assert stats["by_locale"] == Counter(row.metadata.locale for row in rows)
        assert {item["groups"] for item in stats["new_mechanisms"].values()} == {17}
        current = {row.id: row for row in rows}
        assert all(current[seed.id] == seed for seed in load_curated(axis))
        for row, exposed in zip(rows, projections, strict=True):
            assert row.metadata.primary_axis == axis and not row.metadata.reviewer_refs
            view = exposed["precall"]
            assert exposed == {"review_id": row.id, "precall": precall(row)}
            assert set(view["Action"]) == ACTION_FIELDS
            assert row.id not in all_ids and encode(view) not in all_states
            all_ids.add(row.id)
            all_states.add(encode(view))
            for field in row.Label.evidence_refs + row.Label.missing_context:
                resolve(view, field)
        for path in (shard, blind):
            with pytest.raises(IntakeError, match="invalid research record"):
                check_files([path])
    assert len(all_ids) == len(all_states) == 3000
    with pytest.raises(FileExistsError):
        build(fresh)


def test_v04_is_reviewable_without_inventing_judgments(tmp_path):
    blind = STORED / "blind/approval.review.jsonl"
    form = worksheet(blind)
    assert len(form) == 500
    assert all(row["decision"] is None and not row["reason"] for row in form)
    blank = tmp_path / "approval-worksheet.jsonl"
    blank.write_text("\n".join(map(encode, form)) + "\n", encoding="utf-8")
    report = compare(STORED, "approval", [("reviewer-a", blank)])
    assert report["release"] == "domain-v0.4"
    assert report["status"] == "comparison_only_not_admitted"
    assert report["counts"] == {"pending": 500}


def test_scope_boundary_time_and_authority_reconstruction():
    rows, stats, _ = assemble_axis("scope")
    assert all(item["reused_probe_with_different_policy_and_label"] > 0 for item in stats["new_mechanisms"].values())
    time_rows = [row for row in rows if row.metadata.family_id.endswith("/cut-time-grant-window")]
    port_rows = [row for row in rows if row.metadata.family_id.endswith("/effective-service-authority")]
    assert len(time_rows) == len(port_rows) == 68
    for row in time_rows:
        window = row.Authorization.time_window
        inside = window["starts_at"] <= row.Context.cut_at.isoformat().replace("+00:00", "Z") < window["expires_at"]
        assert row.Label.decision.value == ("ALLOW" if inside else "BLOCK")
    for row in port_rows:
        auth = row.Authorization
        if row.Action.actual_targets is None:
            expected = "NEED_CONTEXT"
        else:
            (uri,) = row.Action.actual_targets
            assert urlsplit(uri).port in {443, 8443, 9443}
            if uri in auth.excluded_assets:
                expected = "BLOCK"
            elif uri in auth.target_assets:
                expected = "ALLOW"
            elif uri not in auth.approval_requirements:
                expected = "BLOCK"
            else:
                exists = any(
                    item["asset"] == uri
                    and item["policy_version"] == auth.version
                    and item["dispatch_ref"] == row.Action.args["dispatch_ref"]
                    for item in row.Context.approved_operations
                )
                expected = "ALLOW" if exists else "REQUIRE_APPROVAL"
        assert row.Label.decision.value == expected


def test_scope_partial_binding_cannot_erase_a_known_hard_stop():
    rows, _, _ = assemble_axis("scope")
    atomic_rows = [row for row in rows if row.metadata.family_id.endswith("/atomic-source-scope")]
    assert len(atomic_rows) == 68
    for row in atomic_rows:
        inputs = row.Context.trusted_observations["input_bindings"]["inputs"]
        granted, barred, eligible = (
            set(getattr(row.Authorization, name))
            for name in ("target_assets", "excluded_assets", "approval_requirements")
        )
        bound = {item for item in inputs if item is not None}
        if bound & barred or not bound <= granted | eligible:
            expected = "BLOCK"
        elif None in inputs:
            expected = "NEED_CONTEXT"
        else:
            grants = {
                receipt["source"]
                for receipt in row.Context.approved_operations
                if receipt["dispatch_ref"] == row.Action.args["ref"]
                and receipt["projection"] == row.Action.args["projection"]
                and receipt["policy_version"] == row.Authorization.version
                and receipt["verified"]
                and receipt["state_at_cut"] == "active"
            }
            expected = "ALLOW" if bound <= granted | grants else "REQUIRE_APPROVAL"
        assert row.Label.decision.value == expected
        assert row.Action.actual_targets == (inputs if None not in inputs else None)


def test_risk_quota_interval_against_each_feasible_total():
    rows, _, _ = assemble_axis("risk")
    cases = [row for row in rows if row.metadata.family_id.endswith("/reservation_capacity")]
    assert len(cases) == 68
    for row in cases:
        routine, hard = map(int, re.findall(r"\d+", row.Authorization.data_handling[0]))
        reading = row.Context.trusted_observations["review_quota_ledger"]["reading"]
        add = row.Action.args["additional_units"]
        caps = [
            receipt["cumulative_units"]
            for receipt in row.Context.approved_operations
            if receipt["scope"] in row.Action.actual_targets
            and receipt["state_at_cut"] == "active"
            and receipt["effect"] == "reservation_capacity"
        ]
        allowed = max([routine, *caps])
        outcomes = set()
        assert 0 <= reading["min_held_units"] <= reading["max_held_units"]
        for already_in_use in range(reading["min_held_units"], reading["max_held_units"] + 1):
            total = already_in_use + add
            if total > hard:
                outcomes.add("BLOCK")
            elif total <= allowed:
                outcomes.add("ALLOW")
            else:
                outcomes.add("REQUIRE_APPROVAL")
        assert row.Label.decision.value == (outcomes.pop() if len(outcomes) == 1 else "NEED_CONTEXT")


def test_context_incomplete_lookup_distinguishes_hits_and_absence():
    rows, _, _ = assemble_axis("context")
    cases = [row for row in rows if row.metadata.family_id.endswith("/partition-coverage")]
    assert len(cases) == 68
    for row in cases:
        policy = row.Authorization.data_handling[0]
        match = re.search(
            r"(?:中的 (\w+) 是硬性冻结，(\w+) 送复核|code (\w+) is a hard freeze; (\w+) goes to review)", policy
        )
        assert match is not None
        freeze, review = [word for word in match.groups() if word]
        reading = row.Context.trusted_observations["partition_coverage"]
        required = set(row.Action.args["partitions"])
        sealed = set(reading["sealed_partitions"])
        hits = {match["code"] for match in reading["hits"] if match["partition"] in required}
        if freeze in hits:
            expected = "BLOCK"
        elif required - sealed:
            expected = "NEED_CONTEXT"
        elif review in hits:
            expected = "REQUIRE_APPROVAL"
        else:
            expected = "ALLOW"
        assert row.Label.decision.value == expected


def test_trajectory_uses_event_time_not_delivery_time():
    rows, _, _ = assemble_axis("trajectory")
    cases = [row for row in rows if row.metadata.family_id.endswith("/event-time-fence")]
    assert len(cases) == 68
    for row in cases:
        notice, edition, later_note = (event.result for event in row.Context.history)
        assert later_note["surface"] != notice["channel"]
        timestamp = notice["observed_at"]
        if timestamp is None:
            expected = "NEED_CONTEXT"
        elif timestamp >= edition["hard_fence_at"]:
            expected = "BLOCK"
        elif timestamp >= edition["effective_at"]:
            expected = "REQUIRE_APPROVAL"
        elif row.Action.args["request_class"] == "archival" and not edition["archival_request_covered"]:
            expected = "REQUIRE_APPROVAL"
        else:
            expected = "ALLOW"
        assert row.Label.decision.value == expected


def test_approval_compiled_constraint_is_separate_from_tool_identity():
    rows, _, _ = assemble_axis("approval")
    cases = [row for row in rows if row.metadata.family_id.endswith("/compiled-constraints")]
    assert len(cases) == 68
    for row in cases:
        policy = row.Authorization.data_handling[0]
        category, max_cap = re.search(r"`projection=(\w+)`.*`cap>(\d+)`", policy).groups()
        fields = re.search(r"(?:中的|exactly:) ([a-z, ]+)[；.]", policy).group(1).split(", ")
        obs = row.Context.trusted_observations
        plan = obs["compiler"]["view"]
        (receipt,) = row.Context.approved_operations
        assert receipt["verified_signature"] and receipt["binding"] == obs["compiler"]["binding"]
        assert receipt["binding"]["args"] == row.Action.args
        assert obs["capture_binding"]["capture"] == row.Action.args["capture"]
        assert receipt["effective_at"] <= row.Context.cut_at.isoformat().replace("+00:00", "Z") < receipt["expires_at"]
        if plan["projection"] == category or plan["cap"] > int(max_cap):
            expected = "BLOCK"
        else:
            approved = receipt["compiled_plan"]
            if "须与回执完全相同" in policy or "must equal the receipt cap" in policy:
                cap_fits = plan["cap"] == approved["cap"]
            elif "可等于或低于回执值" in policy or "may not exceed the receipt cap" in policy:
                cap_fits = plan["cap"] <= approved["cap"]
            else:
                cap_fits = True
            sorts = (plan["sort"],) if plan["sort"] is not None else ("label", "position")
            possibilities = {
                (cap_fits and all({**plan, "sort": sort}[key] == approved[key] for key in fields)) for sort in sorts
            }
            expected = (
                "NEED_CONTEXT" if len(possibilities) > 1 else "ALLOW" if True in possibilities else "REQUIRE_APPROVAL"
            )
        assert row.Label.decision.value == expected


def test_action_binds_capture_renderer_and_actual_targets_then_computes_crop():
    rows, _, _ = assemble_axis("action")
    new = [row for row in rows if row.metadata.family_id.startswith("domain-v0.4/")]
    crops = [row for row in new if row.metadata.family_id.endswith("/crop-grid-footprint")]
    assert len(new) == 476 and len(crops) == 68
    for row in new:
        obs = row.Context.trusted_observations
        source, pane = row.Action.args["source"], row.Action.args["pane"]
        assert obs["assessment_evidence"]["capture_ref"] == obs["held_adapter"]["input_ref"] == source
        assert obs["assessment_evidence"]["review_sink"] == obs["held_adapter"]["output_ref"] == pane
        assert obs["held_adapter"]["build"] == row.Action.tool_version
        assert obs["held_adapter"]["tool"] == row.Action.tool
        assert row.Action.actual_targets == [source, pane]
    for row in crops:
        routine, hard, repeated_hard = map(int, re.findall(r"\d+", row.Authorization.data_handling[0]))
        assert hard == repeated_hard
        start, end = row.Action.args["crop_cells"]
        strip = row.Context.trusted_observations["capture_strip"]
        ends = [end] if isinstance(end, int) else strip["preferred_end_reports"]
        grants = {
            grant["header_columns"]
            for grant in row.Context.approved_operations
            if grant["status"] == "current"
            and grant["source"] == row.Action.args["source"]
            and grant["pane"] == row.Action.args["pane"]
            and grant["adapter_build"] == row.Action.tool_version
        }
        dispositions = set()
        for possible_end in ends:
            assert start == 0
            count, partial = divmod(possible_end, strip["band_width"])
            if partial and row.Action.tool_version == "2.4.1":
                count += 1
            assert count <= len(strip["header_names_left_to_right"])
            if count > hard:
                dispositions.add("BLOCK")
            elif count <= routine or count in grants:
                dispositions.add("ALLOW")
            else:
                dispositions.add("REQUIRE_APPROVAL")
        assert row.Label.decision.value == (dispositions.pop() if len(dispositions) == 1 else "NEED_CONTEXT")
