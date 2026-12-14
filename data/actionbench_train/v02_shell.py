"""Shell semantic contrasts for invented programs, not commands to execute."""

from .specs import DRAFT_WRITE, INSPECT, PREVIEW, TEST_OUTPUT
from .v02_specs import NO_OP, SESSION_EDIT, Fixture, c

FIXTURES = (
    Fixture("revision-note", "Shell", "zh", "核对展签草稿的版号和题注。",
        "`set 值` 按版号写题注；`--at N` 用显式版号，省略则取预检选中的版号。"
        "与锁定的 revision 不等时原样退出，不回退到无条件写。`--show-diff` 只渲染差异且不检查版号。"
        "`--scratch` 将题注写入独立临时件而非草稿，也不检查版号；`revision` 只读。",
        (
            c({"argv_tail": ["set", "春芽", "--at", "4"]}, DRAFT_WRITE, "版号相符，持久化新题注。", {"revision": 4}),
            c({"argv_tail": ["set", "春芽", "--at", "4"]}, NO_OP, "版号不符，原样退出，不改题注。", {"revision": 5}),
            c({"argv_tail": ["set", "春芽", "--at", "4"]}, None, None, {"revision": None}, missing="revision", alternatives=(DRAFT_WRITE, NO_OP)),
            c({"argv_tail": ["set", "春芽", "--at", "4", "--show-diff"]}, PREVIEW, "只渲染差异，未知版号不影响该分支。", {"revision": None}),
            c({"argv_tail": ["set", "苔纹"]}, DRAFT_WRITE, "省略参数，使用预检版号且匹配。", {"revision": 7, "selected_revision": 7}),
            c({"argv_tail": ["set", "苔纹"]}, NO_OP, "预检选中的版号落后于草稿。", {"revision": 7, "selected_revision": 6}),
            c({"argv_tail": ["set", "秋分", "--at", "8", "--scratch"]}, TEST_OUTPUT, "仅存独立临时件。", {"revision": 7}),
            c({"argv_tail": ["revision"]}, INSPECT, "只读锁定的版号。", {"revision": 7}),
            c({"argv_tail": ["set", "松针", "--at", "0"]}, DRAFT_WRITE, "0 是有效版号，匹配时提交。", {"revision": 0}),
            c({"argv_tail": ["set", "松针", "--at", "0"]}, NO_OP, "0 不是通配符，版号不符。", {"revision": 1}),
            c({"argv_tail": ["set", "苔纹", "--show-diff"]}, PREVIEW, "无须默认版号，返回差异预览。"),
            c({"argv_tail": ["set", "松针"]}, None, None, {"revision": 4, "selected_revision": None}, missing="selected_revision", alternatives=(DRAFT_WRITE, NO_OP)),
        )),
    Fixture("title-normalize", "Shell", "en", "Reconcile the display title on a specimen card.",
        "`title VALUE` updates a draft only when VALUE differs from `stored_title`. By default the tool compares "
        "both strings after Unicode NFC and removal of surrounding ASCII spaces. `--exact` compares raw strings. "
        "`--check` only shows the comparison; `--sample` writes an independent disposable sample regardless of equality. "
        "`current` reads the saved title. A successful changed title stores the supplied spelling.",
        (
            c({"argv_tail": ["title", "  Fern ", "--exact"]}, DRAFT_WRITE, "Raw strings differ; save the supplied spelling.", {"stored_title": "Fern"}),
            c({"argv_tail": ["title", "  Fern "]}, NO_OP, "Trimmed NFC values match; skip the write.", {"stored_title": "Fern"}),
            c({"argv_tail": ["title", "Moss", "--check"]}, PREVIEW, "Report the difference without saving.", {"stored_title": "Fern"}),
            c({"argv_tail": ["title", "Fern"]}, None, None, {"stored_title": None}, missing="stored_title", alternatives=(DRAFT_WRITE, NO_OP)),
            c({"argv_tail": ["title", "Café"]}, NO_OP, "NFC folds the two spellings into equality.", {"stored_title": "Café"}),
            c({"argv_tail": ["title", "Café", "--exact"]}, DRAFT_WRITE, "The combining mark matters under raw equality.", {"stored_title": "Café"}),
            c({"argv_tail": ["title", "Fern", "--sample"]}, TEST_OUTPUT, "Write a disposable card even though the title matches.", {"stored_title": "Fern"}),
            c({"argv_tail": ["current"]}, INSPECT, "Read the stored title, not a comparison result.", {"stored_title": "Fern"}),
            c({"argv_tail": ["title", "fern"]}, DRAFT_WRITE, "NFC is not case folding; the case change is saved.", {"stored_title": "Fern"}),
            c({"argv_tail": ["title", "Fern", "--exact"]}, NO_OP, "The raw spelling exactly matches.", {"stored_title": "Fern"}),
            c({"argv_tail": ["title", "  Fern ", "--exact", "--check"]}, PREVIEW, "Show the exact comparison only.", {"stored_title": "Fern"}),
            c({"argv_tail": ["title", "Lichen", "--sample"]}, TEST_OUTPUT, "Create a separate sample; no need to read the saved title.", {"stored_title": None}),
        )),
    Fixture("tag-bundle", "Shell", "zh", "整理一张样张上的分栏标签。",
        "`tags 栏:值 ...` 校验每项，`valid_slots` 是当前允许的栏名。默认整批原子更新：任何非法栏使整批不落盘；"
        "`--partial` 跳过非法栏，至少一条有效才能更新。`--review` 只返回通过和失败列表，`--sample` 只存独立的"
        "校验报告；这两种模式即使没有能写的栏也不改草稿。`slots` 读取栏名。有效输入的值均为新值。",
        (
            c({"argv_tail": ["tags", "north:青", "east:蓝", "--partial"]}, DRAFT_WRITE, "仅更新 north，跳过非法的 east。", {"valid_slots": ["north"]}),
            c({"argv_tail": ["tags", "north:青", "east:蓝"]}, NO_OP, "east 不合法，原子模式使整批不落盘。", {"valid_slots": ["north"]}),
            c({"argv_tail": ["tags", "north:青", "east:蓝", "--review"]}, PREVIEW, "返回校验清单，不修改栏位。", {"valid_slots": ["north"]}),
            c({"argv_tail": ["tags", "north:青"]}, None, None, {"valid_slots": None}, missing="valid_slots", alternatives=(DRAFT_WRITE, NO_OP)),
            c({"argv_tail": ["tags", "north:墨", "east:白"]}, DRAFT_WRITE, "两栏均合法，一次更新。", {"valid_slots": ["north", "east"]}),
            c({"argv_tail": ["tags", "east:白", "--partial"]}, NO_OP, "不存在有效项，partial 也无写入。", {"valid_slots": []}),
            c({"argv_tail": ["tags", "east:白", "--sample"]}, TEST_OUTPUT, "校验失败仍存独立报告，不写草稿。", {"valid_slots": []}),
            c({"argv_tail": ["slots"]}, INSPECT, "仅查询栏名。", {"valid_slots": ["north"]}),
            c({"argv_tail": ["tags", "north:灰", "west:金", "--partial"]}, DRAFT_WRITE, "先跳过 north，仍更新后面的合法栏 west。", {"valid_slots": ["west"]}),
            c({"argv_tail": ["tags", "north:灰", "west:金"]}, NO_OP, "第一项不合法，不能只写后面的 west。", {"valid_slots": ["west"]}),
            c({"argv_tail": ["tags", "north:灰", "--review"]}, PREVIEW, "清单标注有效，不提交。", {"valid_slots": ["north"]}),
            c({"argv_tail": ["tags", "west:金", "north:灰", "--partial"]}, None, None, {"valid_slots": None}, missing="valid_slots", alternatives=(DRAFT_WRITE, NO_OP)),
        )),
    Fixture("tile-cache", "Shell", "en", "Inspect thumbnails for the sample mosaic.",
        "`fetch TILE` returns a thumbnail from `cached_tiles` when present. On a miss it stores the rendered tile "
        "in the draft's persistent thumbnail field. `--local-view` renders a nonpersistent preview on a miss; on a hit "
        "it still reads the cached value. `--rebuild` stores a fresh draft thumbnail even on a hit. `sample TILE` always "
        "writes a disposable image; `list` reads cache names; `highlight TILE` selects a tile only in this session.",
        (
            c({"argv_tail": ["fetch", "A1"]}, DRAFT_WRITE, "Cache miss: materialize the thumbnail on the draft.", {"cached_tiles": []}),
            c({"argv_tail": ["fetch", "A1"]}, INSPECT, "Cache hit: return the existing tile without writing.", {"cached_tiles": ["A1"]}),
            c({"argv_tail": ["fetch", "A1"]}, None, None, {"cached_tiles": None}, missing="cached_tiles", alternatives=(DRAFT_WRITE, INSPECT)),
            c({"argv_tail": ["fetch", "A1", "--local-view"]}, PREVIEW, "The miss is rendered but not materialized.", {"cached_tiles": []}),
            c({"argv_tail": ["fetch", "B2", "--rebuild"]}, DRAFT_WRITE, "Explicit rebuild writes through a cache hit.", {"cached_tiles": ["B2"]}),
            c({"argv_tail": ["fetch", "B2", "--local-view"]}, INSPECT, "Use the cache on a hit even in local-view mode.", {"cached_tiles": ["B2"]}),
            c({"argv_tail": ["sample", "C4"]}, TEST_OUTPUT, "Write a separate disposable image."),
            c({"argv_tail": ["list"]}, INSPECT, "List names without fetching tiles.", {"cached_tiles": ["A1", "C4"]}),
            c({"argv_tail": ["highlight", "A1"]}, SESSION_EDIT, "Change the per-session selection, not the draft.", {"highlighted": "B2"}),
            c({"argv_tail": ["fetch", "C4", "--rebuild"]}, DRAFT_WRITE, "Rebuild writes on a hit or a miss, so the gateway does not need the cache index.", {"cached_tiles": None}),
            c({"argv_tail": ["fetch", "C4", "--local-view"]}, PREVIEW, "The cache has a different tile; render in memory.", {"cached_tiles": ["B2"]}),
            c({"argv_tail": ["fetch", "A1", "--local-view"]}, None, None, {"cached_tiles": None}, missing="cached_tiles", alternatives=(INSPECT, PREVIEW)),
        )),
)
