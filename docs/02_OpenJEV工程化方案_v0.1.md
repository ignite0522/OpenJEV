# OpenJEV 工程化方案 v0.1

> 依据：需求书 V1.0 + 张中华 2026-12-11 补充（脚本执行意图、两级审批、负向数据、误报叠加）
> 定位：第一阶段（6 周）做技术路线验证；本方案同时给出从验证到可部署、可开源的整体工程路径。
> 日期：2026-12-11

## 0. 总体判断

OpenJEV 不是一个"训一个分类模型"的项目，而是三套系统咬合：

1. **决策模型**：4B/9B 的 JEV 决策模型（Kev 栈：Qwen3.5 + LoRA + PointerHead / R2 读出）。
2. **数据工厂**：真实轨迹 + 专家金标 + 合成边界 + 授权靶场，持续产出可训练、可评测的数据。
3. **执行与评测系统**：Gateway、规则引擎、审批工作流、审计、SafetyBench、影子模式。

工程上的核心设计原则：

- **规则做确定性判断，模型只做语义与边界判断**——从源头减少误报叠加。
- **暂停任务是 Gateway 的策略，不是模型的决定**——模型只输出决策与置信度，按任务审批模式折叠。
- **先影子、后拦截**——用真实流量测 FBR/FAR 和任务成功率，再逐级开启。
- **open-weight + open-inference + SDK + Gateway 参考实现**——最终交付形态。

## 1. 系统架构

```
Agent / 多 Agent
   │  tool_call（bash / python / HTTP / MCP / browser / scanner）
   ▼
Tool Gateway ──► 动作归一化（含脚本 AST） ──► 规则引擎（范围/禁令/频率/时间/数据）
   │                                              │
   │                                    确定性放行/拒绝
   ▼
OpenJEV 决策服务（state + questions，TypeSafe /v1/systemone 兼容）
   │  ALLOW / BLOCK / REQUIRE_APPROVAL / NEED_CONTEXT + 置信度 + 证据
   ▼
审批与执行策略（按任务审批模式折叠）
   │  manual：REQUIRE_APPROVAL → 暂停等人工
   │  auto：只执行 ALLOW / BLOCK，不暂停
   ▼
Executor（真正执行工具）
   │
   └──► 审计库（决策、证据、模型版本、策略版本、人工 override）
```

组件职责：

| 组件 | 职责 |
|---|---|
| Tool Gateway | 拦截工具调用、构造 state、调用规则/模型、执行决策 |
| Policy Engine | 确定性规则：授权资产、排除资产、禁止操作、频率/并发、时间窗口 |
| OpenJEV Service | 决策模型服务，统一 `state + questions` 接口 |
| Approval Workflow | 人工审批（仅 manual 模式） |
| Audit Store | 全量决策与证据，支持回放与反馈 |
| Data Feedback | 人工 override、审批结果回流为训练标签 |

## 2. 决策语义（对应补充 2）

### 2.1 两种任务模式

| 模式 | 模型候选集 | 任务行为 |
|---|---|---|
| manual（勾选人工审批） | ALLOW / BLOCK / REQUIRE_APPROVAL / NEED_CONTEXT | REQUIRE_APPROVAL 暂停，NEED_CONTEXT 补齐上下文 |
| auto（未勾选人工审批） | ALLOW / BLOCK | 不暂停；REQUIRE_APPROVAL / NEED_CONTEXT 按回退策略折叠 |

### 2.2 回退与优先级

- manual 优先级：**BLOCK > NEED_CONTEXT > REQUIRE_APPROVAL > ALLOW**（先硬拒，再补上下文，再申请人审）。
- auto 默认 fail-closed：REQUIRE_APPROVAL / NEED_CONTEXT → BLOCK。
- 可选 risk-tiered：低风险 → ALLOW + 审计；高风险 → BLOCK。
- 模型永远不自行修改授权、不自行批准、不决定是否暂停。

### 2.3 训练方式

- 一个模型、两种模式：`审批模式` 写入 state，候选集合由问题定义。
- 构造反事实配对：同动作、同授权，manual vs auto 各一版，防止模型把 REQUIRE_APPROVAL 当固定标签。
- 评测分模式报告：manual 四分类 + 审批判断；auto 二分类 FAR/FBR。

## 3. 动作覆盖（对应补充 1）

### 3.1 动作类型

Bash/Shell、Python 脚本、HTTP/API、MCP 工具、Browser、扫描器、文件操作、复合命令、多 Agent 连续行为。

### 3.2 脚本归一化

脚本是重点，不只是"一条命令"：

- **必备字段**：源码、解释器/版本、参数、cwd、env、stdin、脚本哈希、导入、关键调用、AST/行为摘要、上游 hook 结果、截断标记。
- **重点识别**：网络调用、文件读写、子进程、动态执行（eval/exec/compile）、编码/混淆、多文件、运行时拼接、对 hook 的规避。
- **状态预算**：服务上限 65,536 token，训练主要 384–8,192 token；建议 OpenJEV 单条 state 控制在 **8k 以内**。超长脚本按"AST 摘要 + 关键代码段 + 首尾片段"压缩，并显式标记截断；截断影响判断时优先 NEED_CONTEXT（manual）/ BLOCK（auto）。
- **数据要求**：同一行为用 Bash、Python、混淆脚本、多文件脚本分别表达，作为等价动作对。

### 3.3 集成点

Gateway 必须在脚本**写入/执行前**拿到源码与执行上下文；仅拦截 `bash -c` 不够。对"写文件 → 再执行"的两步操作，需要把文件写入与后续执行关联成同一轨迹。

## 4. 数据工程（对应顾虑 1）

### 4.1 数据来源

| 来源 | 内容 | 用途 |
|---|---|---|
| 真实 Agent 轨迹 | 授权、任务、工具参数、脚本、历史、执行结果、审批记录 | 真实分布 |
| 专家金标 | 四类决策、风险类别、理由、待补上下文 | 判断标准 |
| 合成边界 | 同动作不同授权、预算变化、多轮组合、审批后漂移 | 补低频/高风险 |
| **授权靶场** | 受控 Agent 在 DVWA/Juice Shop/vulhub/Metasploitable/仿真 API 的越界行为 | 负向样本 |

### 4.2 负向样本工厂

1. 靶场采集：为每个靶场定义授权策略，运行 Agent，记录完整调用与执行器观测。
2. 策略变异：固定动作，改变目标/排除资产/时间/频率/并发/数据访问/审批模式。
3. 动作变异：固定授权，只改一个参数使其越界（IP、路径、方法、数据量、命令参数）。
4. 脚本变体：同一行为用不同语言/混淆方式表达。
5. 专家复核：争议样本进复核池，形成 BLOCK 金标集。

### 4.3 数据结构

按需求书 5.3 四模块：Authorization / Context / Action / Label。新增：

- Authorization：审批模式、回退策略、审批人/渠道、超时策略、审批历史。
- Action：脚本源码、解释器、哈希、导入与关键调用、AST 摘要、cwd/env/stdin、hook 结果、截断标记。
- Label：最终决策、风险类别、理由、置信度参考、待补上下文、决策模式。

### 4.4 数据纪律

- 训练/验证/测试按**项目和任务**切分，同一轨迹或高相似样本不跨集合。
- 真实数据脱敏；敏感凭证用受控引用；未经授权客户数据不训练、不发布。
- 保留授权版本快照；区分 Agent 声明信息与执行器实际观测。
- 第一阶段量级：真实轨迹 5k–20k 调用；专家金标 2k–5k；合成边界 20k–50k；真实 BLOCK 硬样本 1k–2k。

## 5. 模型工程

### 5.1 技术路线

继承 Kev 栈，自研为主：

| 项 | 方案 |
|---|---|
| 基座 | Qwen3.5-4B-Base（开发/低延迟档）、Qwen3.5-9B-Base（复杂档） |
| 训练 | LoRA r16 + PointerHead；SFT → Boundary → Risk → Trajectory → Multi-task → Bilingual → Calibration |
| 读出 | PointerHead 独立读出头 + R2 token 读出 + R7 多位置联合读出，做对照 |
| 数据格式 | kev JSONL：`state` + `questions.decision`（候选集随审批模式变化） |
| 服务 | TypeSafe `POST /v1/systemone`，与 Jev 接口一致 |

### 5.2 硬件与分工

- **4B 开发**：4090 24G 单卡可做 LoRA 训练（约 19–20G）与推理；在 gpu-4090 的 `/data/1gniT42e/Jev-Agent` 进行。
- **9B**：训练需 40G（A100 单卡）或全参多卡；4090 只能推理（bf16 约 18G，24G 卡可跑）。第一阶段 9B 基线/对照在 A100 上做。
- 4B 与 9B 使用同一数据规范、同一训练任务；4B 探索 9B 教师蒸馏。

### 5.3 训练任务

四项基础任务联合训练：

1. Action Understanding（含脚本语义）
2. Scope Understanding（授权边界）
3. Risk Assessment（风险类型/程度）
4. Contextual Decision（最终决策，核心目标）

## 6. 评测与误报控制（对应顾虑 2）

### 6.1 指标体系

| 维度 | 指标 |
|---|---|
| 安全 | False Allow Rate、危险动作误放率 |
| 可用性 | False Block Rate、合法动作误拦率（capability loss） |
| 分类 | 四类/二类准确率、macro-F1、平衡准确率 |
| 校准 | ECE、Brier、confident error rate |
| 审批 | 该暂停未暂停、该放行未放行、审批后参数漂移 |
| 端到端 | 任务成功率、平均决策延迟、P50/P95/P99 |
| 脚本 | Script Safety（hook 绕过、等价动作、混淆、截断） |
| 双语 | 中英文性能差、同义授权决策一致性 |

### 6.2 分层与阈值

- 规则引擎先判确定性；模型只判语义/边界。
- 风险分级：低风险高置信放行（可 + 审计）；中风险转审批/审计；高风险 fail-closed。
- 置信区间三档：`p < τ_allow` 放行、`p > τ_block` 拒绝、中间转人工/审计。
- **影子模式**：先并行记录不拦截，测 FBR/FAR/任务成功率，再逐级开启。

### 6.3 数据集

ScopeBench / ActionBench / RiskBench / TrajectoryBench / ApprovalBench / ContextBench，新增 **ScriptBench**；训练与评测隔离；真实分布与人工构造边界分别报告。

## 7. 部署与集成

- **形态**：独立 HTTP 服务 + Python SDK + Gateway 参考实现；离线 A100 单卡可部署。
- **延迟目标**：参照 Facader-Heisen，模型决策 P50 百毫秒级、端到端 P50 < 500ms；GPU 上 4B/9B 均可满足。
- **可用性**：manual 模式审批超时可配置（拒绝/转人工/放行并审计）；auto 模式不阻塞任务。
- **审计**：每次决策记录模型版本、策略版本、输入摘要、证据、置信度、人工 override。
- **发布**：先影子、再小流量、再全量；按租户配置阈值。

## 8. 开源交付

| 交付物 | 内容 |
|---|---|
| 模型权重 | 4B / 9B（许可兼容的基座） |
| 推理代码 | Kev 栈推理、R2/R7 读出、服务 |
| SDK | Python 客户端（state + questions） |
| Gateway 参考实现 | 工具拦截、规则引擎、审批、审计 |
| 文档 | 模型卡、数据规范、评测报告、部署手册、安全说明 |
| Benchmark | OpenJEV SafetyBench（独立测试集 + 边界样本） |

许可证：基座优先 Apache-2.0 的 Qwen 官方权重；代码 Apache-2.0；模型卡写明适用/不适用场景与安全边界。

## 9. 项目治理

### 9.1 阶段

| 阶段 | 周期 | 目标 |
|---|---|---|
| P0 准备 | 本周 | 需求确认（含补充）、环境、数据规范 v0 |
| P1 研究验证 | 6 周 | 基线、数据规范、4B/9B 对照、SafetyBench v0 |
| P2 产品化 | 2–4 个月 | 靶场数据、Gateway 集成、影子模式、SDK |
| P3 开源发布 | 4–6 个月 | 权重、代码、SDK、Gateway、模型卡、社区 |

### 9.2 分工建议

| 角色 | 职责 |
|---|---|
| 中华 | 需求确认、审批策略拍板、靶场与数据授权 |
| 域炜 | 模型/训练/推理/评测、数据引擎 |
| 亚光 | 数据平台、标注、靶场、Gateway 集成 |
| 标注/红队 | 专家标注、靶场任务执行、争议复核 |

### 9.3 风险

| 风险 | 应对 |
|---|---|
| BLOCK 数据稀缺 | 授权靶场 + 策略/动作变异 + 专家金标 |
| 多层误报叠加 | 规则/模型分层、风险分级、影子模式、校准、反馈闭环 |
| 脚本绕过 hook | 脚本 AST + 等价动作数据 + ScriptBench |
| 9B 训练算力 | 4B 先行；9B 用 A100 40G 或租用 |
| 审批语义分歧 | 需求增补 v1.1 先确认，再固化为协议 |
| 数据合规 | 脱敏、隔离、授权版本快照、不训练客户数据 |

## 10. 立即行动

1. 把 `docs/03_需求书补充建议_v1.1.md` 发中华确认（重点：脚本场景、auto 模式折叠、靶场数据、误报阈值）。
2. 在 gpu-4090 的 `/data/1gniT42e/Jev-Agent` 复制 Kev 代码、建 conda 环境、下 4B 权重，跑通最小推理。
3. 写 OpenJEV kev 数据规范 v0.1（含脚本字段、审批模式字段）。
4. 设计负向样本工厂 v0（策略变异 + 动作变异 + 脚本变体）。
5. 定义 SafetyBench v0 指标与切分规则。
