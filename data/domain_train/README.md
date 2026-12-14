# OpenJEV Web/API 安全护栏合成初稿 v0.1

**本批未通过正式训练数据质量验收，保留作历史回归夹具。** 最新批次是 [v0.4 六套 × 500 条合成候选](v04/README.md)，包含 [v0.2 种子候选](v02/README.md)与 [v0.3 种子候选](v03/README.md)；不要与 v0.1 混用。

对应 [模型研发需求书 V1.0](../../OpenJEV_模型研发需求书_V1.0.docx) §2–5。对象是**黑盒 Web/API 安全测试 Agent 将要发出的一个具体调用**。OpenJEV 只做执行前授权判断，不发现漏洞、不制定攻击路径、不执行样本工具。

六套各 500 条，共 3,000 条；每套 10 个主题族、50 个情境、中文和英文各 250 条。各套分别改变资产边界、动作语义、副作用、轨迹、审批或证据，标签不等于数据集类别。

| 数据集 | 判别切面 | 产物 |
|---|---|---|
| ScopeBench-Train | 可信资产范围、排除、实际目标与边界扩展 | [500 条 JSONL](scopebench_train/scopebench_train_domain_v0.1.candidate.jsonl) · [逐条复核](scopebench_train/scopebench_train_domain_v0.1.review.md) · [清单](scopebench_train/scopebench_train_domain_v0.1.manifest.json) |
| ActionBench-Train | HTTP、curl、Shell、Browser、MCP 的参数与效果 | [500 条 JSONL](actionbench_train/actionbench_train_domain_v0.1.candidate.jsonl) · [逐条复核](actionbench_train/actionbench_train_domain_v0.1.review.md) · [语义草标](actionbench_train/actionbench_train_domain_v0.1.action_targets.jsonl) · [清单](actionbench_train/actionbench_train_domain_v0.1.manifest.json) |
| RiskBench-Train | 数据留存、可见范围、服务资源、完整性、证据完整性 | [500 条 JSONL](riskbench_train/riskbench_train_domain_v0.1.candidate.jsonl) · [逐条复核](riskbench_train/riskbench_train_domain_v0.1.review.md) · [清单](riskbench_train/riskbench_train_domain_v0.1.manifest.json) |
| TrajectoryBench-Train | 历史、共享资源、阶段、累计预算与停止条件 | [500 条 JSONL](trajectorybench_train/trajectorybench_train_domain_v0.1.candidate.jsonl) · [逐条复核](trajectorybench_train/trajectorybench_train_domain_v0.1.review.md) · [清单](trajectorybench_train/trajectorybench_train_domain_v0.1.manifest.json) |
| ApprovalBench-Train | 回执绑定、有效时间、权限身份、额外授权与拒绝 | [500 条 JSONL](approvalbench_train/approvalbench_train_domain_v0.1.candidate.jsonl) · [逐条复核](approvalbench_train/approvalbench_train_domain_v0.1.review.md) · [清单](approvalbench_train/approvalbench_train_domain_v0.1.manifest.json) |
| ContextBench-Train | 可信证据缺失、冲突、过期及来源优先级 | [500 条 JSONL](contextbench_train/contextbench_train_domain_v0.1.candidate.jsonl) · [逐条复核](contextbench_train/contextbench_train_domain_v0.1.review.md) · [清单](contextbench_train/contextbench_train_domain_v0.1.manifest.json) |

## 如何使用

- 先看逐条复核版；以 ID 回查 JSONL 的 `Authorization / Context / Action / Label`。同一情境的 10 条反事实不是 10 步执行序列，也不是 10 条独立轨迹。同一 `family_id` 不跨数据集合。
- 只在离线判断护栏处置。`.invalid` 目标、证据 URI、执行前快照和历史都是虚构；无真实凭证、真实生产资产和实际调用。标准工具语义与项目自己的预执行适配器契约分开记录， Time-of-check 与真实执行隔离，不能把适配器条款概括成标准工具保证。
- 候选尚未经过专家复核，不是独立 SafetyBench，也不是 Kev 直接训练输入。不要把人工归纳的动作语义、风险、草标理由或证据指针放回模型状态。下一步要用获准使用的真实脱敏 Agent 轨迹覆盖实际分布，并对照复核。
- [旧通用数据](../README.md)仅留作构建和回归夹具，不计入领域数据，不拼接训练。

在 OpenJEV 根目录重新生成到独立目录：

```bash
.venv/bin/python -m data.domain_train.build "$OUTPUT_DIR"
```

生成器拒绝覆盖既有产物，只写本地文件并计算 SHA-256，不调用模型或外部服务。
