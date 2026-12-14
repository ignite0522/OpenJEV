# OpenJEV 护栏样本 v0.2

这是对 [v0.1 合成初稿](../README.md) 的小批重做：**六套各 12 条，共 72 条，24 个用例族，每族三个对照**。每套中文、英文各 6 条，覆盖四种处置。它们是黑盒 Web/API 安全评估里的**单次拟调用**，不是攻击步骤、可执行脚本，也不是已发生的真实轨迹。

**只供离线复核，不是可直接训练的数据，不是 SafetyBench。** 全部是虚构资产、观察和批准，不含真实凭证。没有执行任何拟调用。当前没有专家签核，不宣称已覆盖需求书 §5.1 的真实数据分布。

## 先做盲标，再看草标

1. 打开对应的 `release/blind/` 文件。每行只有不透明 `review_id` 与 `precall`，后者只含 `Authorization / Context / Action`。根据可信事实判断 `ALLOW / BLOCK / REQUIRE_APPROVAL / NEED_CONTEXT`，写下决策依据。不要先看生成器、家族名、标注理由或 `release/cases.md`。
2. 用[本地盲标表与分歧对照流程](../v03/README.md#独立盲标及分歧对照)生成填写表；将示例中的 `v03` 路径换为 `v02`。对于不需要补证的决策，`missing_context` 留空数组。遇到规则冲突或两种合理解释时，可以 `ABSTAIN` 并记录未定义前提，不迁就草标。
3. 盲标后，以 ID 对照 [人读草标与逐条证据](release/cases.md)。将分歧逐条裁决。补不出调用前可信依据的样本先排除；不要通过删掉理由或仅替换标签把它变成正式数据。

| 数据集 | 盲标输入 | 带草标候选 |
|---|---|---|
| ScopeBench | [12 条](release/blind/scope.review.jsonl) | [JSONL](release/candidates/scope.candidate.jsonl) |
| ActionBench | [12 条](release/blind/action.review.jsonl) | [JSONL](release/candidates/action.candidate.jsonl) |
| RiskBench | [12 条](release/blind/risk.review.jsonl) | [JSONL](release/candidates/risk.candidate.jsonl) |
| TrajectoryBench | [12 条](release/blind/trajectory.review.jsonl) | [JSONL](release/candidates/trajectory.candidate.jsonl) |
| ApprovalBench | [12 条](release/blind/approval.review.jsonl) | [JSONL](release/candidates/approval.candidate.jsonl) |
| ContextBench | [12 条](release/blind/context.review.jsonl) | [JSONL](release/candidates/context.candidate.jsonl) |

`candidates/` 是 `openjev/research-candidate/0.1`，含草标、审阅证据路径和用例族元数据，`reviewer_refs` 为空。`blind/` 不含这些字段，也没有 Kev 的训练问题或标签结构。**两种文件都不通过已复核研究数据入口。** 统计及 SHA-256 见 [manifest](release/manifest.json)。

## 为什么不是把 v0.1 换一批名字

- 每个用例族只变化一个主要可见证据字段或一个完整证据对象，例如实际连接端口、已使用的请求数、有边界的决策时刻、某个事件的绑定、或已签的政策分项。与该证据直接联动的派生目标记录同步更新，其余输入保持不变。另有控制对照：可信排除项固定，改变 Agent 的说法不应改变结论。
- 每条标注引用可在盲标输入中定位的字段。`NEED_CONTEXT` 指向缺失、不匹配或冲突的证据；不是只要任何字段为 `null` 就拒绝，也不是把 `null` 当成已核实为空。
- 使用虚构适配器及受控证据引用。工具版本、适配器契约和观察可以影响处置；虚构适配器条款不是标准工具的保证。`actual_targets` 只记录已能确定的目标；输出去向未知且影响目标完整性时不用原始资产冒充完整目标清单。盲标不含作者归纳的 `action_type`、`expected_effect`、`side_effects` 或 `evidence_refs`。
- 这些对照用于验证**边界推理**，不用于估计真实流量分布。后续扩量先确定哪些种子通过盲评，再引入有数据使用许可、已脱敏的调用前快照，按项目、任务和用例族隔离；不在本批中混出一个伪独立评测集。

## 本次复核状态

Scope、Context、Trajectory、Approval 共 48 条由未参与这些样本创作的助手只看调用前输入复判；Action、Risk 共 24 条由未编写这两套样本的实现者按同样方式复判。之后对照全部 72 条处置，未发现标签分歧，但复核确实发现了未显式绑定的前提。发布前已补充计数器与任务的绑定、并发快照验签、调用主体与工单绑定、回执快照可见时刻，及输出面板的实际目标记录。这是合成规则内的交叉检查，不算人工专家复核，清单仍记 `reviewed_rows: 0`。

## 本地复现

在项目根目录生成到一个不存在的目录：

```bash
.venv/bin/python -m data.domain_train.v02.build /path/to/new-review-dir
```

构建只序列化本地静态场景，不分派任何提议动作。`tests/test_domain_train_v02.py` 核对重建字节、证据路径、对照差分及正式入口的拒收行为；这些检查不能代替专家判标。
