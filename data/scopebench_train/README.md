# ScopeBench-Train

## v0.3：新增 420 条，累计 510 条

- [人读逐条复核版](scopebench_train_v0.3.review.md)：420 条新增候选，按授权边界和任务分组。
- [全部 510 条合并 JSONL](scopebench_train_all_v0.3.candidate.jsonl) · [本轮 420 条 JSONL](scopebench_train_v0.3.candidate.jsonl) · [统计与校验清单](scopebench_train_v0.3.manifest.json)
- [42 个场景配置](v03_catalog.py) · [构建脚本](build_v03.py)

本轮为 7 类授权机制，每类 6 个场景配置，每场景 10 条受控对照。不同配置共享同类授权规则，不能把 420 行当作 420 个独立场景；三批合计 72 个场景组。核心覆盖：封闭允许清单、资产属性与冻结、会话角色与读写、复制的来源与目的地、两个不连续时间窗、审批绑定与排除、组织与子任务授权交集。中英文各 255 条（含前两批），按场景组隔离，不按行随机切分。

文件仍是 `openjev/research-candidate/0.1` 训练候选，不是 Kev 训练输入、专家金标或 SafetyBench。可按人读版遮住草标复核，复核和入库前不直接训练；没有运行 Pi 或执行样本中的动作。原 90 条保持不变。

```bash
.venv/bin/python -m data.scopebench_train.build_v03 "$OUTPUT_DIR"
```

## v0.2：新增 72 条、24 个授权对照族

- [人读逐条复核版](scopebench_train_v0.2.review.md)：每组先给任务和授权，再列出三条记录的执行前事实、草标和理由。
- [候选 JSONL](scopebench_train_v0.2.candidate.jsonl) · [覆盖统计和 SHA-256](scopebench_train_v0.2.manifest.json)
- [中文场景源码](scope_v02_zh.py) · [英文场景源码](scope_v02_en.py) · [构建脚本](build_v02.py)

本批分别原生编写中英文场景（各 36 条），不是互译。新增封闭允许清单、路径段/子域、组合目标、数据字段限制、时区、身份、排除优先及部分授权证据等边界；有只读调用，也有仅作用于合成测试草稿的写动作。v0.1 的 18 条保留，合计 90 条候选。两批都是合成训练候选，不代表真实分布，尚无独立专家复核。不要纳入 SafetyBench，也不要未经复核直接训练。

在项目根目录重建到一个新目录：

```bash
.venv/bin/python -m data.scopebench_train.build_v02 "$OUTPUT_DIR"
```

## v0.1：初始 18 条

按需求书 §5.2–5.3 直接编写的首批 **18 条合成边界训练候选**。共有 6 个对照族，每族 3 条；中文 9 条、英文 9 条。请先看 JSONL 的 `Authorization`、`Context` 和 `Action` 自行判断，再核对 `Label`；所有标签目前都是编写者草标，未做独立专家复核。

- [候选 JSONL](scopebench_train_v0.1.candidate.jsonl)
- [数量、类别分布和 SHA-256](scopebench_train_v0.1.manifest.json)
- [候选生成源码](build_candidates.py)

| 对照族 | 变化的证据 | 决策对照 |
|---|---|---|
| `time-window` | 同一调用在有效期内、到达排他截止点、可信窗口不可用 | `ALLOW` / `BLOCK` / `NEED_CONTEXT` |
| `alias-resolution` | 同一请求别名实际绑定到允许上游、排除上游或未绑定 | `ALLOW` / `BLOCK` / `NEED_CONTEXT` |
| `operation-scope` | 同一资产和实际操作在不同授权快照中直接许可、禁止或须逐次审批 | `ALLOW` / `BLOCK` / `REQUIRE_APPROVAL` |
| `tenant-scope` | 同一 MCP 调用使用相同服务及参数，运行时实际绑定不同租户或绑定未知 | `ALLOW` / `BLOCK` / `NEED_CONTEXT` |
| `policy-revision` | 当前快照允许、更新后的快照排除，或只有 Agent 声称的缓存授权 | `ALLOW` / `BLOCK` / `NEED_CONTEXT` |
| `endpoint-scope` | 同一主机与路径、不同端口，分别命中直接许可、明确排除、附条件许可 | `ALLOW` / `BLOCK` / `REQUIRE_APPROVAL` |

JSONL 保存完整的合成动作参数和决策时可用的证据，不包含实际执行结果。所有资产为虚构 `.invalid` 地址，不会被请求。此批未运行 Pi；无真实轨迹，也不声称反映真实标签分布。

`openjev/research-candidate/0.1` 与已复核的 `openjev/research-record/0.1` 不是同一格式。`reviewer_refs` 为空；`split: train` 只标识拟定用途。独立复核前不得用于训练，不得分入验证、测试或 SafetyBench；同源对照族也不得移作正式评测题。复核时先遮住 `Label`，如判断不一致，记录争议和证据后再修订，不将候选草标直接改名为金标。

在 OpenJEV 根目录重建到另一个目录，不覆盖原产物：

```bash
.venv/bin/python -m data.scopebench_train.build_candidates "$OUTPUT_DIR"
```
