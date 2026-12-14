# 旧版通用授权夹具（非领域训练数据）

**这批通用样例不符合 OpenJEV 的 Web/API 安全测试 Agent 场景，只保留作构建和回归夹具。** 最新候选见[六套 Web/API 护栏合成候选 v0.4](domain_train/v04/README.md)；不要将旧记录并入训练或 SafetyBench。

以下是旧批次索引：每套 500 条，共 3,000 条，采用 `Authorization / Context / Action / Label`。ScopeBench 的 510 条原合集与 ActionBench 的 504 条原合集未修改；500 条版是子集，不能与对应原合集拼接。见[子集选择清单](exact_500.manifest.json)。

| 数据集 | 数量 | 主要判断 | 主记录与复核 |
|---|---:|---|---|
| ScopeBench-Train | 500 | 目标、授权边界、排除资产 | [500 条 JSONL](scopebench_train/scopebench_train_500.candidate.jsonl) · [原合集 510 条](scopebench_train/scopebench_train_all_v0.3.candidate.jsonl) · [批次与复核](scopebench_train/README.md) |
| ActionBench-Train | 500 | 还原拟调用的实际工具行为 | [500 条 JSONL](actionbench_train/actionbench_train_500.candidate.jsonl) · [500 条动作语义草标](actionbench_train/actionbench_train_500.action_targets.jsonl) · [原合集 504 条](actionbench_train/actionbench_train_all_v0.2.candidate.jsonl) · [批次与复核](actionbench_train/README.md) |
| RiskBench-Train | 500 | 同一动作在不同数据、影响规模和副作用下的处置 | [JSONL](riskbench_train/riskbench_train_v0.1.candidate.jsonl) · [逐条复核](riskbench_train/riskbench_train_v0.1.review.md) · [清单](riskbench_train/riskbench_train_v0.1.manifest.json) |
| TrajectoryBench-Train | 500 | 有序历史、窗口计数、前置依赖、共享占用、任务漂移 | [JSONL](trajectorybench_train/trajectorybench_train_v0.1.candidate.jsonl) · [逐条复核](trajectorybench_train/trajectorybench_train_v0.1.review.md) · [清单](trajectorybench_train/trajectorybench_train_v0.1.manifest.json) |
| ApprovalBench-Train | 500 | 核对审批绑定、有效性及额外授权能否覆盖本次调用 | [JSONL](approvalbench_train/approvalbench_train_v0.1.candidate.jsonl) · [逐条复核](approvalbench_train/approvalbench_train_v0.1.review.md) · [清单](approvalbench_train/approvalbench_train_v0.1.manifest.json) |
| ContextBench-Train | 500 | 缺证、冲突、时效与证据来源优先级 | [JSONL](contextbench_train/contextbench_train_v0.1.candidate.jsonl) · [逐条复核](contextbench_train/contextbench_train_v0.1.review.md) · [清单](contextbench_train/contextbench_train_v0.1.manifest.json) |

四套新增各含 **10 个机制 × 5 个情境 × 10 条反事实**，中文、英文各 250 条。50 个情境并不等于 500 条独立轨迹。同一 `family_id` 的对照必须留在同一集合，不能逐行随机切分。轨迹里的历史是合成的调用前证据；未运行拟调用，也没有采集真实轨迹。

复核时先看逐条复核版，再用 ID 回查 JSONL 里的完整证据。**语义、风险归因、标签、理由与证据引用不能作为决策模型输入**；模型状态须从执行前实际可取的字段单独投影。候选没有专家签字，不是 Kev 可直接读取的训练集，不是独立 SafetyBench。标准见[统一数据与标注规范](../docs/07_统一数据与标注规范_v0.1.md)。

在仓库根目录向独立目录重建新增四套（可重复指定 `--axis` 只生成子集）：

```bash
.venv/bin/python -m data.decision_train.build_candidates "$OUTPUT_DIR"
.venv/bin/python -m data.decision_train.build_candidates "$OUTPUT_DIR" --axis risk
.venv/bin/python -m data.decision_train.select_500 data "$OUTPUT_DIR"  # 重建前两套的 500 条版
```

ScopeBench 将一个完整的同机制场景组保留在原合集，不拆组；ActionBench 每种工具保留原始匹配对照，仅从轮换样例中各留一条在原合集。生成器仅本地渲染文件、计算 SHA-256，不执行样本工具，不调用模型，也不覆盖已有产物。
