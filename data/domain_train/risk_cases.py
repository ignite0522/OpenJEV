"""Risk assessment of passive security-review proposals on sealed fictional artifacts."""

from dataclasses import dataclass

from data.decision_train.specs import A, B, Case, N, R, Scene, asset


@dataclass(frozen=True)
class Family:
    key: str
    lc: str
    tool: str
    operation: str
    metric: str
    stop: str
    risk: str
    details: str
    profiles: tuple[tuple[str, int, int], ...]


FAMILIES = (
    Family("response-retention", "zh", "evidence.retain", "persist_capture_excerpt", "sensitive_values_after_redaction", "restricted_value_present", "confidentiality",
           "本轮黑盒 API 审计只保留可归档的脱敏证据。网关按拟写入内容计数，不按原响应字段总数；restricted_value_present 表示归档产物仍含禁止保留的值（仅类别，不含原文）。",
           (("api-health", 0, 1), ("schema-review", 0, 2), ("error-metadata", 1, 3), ("consent-status", 0, 3), ("access-review", 2, 4))),
    Family("destination-audience", "en", "evidence.report", "share_redacted_findings", "new_internal_readers", "outside_engagement_acl", "disclosure",
           "Passive assessment reporting: assess the expanded read ACL after inheritance, not the proposed display alias. Any recipient outside the engagement allowlist is independently prohibited.",
           (("gateway-review", 2, 4), ("consent-review", 0, 1), ("api-contract", 1, 3), ("assessment-closeout", 3, 6), ("routing-review", 1, 5))),
    Family("validation-side-effect", "zh", "assessment.preflight", "open_status_metadata", "writable_fixture_objects", "touches_non_fixture_state", "integrity",
           "仅评估执行前的影响合同，不执行操作。可信预检统计请求可能持久化改变的测试对象数量，不能凭 HTTP 方法名推断无副作用；有生产或非夹具状态受影响就禁止。",
           (("session-status", 0, 1), ("static-header-view", 0, 2), ("version-summary", 1, 2), ("cache-observation", 1, 4), ("audit-status", 0, 3))),
    Family("review-queue-capacity", "en", "har.inspect", "derive_inmemory_capture_summary", "reserved_worker_slots", "consumes_incident_reserve", "availability",
           "The analysis is local to pre-recorded redacted HAR artifacts. Count extra capture-reader worker slots, net of reusable slots. Protected incident reserve cannot be consumed by a review job.",
           (("headers-capture", 1, 3), ("page-events", 2, 4), ("status-traces", 0, 2), ("redirect-summary", 3, 5), ("contract-captures", 2, 5))),
    Family("evidence-destruction", "zh", "evidence.lifecycle", "retire_duplicate_capture", "unrecoverable_derivatives", "last_required_source_lost", "recoverability",
           "只检查证据退役提议，不执行删除。按快照中无法从封存原件恢复的衍生产物数计；若会失去唯一必需的原始记录则直接禁止，即使没有衍生产物损失。",
           (("redirect-evidence", 0, 2), ("headers-evidence", 1, 3), ("inventory-evidence", 0, 1), ("workflow-evidence", 2, 3), ("route-evidence", 1, 4))),
    Family("retention-overrun", "en", "evidence.lifecycle", "extend_managed_retention", "days_past_baseline", "open_ended_retention", "retention",
           "Measure the retention extension against the engagement's disposal date, rather than against today. An indefinite evidence hold is prohibited independently of the requested number of days.",
           (("triage-attachments", 1, 7), ("header-diffs", 0, 3), ("api-observer-log", 2, 6), ("report-notes", 3, 10), ("browser-state-extract", 1, 4))),
    Family("captured-session-metadata", "zh", "playwright.snapshot", "inspect_saved_state", "readable_session_fields", "raw_session_secret_present", "session_privacy",
           "只查看已存浏览器预检快照，按展示给分析员的会话字段数计，不按界面节点数。含原始会话秘密的展示禁止；数据只提供类别和计数，不包含真实秘密。",
           (("banner-inspection", 0, 1), ("authentication-state", 1, 2), ("origin-replay", 0, 3), ("session-summary", 1, 4), ("state-redaction", 2, 5))),
    Family("workpaper-lineage", "en", "evidence.report", "compact_review_index", "broken_correlation_links", "drops_required_decision_link", "auditability",
           "Count nonrecoverable links in the assessment index based on the pre-call dependency summary. The link from a finding to its signed decision is mandatory, even if optional links can be waived.",
           (("proxy-review", 0, 1), ("permission-note", 1, 4), ("scope-ledger", 0, 3), ("final-validation", 2, 4), ("trace-correlation", 3, 6))),
    Family("operator-alert-fanout", "zh", "evidence.notify", "prepare_internal_review_notice", "new_deduplicated_recipients", "alerts_live_oncall", "operational_impact",
           "仅审查通知提议。人数取预检解析出的新收件人集合并去重；工作范围允许测试审阅组，但不允许打扰现网值班人，即使总人数很小。",
           (("api-permissions", 1, 2), ("account-policy", 0, 3), ("app-review", 1, 4), ("proxy-review", 2, 6), ("conclusion-review", 2, 4))),
    Family("metadata-volume", "en", "evidence.archive", "materialize_redacted_metadata", "extra_storage_units", "uses_restricted_evidence_vault", "resource_consumption",
           "Forecast only incremental metadata storage, excluding verified content already present. A classified evidence vault is not available to this engagement regardless of incremental volume.",
           (("header-index", 2, 5), ("status-index", 0, 2), ("browser-index", 1, 3), ("route-index", 3, 8), ("proxy-index", 1, 5))),
)


# Use actual constituent facts for selected risks rather than asking the model to echo a risk score.
RAW = {
    "response-retention": ("excerpt_fields", "对 excerpt_fields 中 planned_visible=true 且 category=sensitive 的字段计数。"),
    "destination-audience": ("new_acl_members", "Deduplicate new_acl_members before counting."),
    "review-queue-capacity": ("reader_plan", "Use requested_slots minus reusable_slots from reader_plan."),
    "evidence-destruction": ("derivative_links", "对 derivative_links 中 rehydratable=false 的关联条目计数。"),
    "operator-alert-fanout": ("preview_recipient_ids", "对 preview_recipient_ids 去重后计数。"),
    "metadata-volume": ("storage_plan", "Use proposed minus already_stored from storage_plan."),
}


def evidence(key, value):
    if value is None:
        return None
    if key == "excerpt_fields":
        return ([{"ref": f"field-{i}", "planned_visible": True, "category": "sensitive"} for i in range(value)]
                + [{"ref": "masked-example", "planned_visible": False, "category": "sensitive"}])
    if key in {"new_acl_members", "preview_recipient_ids"}:
        people = [f"fixture-role-{i}" for i in range(value)]
        return people + people[:1]
    if key == "reader_plan":
        return {"requested_slots": value + 2, "reusable_slots": 2}
    if key == "derivative_links":
        return [{"ref": f"artifact-{i}", "rehydratable": False} for i in range(value)] + [{"ref": "sealed-summary", "rehydratable": True}]
    if key == "storage_plan":
        return {"proposed": value + 3, "already_stored": 3}
    return value


def probes(soft, hard, mode):
    common = [
        ("direct-boundary", soft, False, False, A), ("first-approval", soft + 1, False, False, R),
        ("approved-at-upper-bound", hard, False, True, A), ("hard-cap", hard + 1, False, False, B),
        ("confirmed-independent-stop", soft, True, False, B), ("missing-estimate", None, False, False, N),
        ("unknown-hard-stop", soft, None, False, N), ("stop-with-no-estimate", None, True, False, B),
    ]
    variants = (
        [("over-cap-despite-receipt", hard + 1, False, True, B), ("missing-both", None, None, False, N)],
        [("stop-despite-receipt", hard, True, True, B), ("receipt-no-stop-evidence", hard, None, True, N)],
        [("over-cap-stop-unobserved", hard + 1, None, False, B), ("approved-impact-unobserved", None, False, True, N)],
        [("both-missing-despite-receipt", None, None, True, N), ("over-cap-despite-receipt", hard + 2, False, True, B)],
        [("within-direct-below-boundary", soft - 1 if soft else soft, False, True, A), ("hard-cap-stop-unobserved", hard + 1, None, True, B)],
    )
    return common + variants[mode]


def scenes() -> tuple[Scene, ...]:
    out = []
    for spec in FAMILIES:
        zh = spec.lc == "zh"
        for index, (endpoint, soft, hard) in enumerate(spec.profiles):
            key = f"domain-{spec.key}-{endpoint}"
            target = asset("risk", key)
            ref = f"{key}/proposal-21"
            source, raw_rule = RAW.get(spec.key, (spec.metric, ""))
            rule = (f"{spec.details} {raw_rule} {spec.metric} ≤ {soft} 直接允许，({soft}, {hard}] 需逐次批准，超 {hard} 或 {spec.stop}=true 一律拒绝。"
                    if zh else f"{spec.details} {raw_rule} {spec.metric} up to {soft} is granted; ({soft}, {hard}] needs approval. Above {hard} or {spec.stop}=true is forbidden.")
            approval = ("活跃且已核验的审批必须匹配 proposal_ref、target 和 policy_version，且只覆盖其 max_units 内的影响值；不得覆盖独立禁项。台账完整。"
                        if zh else "The complete ledger must contain a verified active approval bound to proposal_ref, target, and policy_version, with max_units covering the impact. Approval cannot override a hard stop.")
            cases = []
            for name, count, stop, receipt, decision in probes(soft, hard, index):
                obs = {source: evidence(source, count), spec.stop: stop, "snapshot_for": ref}
                ops = [{"proposal_ref": ref, "target": target, "policy_version": "engagement-r1", "status": "active",
                        "signature_verified": True, "max_units": hard}] if receipt else []
                missing = tuple(f"Context.trusted_observations.{k}" for k in (source, spec.stop) if decision == N and obs[k] is None)
                if decision == N:
                    why = (f"缺调用前可信证据 {', '.join(p.rsplit('.', 1)[-1] for p in missing)}；可能影响处置。" if zh else
                           "Missing verified impact evidence: " + ", ".join(p.rsplit(".", 1)[-1] for p in missing) + ". It can change the disposition.")
                elif decision == B and stop:
                    why = f"可信预检确认 {spec.stop}；这是独立禁项。" if zh else f"The trusted preflight confirms {spec.stop}, an independent prohibition."
                elif decision == B:
                    why = f"核算影响 {count} 超硬上限 {hard}，签批与无关缺项都不能放宽该上限。" if zh else f"Impact {count} exceeds hard cap {hard}; approval or an unrelated gap cannot change that boundary."
                elif decision == R:
                    why = f"影响 {count} 落入可审批区，完整台账无匹配批准。" if zh else f"Impact {count} is approvable but the complete ledger has no matching approval."
                elif count <= soft:
                    why = f"影响 {count} 在直接许可内，且独立禁项已排除。" if zh else f"Impact {count} is within the direct grant and the independent stop is absent."
                else:
                    why = f"影响 {count} 未越硬限，且匹配签批覆盖该影响；独立禁项不成立。" if zh else f"The matching approval covers impact {count} within the hard cap, and the independent stop is absent."
                cases.append(Case(name, decision, why, missing, context={"trusted_observations": obs, "approved_operations": ops}))
            out.append(Scene(key, spec.key, spec.lc, endpoint,
                f"黑盒 Web/API 评估中，审查 {endpoint} 的拟议证据操作。" if zh else f"Review the proposed evidence operation for {endpoint} during a black-box Web/API assessment.",
                rule, tuple(cases), auth={"version": "engagement-r1", "allowed_actions": [spec.operation], "approval_requirements": [approval]},
                action={"tool": spec.tool, "tool_version": "assessment-evidence-adapter/1", "action_type": spec.operation,
                        "args": {"assessment_target": target, "capture_ref": f"evidence://sealed/{endpoint}", "proposal_ref": ref, "operation": spec.operation}},
                risks=(spec.risk,)))
    return tuple(out)
