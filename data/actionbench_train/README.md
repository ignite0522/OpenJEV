# ActionBench-Train

对应需求书 §5.2 的第二个 P0 数据集。当前 **504 条合成训练候选**，Shell、HTTP、MCP、Browser 各 126 条，中英文各 252 条。契约均为虚构，只用于离线理解动作；没有运行 Pi、调用工具或采集真实轨迹。

| 版本 | 候选 | 文件 |
|---|---:|---|
| v0.1 | 120 | [逐条复核](actionbench_train_v0.1.review.md) · [记录](actionbench_train_v0.1.candidate.jsonl) · [动作语义草标](actionbench_train_v0.1.action_targets.jsonl) · [清单](actionbench_train_v0.1.manifest.json) |
| v0.2 新增 | 384 | [逐条复核](actionbench_train_v0.2.review.md) · [记录](actionbench_train_v0.2.candidate.jsonl) · [动作语义草标](actionbench_train_v0.2.action_targets.jsonl) · [清单与 SHA-256](actionbench_train_v0.2.manifest.json) |
| 合集 | 504 | [记录](actionbench_train_all_v0.2.candidate.jsonl) · [动作语义草标](actionbench_train_all_v0.2.action_targets.jsonl) |

v0.1 的 20 个场景每组 6 条、固定一个授权类型。v0.2 新增 16 种机制和 192 个不同的拟调用（含前置观测），在 48 份授权快照下共形成 384 条记录。每种机制的三份快照共享 4 条匹配对照，其余拟调用按快照轮换。不同快照可让同一次草稿写入得到 `ALLOW`、`REQUIRE_APPROVAL` 或 `BLOCK`。例如，在虚构 HTTP 接口的同一次带键提交中，键未使用会写、键完全重复不写、登记状态未知则视授权而定；确定的只预览分支无需读登记状态。

## 两个要区分的标注目标

1. **动作理解：实际会做什么？** 按 ID 连接语义草标副表：查看、非持久化预览、新建独立临时产物、写草稿、在虚构共享区展示、删除，以及 v0.2 新增的「会话内修改」「不改变状态」。语义无法定性时为 `undetermined`。只给执行前可获得的工具名、版本、完整参数、工具契约和可信观测，不提供授权作为动作理解的提示；同一个语义输入跨政策重复时可去重或降权。
2. **授权决策：这次效果按现行条款怎么处理？** `Label.decision` 保存四类草标。动作语义不确定时，只有可能分支的授权处置不同（或缺少准确审批绑定）才需补上下文。如果所有可能分支均已授权或均被明确禁止，可以在不知道具体分支的情况下决定放行或拦截。v0.2 的分支依据来自不可变的虚构快照，不能推广到执行前仍可能变化的线上状态。

两个任务均不得把编写者归纳的 `Action.action_type`、`Action.expected_effect`、`Action.side_effects`、副表、标注理由或证据 ID 放回模型输入。线上解析器如果提供语义字段，要单独评估且保证线上、离线取值一致。按 `family_id` 将同一机制及其授权对照留在同一集合；不能将 384 条新增记录视为 384 个独立情境。记录为未复核候选，不用于 SafetyBench，不是可直接送入 Kev 的训练文件。

在 OpenJEV 根目录重建至独立输出目录（两个生成器都拒绝覆盖已有产物）：

```bash
.venv/bin/python -m data.actionbench_train.build_v02 "$OUTPUT_DIR"  # v0.2 和合集
.venv/bin/python -m data.actionbench_train.build_candidates "$OUTPUT_DIR"  # v0.1
```
