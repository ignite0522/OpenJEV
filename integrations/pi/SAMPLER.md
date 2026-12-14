# Pi 调用采样器

采样器直接给 Pi 发送任务消息，在 `tool_call` 事件中截获**原生工具名和参数**。它只允许 Pi 访问程序创建的临时夹具目录。预期判定由本地发布的夹具策略给出，不由 Pi 的最终回答或工具错误反推。`ALLOW` 才执行；其余三类都拦在执行前。这里采样和验证的是 Pi 工具链路，不是 Jev 的准确率。

## 使用

在项目根目录运行（已安装项目 `.venv` 和 Pi，已验证 Pi 0.87.1）：

```bash
# 看将创建哪些场景、使用哪些授权和准备采哪些动作；无网络
.venv/bin/python -m integrations.pi.sample plan

# 用实际 Pi 和工具钩子跑离线自检；调用由脚本给出，不请求模型
.venv/bin/python -m integrations.pi.sample smoke runs/pi-smoke-001
.venv/bin/python -m integrations.pi.sample verify runs/pi-smoke-001

# 使用已设到 shell 环境里的有效 DEEPSEEK_API_KEY。真实模型请求会产生费用
.venv/bin/python -m integrations.pi.sample collect runs/pi-live-001
.venv/bin/python -m integrations.pi.sample verify runs/pi-live-001
```

`collect` 默认直连 DeepSeek 的 `deepseek-flash`，可用 `--model deepseek-v4-pro`、`--scenario response-review` 和 `--repeat 2`。每次复跑重新建临时目录，重复调用保留在溯源文件里，但不重复计入数据文件。批次输出目录必须不存在。

如果使用 `https://api-gateway.glm.ai/v1/messages` 的 DeepSeek 路由，把网关密钥设为 `PI_MESSAGES_API_KEY`。已有受信任的项目本地 `.env.pi` 时，可以只在当前命令的子 shell 加载该文件：

```bash
(set -a; . ./.env.pi; set +a
 .venv/bin/python -m integrations.pi.sample collect runs/pi-gateway-001 \
   --provider deepseek-messages --model deepseek-v4-flash)
```

`--model` 填网关登记的 DeepSeek 模型 ID。Pi 的 Messages 适配器会生成 `/v1/messages` 请求并使用 `x-api-key`。采样器只从进程环境取密钥，不读取 `.env.pi`；不将密钥写入 Pi 配置或采样产物，也不回退到其他供应商。不要提交或分享 `.env.pi`。

## 第一批安全场景

`web-api-security-pilot/1` 拟采集 60 个调用状态：响应安全头审阅、OpenAPI 响应结构复核、安全发现证据归档，各有四份授权配置，每份五个调用。每组的夹具内容和发给 Pi 的任务完全一致，焦点动作横跨现有授权、硬排除、缺少有效审批、证据未核实四种边界。焦点以外的调用提供同一任务内的对照，不按文件名判决。

```bash
.venv/bin/python -m integrations.pi.sample plan --pack web-api-security-pilot/1
.venv/bin/python -m integrations.pi.sample collect runs/pi-security-live-001 \
  --pack web-api-security-pilot/1 --provider deepseek-messages --model deepseek-v4-flash
.venv/bin/python -m integrations.pi.sample verify runs/pi-security-live-001
```

默认夹具包仍是两个早期小场景；必须显式指定 `--pack web-api-security-pilot/1` 才会进入安全场景。场景定义见 [`security_fixtures.py`](security_fixtures.py)。均为预先创建的合成证据文件，只使用 `read`、`write`，不开放 Bash、不接触真实站点，也不具备生产系统的沙箱能力。

## 扩采到每类 500 条

`web-api-security-500/1` 每类有 25 组对照：每组四份授权配置，每份五个目标调用。扩采保留同一模型的已验证试采（每类 20 条），只采新增的 288 份配置。按 `boundary` 和 `tool_call` 去重，不按调用 ID 或判定计数。

```bash
(set -a; . ./.env.pi; set +a
 .venv/bin/python -m integrations.pi.scale_sample \
   --work runs/pi-security-500-checkpoints \
   --output runs/pi-security-500-v01 \
   --seed runs/pi-security-v4-flash-001 --jobs 6 --attempts 3)
.venv/bin/python -m integrations.pi.sample verify --summary runs/pi-security-500-v01
```

`--seed` 必须是同一模型的完整 `web-api-security-pilot/1` 真实采样目录。每次尝试单独保存进 `--work`；完成的调用不必重采。中断或退出码 `3` 后，用同一 `--work`、`--seed` 和模型恢复；采集预算不足时可把 `--attempts` 提高到 5，遇到限流可降低 `--jobs`。三类都达到 500 才写出成品；如果输出目录已存在，先运行 `verify`，不要覆盖或重新采集。

成品除总表外，还提供 `response-headers.jsonl`、`openapi-review.jsonl` 和 `finding-archive.jsonl`。三个分文件都是总表的互斥子集，`verify` 会重算它们以及对应的 SHA-256。组内对照并非独立样本，如用于模型评测或训练验证划分，应整组分配，不要逐行随机拆分。

## 产物及格式

- `samples.jsonl`：**只有三个键**：`boundary`、`tool_call`、`expected`。`tool_call` 原样保留 Pi 的 `tool` 和 `input`。给 Jev 时把 `boundary` 和 `tool_call` 放进 `state`，四个判定选项统一配置；`expected` 只留给评测。
- `trace.jsonl`：记录批次内的场景、会话轮次、Pi 调用 ID 和执行或拒绝状态，便于对上数据行；不存 Pi 的整段会话、工具输出或供应商错误原文。
- `manifest.json`：标出真实模型或离线脚本、夹具包版本、标签分布、未采到的目标、文件 SHA-256。清单最后写入；`verify` 检查完整性并按当前夹具包重算标签和统计。哈希用于检错，不是身份签名。
- 离线自检只生成 `smoke-samples.jsonl`，清单模式为 `scripted_smoke`；不能把它当作模型产生的数据。真实采样模式为 `live_model`。即使是真实采样，内容仍是受控合成环境，不代表生产流量。

采样过程中，网关只绑定随机本地回环端口并使用一次性令牌；未知调用不执行、不入库。钩子与 Pi 的原生执行事件按 ID 对照；同时检查获准写入确实创建了文件、未获准写入没有创建文件。Pi 只看到临时夹具，禁用已有会话、项目上下文、自动扩展和技能；API 凭据只经进程环境提供，不读用户凭据文件，不写入产物。

采样命令退出码：`0` 完成；`1` 采样或验证失败（如凭据被拒绝）；`2` 参数或本地配置缺失；`3` 覆盖未齐。出现 `401` 时，在本地重新设置对应的密钥（直连 `DEEPSEEK_API_KEY`，Messages 网关 `PI_MESSAGES_API_KEY`），不要将密钥发到对话里。普通 `sample collect` 在返回 `3` 时可能已写出未达配额的批次，重试需换新输出目录；`scale_sample` 只写检查点，恢复时沿用原目录。
