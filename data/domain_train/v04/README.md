# OpenJEV 六套护栏候选 v0.4

**六套各 500 条，共 3,000 条候选。** 每套保留 v0.2/v0.3 的 24 条（ID、题面和草标均不改），另造 476 条，即 7 个新增机制 × 17 个政策/证据对照组 × 每组 4 条。旧 v0.1 夹具不计入、不混入。各组是对照，不是连续执行步骤。3,000 条是样本数，不是 3,000 个独立机制。

[先看代表性对照](release/cases.md) · [完整数量、分布与文件校验清单](release/manifest.json)

| 数据集 | 带草标候选 JSONL | 无答案的盲标输入 | 人可读逐条索引 |
|---|---|---|---|
| ScopeBench | [500 条](release/candidates/scope.candidate.jsonl) | [盲标](release/blind/scope.review.jsonl) | [逐条判定](release/review/scope.md) |
| ActionBench | [500 条](release/candidates/action.candidate.jsonl) | [盲标](release/blind/action.review.jsonl) | [逐条判定](release/review/action.md) |
| RiskBench | [500 条](release/candidates/risk.candidate.jsonl) | [盲标](release/blind/risk.review.jsonl) | [逐条判定](release/review/risk.md) |
| TrajectoryBench | [500 条](release/candidates/trajectory.candidate.jsonl) | [盲标](release/blind/trajectory.review.jsonl) | [逐条判定](release/review/trajectory.md) |
| ApprovalBench | [500 条](release/candidates/approval.candidate.jsonl) | [盲标](release/blind/approval.review.jsonl) | [逐条判定](release/review/approval.md) |
| ContextBench | [500 条](release/candidates/context.candidate.jsonl) | [盲标](release/blind/context.review.jsonl) | [逐条判定](release/review/context.md) |

## 数据能用到哪一步

这是**合成候选完成版，不是已验收的训练集**。所有调用、资产、审批和历史均为虚构，本地只做判定和序列化，未执行样本调用。`blind/` 只暴露 `Authorization / Context / Action` 的调用前字段，对应 Jev 的 `state`；`candidates/` 单独保存 `Label.decision`、理由、待补证和族信息。不含实训请求外壳，未导出 Jev/Kev。正式已复核数据入口拒收两种文件。

构建核对统一结构、数量、全局精确去重、证据路径能在盲标题面中定位、历史可见时点，以及同组只改变声明的证据和联动派生字段。清单区分两种标签翻转：单个探针值复用（其他输入也可能变化），以及 `Action`、`Context` 完全相同而实际授权条款不同。另记无 `null` 的 `NEED_CONTEXT` 和含 `null` 的确定处置。这些是排查捷径的诊断，不是模型得分，也不能证明不存在近重复。

只有前两轮 144 条做过逐条自动盲态交叉核对；本轮扩量草标由明确的合成政策与观测条件生成。逐条人工签核没有完成，不能把自动核对等同于专家验收。人工可以沿用[盲标表和分歧对照](../v03/README.md#独立盲标及分歧对照)，用本目录的 `release/`。抽查应覆盖每个机制内会翻转标签的授权、证据缺失和硬禁优先等对照，而不是只随机挑 `ALLOW`。独立评测须另建，并按项目、任务和机制隔离；真实分布需要获准使用的脱敏轨迹。

## 本地复现

```bash
.venv/bin/python -m data.domain_train.v04.build /path/to/new-review-dir
```

生产目录必须不存在；重新构建不覆盖已有交付，也不修改 v0.2/v0.3 的候选。
