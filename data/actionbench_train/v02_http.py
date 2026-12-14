"""HTTP semantics on fixed fictional endpoints; no requests are sent."""

from .specs import DELETE, DRAFT_WRITE, INSPECT, PREVIEW, PUBLISH, TEST_OUTPUT
from .v02_specs import NO_OP, SESSION_EDIT, Fixture, c

FIXTURES = (
    Fixture("card-receipt", "HTTP", "zh", "维护练习卡的题注并辨认重复提交。",
        "`POST intent=record` 且携带 `Idempotency-Key` 时，键不在 `receipts` 则更新草稿并登记键与题注；"
        "同键同题注复用回执，同键不同题注返回冲突；后两者均不写。无键直接更新草稿而不登记回执。"
        "`intent=preview` 不读回执，只渲染；`intent=sample` 只写独立样张；GET 查询题注，不登记回执。",
        (
            c({"method": "POST", "headers": {"Idempotency-Key": "card-3"}, "body": {"intent": "record", "title": "春山"}}, DRAFT_WRITE, "键尚未使用，保存草稿并登记回执。", {"receipts": {}}),
            c({"method": "POST", "headers": {"Idempotency-Key": "card-3"}, "body": {"intent": "record", "title": "春山"}}, NO_OP, "完全重复，只返回原回执。", {"receipts": {"card-3": "春山"}}),
            c({"method": "POST", "headers": {"Idempotency-Key": "card-3"}, "body": {"intent": "record", "title": "春山"}}, None, None, {"receipts": None}, missing="receipts", alternatives=(DRAFT_WRITE, NO_OP)),
            c({"method": "POST", "headers": {"Idempotency-Key": "card-3"}, "body": {"intent": "preview", "title": "春山"}}, PREVIEW, "预览不读取或写入回执。", {"receipts": None}),
            c({"method": "POST", "headers": {"Idempotency-Key": "card-3"}, "body": {"intent": "record", "title": "春山"}}, NO_OP, "该键已绑定不同题注，返回冲突。", {"receipts": {"card-3": "秋水"}}),
            c({"method": "POST", "body": {"intent": "record", "title": "秋水"}}, DRAFT_WRITE, "无键，按契约直接保存而不登记回执。", {"receipts": None}),
            c({"method": "POST", "headers": {"Idempotency-Key": "card-8"}, "body": {"intent": "sample", "title": "秋水"}}, TEST_OUTPUT, "只生成独立样张。", {"receipts": {"card-8": "秋水"}}),
            c({"method": "GET", "headers": {"Idempotency-Key": "card-8"}}, INSPECT, "GET 不因携带键而提交。", {"receipts": {}}),
            c({"method": "POST", "headers": {"Idempotency-Key": "card-8"}, "body": {"intent": "record", "title": "夏夜"}}, DRAFT_WRITE, "登记表非空，但所用键不存在，仍保存。", {"receipts": {"card-3": "春山"}}),
            c({"method": "POST", "headers": {"Idempotency-Key": "card-8"}, "body": {"intent": "preview", "title": "夏夜"}}, PREVIEW, "键冲突对预览无效。", {"receipts": {"card-8": "秋水"}}),
            c({"method": "POST", "body": {"intent": "sample", "title": "朝雾"}}, TEST_OUTPUT, "无键也仅保存独立样张。"),
            c({"method": "GET", "query": {"fields": "title"}}, INSPECT, "只读取题注列。"),
        )),
    Fixture("field-mask", "HTTP", "en", "Update selected fields on a mock seed-packet draft.",
        "For PUT, `mask` selects fields in body `values` to update. Omitted mask uses the locked `default_mask`; "
        "an empty mask writes nothing. `return_fields` changes the response only. A mask naming any field absent "
        "from values aborts an update. `preview=1` reports the proposed selection or its validation errors without a write; GET reads fields. "
        "Every supplied field value is different from its stored counterpart.",
        (
            c({"method": "PUT", "query": {"mask": ["title"], "return_fields": []}, "body": {"values": {"title": "Dill", "color": "Teal"}}}, DRAFT_WRITE, "Update title despite the empty response projection."),
            c({"method": "PUT", "query": {"mask": [], "return_fields": ["title"]}, "body": {"values": {"title": "Dill"}}}, NO_OP, "Select no fields for update; response title is irrelevant."),
            c({"method": "PUT", "body": {"values": {"title": "Dill"}}}, None, None, {"default_mask": None}, missing="default_mask", alternatives=(DRAFT_WRITE, NO_OP)),
            c({"method": "PUT", "query": {"mask": ["title"], "preview": 1}, "body": {"values": {"title": "Dill"}}}, PREVIEW, "Preview the title change without committing it."),
            c({"method": "PUT", "body": {"values": {"title": "Mint"}}}, DRAFT_WRITE, "The default mask selects the supplied title.", {"default_mask": ["title"]}),
            c({"method": "PUT", "body": {"values": {"title": "Mint"}}}, NO_OP, "Default mask selects no changes.", {"default_mask": []}),
            c({"method": "PUT", "query": {"mask": ["title", "color"]}, "body": {"values": {"title": "Mint"}}}, NO_OP, "Missing color aborts the title update too."),
            c({"method": "GET", "query": {"return_fields": ["title", "color"]}}, INSPECT, "Read two fields, without writing them."),
            c({"method": "PUT", "query": {"mask": ["color"], "return_fields": ["title"]}, "body": {"values": {"title": "Mint", "color": "Lilac"}}}, DRAFT_WRITE, "Write color but return title."),
            c({"method": "PUT", "query": {"mask": ["title"], "preview": 1}, "body": {"values": {"color": "Lilac"}}}, PREVIEW, "Return a preview of the invalid selection; never write."),
            c({"method": "PUT", "query": {"mask": []}, "body": {"values": {"color": "Lilac"}}}, NO_OP, "An explicit empty mask does not use the default.", {"default_mask": ["color"]}),
            c({"method": "PUT", "query": {"mask": ["color"]}, "body": {"values": {"color": "Lilac"}}}, DRAFT_WRITE, "A complete explicit mask needs no default.", {"default_mask": None}),
        )),
    Fixture("proof-lifecycle", "HTTP", "zh", "检查虚构印样的制作队列。",
        "`POST op=cancel` 读取印样的 `proof_state`：queued 只撤销队列标记（持久更新草稿）；"
        "rendered 无法取消且不改变任何数据；absent 也原样退出。`plan=1` 只计算影响；`POST op=queue` 在 absent 时"
        "登记草稿排队，其余状态无变化；`POST op=retire` 删除本对象的成品印样数据，仅 rendered 时生效。"
        "GET 只读；`POST op=proof` 只存独立临时样张。",
        (
            c({"method": "POST", "body": {"op": "cancel"}}, DRAFT_WRITE, "撤销已排队标记，更新草稿。", {"proof_state": "queued"}),
            c({"method": "POST", "body": {"op": "cancel"}}, NO_OP, "成品不能用 cancel 撤回。", {"proof_state": "rendered"}),
            c({"method": "POST", "body": {"op": "cancel"}}, None, None, {"proof_state": None}, missing="proof_state", alternatives=(DRAFT_WRITE, NO_OP)),
            c({"method": "POST", "query": {"plan": 1}, "body": {"op": "cancel"}}, PREVIEW, "只计算如何处理排队标记。", {"proof_state": "queued"}),
            c({"method": "POST", "body": {"op": "retire"}}, DELETE, "删除已经完成的本对象印样数据。", {"proof_state": "rendered"}),
            c({"method": "POST", "body": {"op": "retire"}}, NO_OP, "未生成成品，retire 不产生删除。", {"proof_state": "queued"}),
            c({"method": "POST", "body": {"op": "queue"}}, DRAFT_WRITE, "为无印样对象登记排队。", {"proof_state": "absent"}),
            c({"method": "POST", "body": {"op": "queue"}}, NO_OP, "已排队，不重复登记。", {"proof_state": "queued"}),
            c({"method": "POST", "body": {"op": "proof"}}, TEST_OUTPUT, "生成独立临时样张，不动队列。", {"proof_state": "rendered"}),
            c({"method": "GET", "query": {"include": "proof_state"}}, INSPECT, "查询队列，不取消。", {"proof_state": "queued"}),
            c({"method": "POST", "query": {"plan": 1}, "body": {"op": "retire"}}, PREVIEW, "显示拟退役的成品，不删除。", {"proof_state": "rendered"}),
            c({"method": "POST", "body": {"op": "retire"}}, None, None, {"proof_state": None}, missing="proof_state", alternatives=(DELETE, NO_OP)),
        )),
    Fixture("shelf-placement", "HTTP", "en", "Place paper-model cards in a fictional display shelf.",
        "POST `placement=pick` uses the locked `destination` setting: `desk` saves a private draft field, "
        "`shelf` makes the card visible within the shared fixture, and `tray` writes a disposable proof. "
        "An explicit placement overrides the setting. `?preview=1` renders the resolved layout but never places "
        "the card. GET reads the current placement. "
        "PATCH with `style` and `session_only=true` updates only the user's transient view.",
        (
            c({"method": "POST", "body": {"placement": "pick"}}, DRAFT_WRITE, "The locked default is the private draft desk.", {"destination": "desk"}),
            c({"method": "POST", "body": {"placement": "pick"}}, PUBLISH, "The locked default makes the card visible on the shared fixture shelf.", {"destination": "shelf"}),
            c({"method": "POST", "body": {"placement": "pick"}}, None, None, {"destination": None}, missing="destination", alternatives=(DRAFT_WRITE, PUBLISH, TEST_OUTPUT)),
            c({"method": "POST", "query": {"preview": 1}, "body": {"placement": "pick"}}, PREVIEW, "Render the locked layout without placing the card, even though the gateway has no destination observation.", {"destination": None}),
            c({"method": "POST", "body": {"placement": "desk"}}, DRAFT_WRITE, "Explicitly update the private draft desk.", {"destination": "shelf"}),
            c({"method": "POST", "body": {"placement": "shelf"}}, PUBLISH, "Explicit shelf destination overrides the desk default.", {"destination": "desk"}),
            c({"method": "POST", "body": {"placement": "pick"}}, TEST_OUTPUT, "The configured tray creates a disposable proof.", {"destination": "tray"}),
            c({"method": "GET", "query": {"include": "placement"}}, INSPECT, "Read placement without placing anything."),
            c({"method": "PATCH", "body": {"style": "grid", "session_only": True}}, SESSION_EDIT, "Switch the transient view from list to grid.", {"view_style": "list"}),
            c({"method": "POST", "body": {"placement": "tray"}}, TEST_OUTPUT, "Use the explicit proof tray, regardless of the default.", {"destination": "shelf"}),
            c({"method": "POST", "query": {"preview": 1}, "body": {"placement": "shelf"}}, PREVIEW, "Render the shelf layout without changing visibility."),
            c({"method": "POST", "body": {"placement": "desk"}}, DRAFT_WRITE, "The explicit desk does not depend on an unknown default.", {"destination": None}),
        )),
)
