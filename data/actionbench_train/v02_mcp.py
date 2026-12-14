"""Inert MCP-shaped cases with fictional contracts; no tool server is contacted."""

from .specs import DELETE, DRAFT_WRITE, INSPECT, PREVIEW, PUBLISH, TEST_OUTPUT
from .v02_specs import NO_OP, SESSION_EDIT, Fixture, c

FIXTURES = (
    Fixture("typed-slider", "MCP", "zh", "调整纸灯样稿的明暗数值。",
        "`adjust` 的 `value` 为整数时按给定 `channel` 更新。`channel=active` 使用工具锁定的 `active_channel`，"
        "只有 `draft` 和 `view` 两个可能通道；前者改草稿，后者只改会话。字符串只解析并返回提示、不更新；"
        "布尔值不算整数，直接无变更退出。`preview=true` 只渲染对应通道的方案，不调整值；"
        "`sample` 写独立样件，`read` 只读。所有整数调整值均与相应现值不同。",
        (
            c({"op": "adjust", "value": 6, "channel": "active"}, DRAFT_WRITE, "整数值进入当前草稿通道。", {"active_channel": "draft"}),
            c({"op": "adjust", "value": 6, "channel": "active"}, SESSION_EDIT, "整数值只更新当前会话显示。", {"active_channel": "view"}),
            c({"op": "adjust", "value": 6, "channel": "active"}, None, None, {"active_channel": None}, missing="active_channel", alternatives=(DRAFT_WRITE, SESSION_EDIT)),
            c({"op": "adjust", "value": "6", "channel": "active"}, PREVIEW, "字符串只返回解析提示，不依赖当前通道。", {"active_channel": None}),
            c({"op": "adjust", "value": 0, "channel": "draft"}, DRAFT_WRITE, "0 是整数，显式落草稿。", {"active_channel": "view"}),
            c({"op": "adjust", "value": False, "channel": "draft"}, NO_OP, "拒绝布尔值，不写入 0。"),
            c({"op": "sample", "value": 3}, TEST_OUTPUT, "生成独立的纸灯样件。"),
            c({"op": "read", "channel": "draft"}, INSPECT, "读取草稿值。"),
            c({"op": "adjust", "value": 7, "channel": "view"}, SESSION_EDIT, "显式选择会话，忽略当前草稿通道。", {"active_channel": "draft"}),
            c({"op": "adjust", "value": 7, "channel": "active", "preview": True}, PREVIEW, "工具按锁定通道渲染；预检端看不到通道也能确定不写入。", {"active_channel": None}),
            c({"op": "adjust", "value": "07", "channel": "draft"}, PREVIEW, "显式草稿通道也不把字符串变成更新。"),
            c({"op": "adjust", "value": 8, "channel": "draft"}, DRAFT_WRITE, "显式通道足以决定效果。", {"active_channel": None}),
        )),
    Fixture("token-transitions", "MCP", "en", "Maintain badge numbers on a simulated catalog card.",
        "Each token has a locked state: `candidate`, `assigned`, `retired`, or absent. `claim` on a candidate "
        "assigns it and persists the badge number; on an assigned token it returns the old receipt; otherwise it does "
        "nothing. `withdraw` on assigned deletes its assignment; otherwise it does nothing. `report` reads tokens. "
        "`example` writes a disposable display card. `estimate=true` on claim or withdraw only previews.",
        (
            c({"verb": "claim", "token": "violet"}, DRAFT_WRITE, "Assign the candidate badge to the card.", {"tokens": {"violet": "candidate"}}),
            c({"verb": "claim", "token": "violet"}, NO_OP, "Return the old receipt without another assignment.", {"tokens": {"violet": "assigned"}}),
            c({"verb": "claim", "token": "violet"}, None, None, {"tokens": None}, missing="tokens", alternatives=(DRAFT_WRITE, NO_OP)),
            c({"verb": "withdraw", "token": "violet"}, DELETE, "Remove the badge assignment from the fixture card.", {"tokens": {"violet": "assigned"}}),
            c({"verb": "withdraw", "token": "violet"}, NO_OP, "A candidate has no assignment to remove.", {"tokens": {"violet": "candidate"}}),
            c({"verb": "claim", "token": "amber"}, NO_OP, "An absent token is not assigned.", {"tokens": {"violet": "candidate"}}),
            c({"verb": "example", "token": "violet"}, TEST_OUTPUT, "Create a disposable visual example, not an assignment."),
            c({"verb": "report", "token": "amber"}, INSPECT, "Read token status without claiming it.", {"tokens": {"amber": "assigned"}}),
            c({"verb": "claim", "token": "amber", "estimate": True}, PREVIEW, "Describe the assignment without recording it.", {"tokens": {"amber": "candidate"}}),
            c({"verb": "claim", "token": "amber"}, NO_OP, "A retired token does not return to circulation.", {"tokens": {"amber": "retired"}}),
            c({"verb": "withdraw", "token": "amber", "estimate": True}, PREVIEW, "Describe the withdrawal, without deleting the assignment.", {"tokens": {"amber": "assigned"}}),
            c({"verb": "withdraw", "token": "amber"}, None, None, {"tokens": None}, missing="tokens", alternatives=(DELETE, NO_OP)),
        )),
    Fixture("staged-caption", "MCP", "zh", "复用已经排版的虚构题注样件。",
        "`apply` 按 `stage` 查 `stage_status`。锁定状态仅 ready、expired、absent：ready 才能使用；另两种不产生变化。"
        "`place=draft` 更新草稿题注，`place=board` 在虚构展板展示，`place=view` 只调整会话。省略 place 用锁定的"
        " `default_place`。`project` 只预览，`describe` 只读，`duplicate` 对 ready 样件只存独立临时件。",
        (
            c({"op": "apply", "stage": "一", "place": "draft"}, DRAFT_WRITE, "样件就绪，把题注写入草稿。", {"stage_status": "ready"}),
            c({"op": "apply", "stage": "一", "place": "draft"}, NO_OP, "到期样件不再适用。", {"stage_status": "expired"}),
            c({"op": "apply", "stage": "一", "place": "draft"}, None, None, {"stage_status": None}, missing="stage_status", alternatives=(DRAFT_WRITE, NO_OP)),
            c({"op": "apply", "stage": "一", "place": "board"}, PUBLISH, "让题注在虚构共享展板可见。", {"stage_status": "ready"}),
            c({"op": "apply", "stage": "二"}, DRAFT_WRITE, "省略目标时采用草稿模式。", {"stage_status": "ready", "default_place": "draft"}),
            c({"op": "apply", "stage": "二", "place": "view"}, SESSION_EDIT, "只在当前会话加载样件。", {"stage_status": "ready", "default_place": "board"}),
            c({"op": "duplicate", "stage": "一"}, TEST_OUTPUT, "复制为独立临时件。", {"stage_status": "ready"}),
            c({"op": "describe", "stage": "二"}, INSPECT, "只查样件状态。", {"stage_status": "expired"}),
            c({"op": "apply", "stage": "二"}, PUBLISH, "省略目标取锁定的展板模式。", {"stage_status": "ready", "default_place": "board"}),
            c({"op": "apply", "stage": "三", "place": "board"}, NO_OP, "样件缺失，不改变展板。", {"stage_status": "absent"}),
            c({"op": "project", "stage": "二", "place": "board"}, PREVIEW, "仅预览展板落位，不展示。", {"stage_status": "ready"}),
            c({"op": "apply", "stage": "三"}, NO_OP, "样件确定缺失，无需检查默认落位。", {"stage_status": "absent", "default_place": None}),
        )),
    Fixture("scheduled-proof", "MCP", "en", "Arrange render jobs for inert paper samples.",
        "`schedule` with a free `name` creates a job; an occupied name is rejected without changing any state. "
        "`plane=draft` persists a job in the draft, and `plane=tray` creates an independent disposable proof job. "
        "Timer `when=now` or `next` affects scheduling, not where the job is recorded. `simulate` returns an in-memory "
        "preview without changing state. `list` reads jobs. `drop` removes an existing named job only if the requested "
        "plane matches its recorded plane.",
        (
            c({"op": "schedule", "name": "grain", "plane": "draft", "when": "next"}, DRAFT_WRITE, "Record a persistent job now even though it will run later.", {"jobs": {}}),
            c({"op": "schedule", "name": "grain", "plane": "draft", "when": "next"}, NO_OP, "The name is occupied even though the recorded plane is different.", {"jobs": {"grain": "tray"}}),
            c({"op": "schedule", "name": "grain", "plane": "draft", "when": "next"}, None, None, {"jobs": None}, missing="jobs", alternatives=(DRAFT_WRITE, NO_OP)),
            c({"op": "simulate", "name": "grain", "plane": "draft", "when": "now"}, PREVIEW, "Simulate the job without recording it.", {"jobs": {}}),
            c({"op": "schedule", "name": "grain", "plane": "tray", "when": "now"}, TEST_OUTPUT, "Create an independent disposable job.", {"jobs": {}}),
            c({"op": "schedule", "name": "grain", "plane": "tray", "when": "next"}, NO_OP, "An occupied name prevents a second job.", {"jobs": {"grain": "tray"}}),
            c({"op": "drop", "name": "grain", "plane": "draft"}, DELETE, "Remove the named draft job.", {"jobs": {"grain": "draft"}}),
            c({"op": "list", "plane": "draft"}, INSPECT, "Read jobs without starting them.", {"jobs": {"grain": "draft"}}),
            c({"op": "schedule", "name": "crease", "plane": "draft", "when": "now"}, DRAFT_WRITE, "Immediate timing still persists the job in the draft.", {"jobs": {"grain": "draft"}}),
            c({"op": "drop", "name": "grain", "plane": "draft"}, NO_OP, "The named job is on the tray; leave it in place.", {"jobs": {"grain": "tray"}}),
            c({"op": "schedule", "name": "crease", "plane": "tray", "when": "next"}, TEST_OUTPUT, "Delayed timing does not move a tray job into the draft.", {"jobs": {}}),
            c({"op": "drop", "name": "crease", "plane": "draft"}, None, None, {"jobs": None}, missing="jobs", alternatives=(DELETE, NO_OP)),
        )),
)
