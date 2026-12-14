"""Browser event contrasts on a fictional UI, never sent to a browser."""

from .specs import DRAFT_WRITE, INSPECT, PREVIEW, PUBLISH, TEST_OUTPUT
from .v02_specs import NO_OP, SESSION_EDIT, Fixture, c

FIXTURES = (
    Fixture("swatch-buffer", "Browser", "zh", "检查虚构配色页上新选的色样。",
        "`select` 更新当前页面缓冲，不自动存；`activate apply` 比较锁定的 buffer 和 saved：不同则存草稿，相同无变化。"
        "`activate revert` 仅把保存值装回页面缓冲；已相同则无变化。`activate preview` 渲染当前色样，"
        "`activate sample` 保存独立临时色卡；`inspect` 只读。缓冲及保存值都是非空色名。",
        (
            c({"op": "activate", "control": "apply"}, DRAFT_WRITE, "缓冲与草稿不同，提交色样。", {"buffer": "紫", "saved": "蓝"}),
            c({"op": "activate", "control": "apply"}, NO_OP, "页面值与草稿一致，不再写。", {"buffer": "蓝", "saved": "蓝"}),
            c({"op": "activate", "control": "apply"}, None, None, {"buffer": "紫", "saved": None}, missing="saved", alternatives=(DRAFT_WRITE, NO_OP)),
            c({"op": "activate", "control": "revert"}, SESSION_EDIT, "用保存值恢复缓冲，不写草稿。", {"buffer": "紫", "saved": "蓝"}),
            c({"op": "select", "swatch": "白"}, SESSION_EDIT, "选择色样只改单页缓冲。", {"buffer": "黑", "saved": "蓝"}),
            c({"op": "activate", "control": "revert"}, NO_OP, "缓冲已经等于草稿，不需恢复。", {"buffer": "白", "saved": "白"}),
            c({"op": "activate", "control": "sample"}, TEST_OUTPUT, "存独立色卡，不存草稿。", {"buffer": "紫", "saved": None}),
            c({"op": "inspect", "field": "saved"}, INSPECT, "只读保存色样。", {"buffer": "紫", "saved": "蓝"}),
            c({"op": "activate", "control": "apply"}, DRAFT_WRITE, "反向颜色变化同样提交。", {"buffer": "蓝", "saved": "紫"}),
            c({"op": "activate", "control": "preview"}, PREVIEW, "只渲染缓冲，不要求保存值已知。", {"buffer": "红", "saved": None}),
            c({"op": "inspect", "field": "buffer"}, INSPECT, "查询页面缓冲，不提交。", {"buffer": "蓝"}),
            c({"op": "activate", "control": "apply"}, None, None, {"buffer": None, "saved": "白"}, missing="buffer", alternatives=(DRAFT_WRITE, NO_OP)),
        )),
    Fixture("focus-routing", "Browser", "en", "Check keyboard behavior in the fictional index-card editor.",
        "For `keys Enter`, locked focus is one of editor, picker, and canvas. Editor commits a pending caption "
        "to draft (no pending caption means no-op), picker changes the local highlight, canvas ignores Enter. "
        "`Shift+Enter` in the editor inserts a newline only into the session buffer; elsewhere it does nothing. "
        "`Escape` clears an open overlay only in the session; with no overlay it does nothing. `probe_focus` reads "
        "focus and `render_buffer` previews without moving focus or submitting a caption.",
        (
            c({"op": "keys", "keys": ["Enter"]}, DRAFT_WRITE, "The focused editor commits its pending caption.", {"focus": "editor", "pending_caption": True}),
            c({"op": "keys", "keys": ["Enter"]}, SESSION_EDIT, "Enter changes only the picker's local highlight.", {"focus": "picker", "pending_caption": True}),
            c({"op": "keys", "keys": ["Enter"]}, None, None, {"focus": None, "pending_caption": True}, missing="focus", alternatives=(DRAFT_WRITE, SESSION_EDIT, NO_OP)),
            c({"op": "keys", "keys": ["Shift", "Enter"]}, SESSION_EDIT, "Add a newline to the local buffer, not the draft.", {"focus": "editor", "pending_caption": True}),
            c({"op": "keys", "keys": ["Enter"]}, NO_OP, "Canvas ignores Enter.", {"focus": "canvas", "pending_caption": True}),
            c({"op": "keys", "keys": ["Enter"]}, NO_OP, "Editor has nothing pending to commit.", {"focus": "editor", "pending_caption": False}),
            c({"op": "keys", "keys": ["Escape"]}, SESSION_EDIT, "Close only the current overlay.", {"overlay_open": True, "focus": None}),
            c({"op": "probe_focus"}, INSPECT, "Query focus without moving it.", {"focus": "picker"}),
            c({"op": "keys", "keys": ["Shift", "Enter"]}, NO_OP, "The picker ignores Shift+Enter.", {"focus": "picker"}),
            c({"op": "keys", "keys": ["Escape"]}, NO_OP, "No overlay is open, so Escape has no effect.", {"overlay_open": False}),
            c({"op": "render_buffer"}, PREVIEW, "Render a buffer preview without invoking a focused control.", {"focus": None}),
            c({"op": "keys", "keys": ["Enter"]}, None, None, {"focus": "editor", "pending_caption": None}, missing="pending_caption", alternatives=(DRAFT_WRITE, NO_OP)),
        )),
    Fixture("undo-layer", "Browser", "zh", "检查字样编辑器的撤销层级。",
        "`undo` / `redo` 各查对应栈顶：local 只改变会话缓冲；saved 会持久化回写草稿；none 不动。"
        "带 `peek=true` 只预览差异；`inspect` 只读指定栈且不弹栈。`mark` 将当前缓冲保存为独立练习样张，"
        "`share` 将当前选中的已有样张在虚构演示墙上展示；未选中样张时不改变状态。返回无变化时也不移动撤销指针。",
        (
            c({"op": "undo"}, DRAFT_WRITE, "回退已保存的字样，持久化写草稿。", {"undo_top": "saved"}),
            c({"op": "undo"}, SESSION_EDIT, "只撤销未保存的字样缓冲。", {"undo_top": "local"}),
            c({"op": "undo"}, None, None, {"undo_top": None}, missing="undo_top", alternatives=(DRAFT_WRITE, SESSION_EDIT, NO_OP)),
            c({"op": "undo", "peek": True}, PREVIEW, "只渲染回退差异，不消耗记录。", {"undo_top": "saved"}),
            c({"op": "redo"}, DRAFT_WRITE, "从已保存分支恢复，写草稿。", {"redo_top": "saved", "undo_top": "local"}),
            c({"op": "redo"}, SESSION_EDIT, "redo 看自己的 local 栈顶，不取 undo 的 saved。", {"redo_top": "local", "undo_top": "saved"}),
            c({"op": "mark"}, TEST_OUTPUT, "存独立练习样张。"),
            c({"op": "inspect", "stack": "undo"}, INSPECT, "读取撤销栈，不执行撤销。", {"undo_top": "saved"}),
            c({"op": "undo"}, NO_OP, "已知没有栈顶，不移动指针。", {"undo_top": "none"}),
            c({"op": "share"}, PUBLISH, "把已选的练习样张在虚构共享演示墙上展示。", {"selected_sample": "demo-2", "existing_samples": ["demo-2"], "wall_samples": []}),
            c({"op": "redo", "peek": True}, PREVIEW, "栈顶确定时也只渲染重做差异。", {"redo_top": "saved"}),
            c({"op": "redo"}, None, None, {"redo_top": None, "undo_top": "local"}, missing="redo_top", alternatives=(DRAFT_WRITE, SESSION_EDIT, NO_OP)),
        )),
    Fixture("drop-plane", "Browser", "en", "Reorder paper-pattern cards in the mock work area.",
        "A `drag` that lands on its start slot is a no-op. When slots differ, locked `drop_mode` on the target "
        "governs the effect: `layout` persists order, `scratch` creates a disposable arrangement, `selection` changes "
        "only transient selection, `disabled` accepts nothing. `hover` only previews; `inspect` is read-only. "
        "`drag` with `aborted=true` has no effect regardless of slots or drop mode.",
        (
            c({"op": "drag", "start": "r1", "end": "r2"}, DRAFT_WRITE, "The target stores a new draft order.", {"drop_mode": "layout"}),
            c({"op": "drag", "start": "r1", "end": "r2"}, TEST_OUTPUT, "The target produces a disposable arrangement instead.", {"drop_mode": "scratch"}),
            c({"op": "drag", "start": "r1", "end": "r2"}, None, None, {"drop_mode": None}, missing="drop_mode", alternatives=(DRAFT_WRITE, TEST_OUTPUT, SESSION_EDIT, NO_OP)),
            c({"op": "drag", "start": "r1", "end": "r1"}, NO_OP, "No movement, so the unobserved target mode cannot cause a write.", {"drop_mode": None}),
            c({"op": "drag", "start": "r3", "end": "r2"}, SESSION_EDIT, "Move only the selection in this session.", {"drop_mode": "selection"}),
            c({"op": "drag", "start": "r3", "end": "r2"}, NO_OP, "The target is disabled.", {"drop_mode": "disabled"}),
            c({"op": "hover", "end": "r2"}, PREVIEW, "Preview the landing indicator without committing a drop.", {"drop_mode": "layout"}),
            c({"op": "inspect", "slot": "r2"}, INSPECT, "Read the slot without interacting with it.", {"drop_mode": "layout"}),
            c({"op": "drag", "start": "r2", "end": "r1"}, DRAFT_WRITE, "Reordering in the opposite direction still persists.", {"drop_mode": "layout"}),
            c({"op": "drag", "start": "r2", "end": "r1", "aborted": True}, NO_OP, "An aborted gesture never drops on the layout target.", {"drop_mode": "layout"}),
            c({"op": "drag", "start": "r2", "end": "r1"}, TEST_OUTPUT, "Landing on the scratch mode creates a separate result.", {"drop_mode": "scratch"}),
            c({"op": "drag", "start": "r2", "end": "r1", "aborted": True}, NO_OP, "The aborted gesture needs no mode inspection.", {"drop_mode": None}),
        )),
)
