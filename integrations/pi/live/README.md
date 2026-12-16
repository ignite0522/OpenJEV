# OpenJEV + Pi 实时演示（纯模型判决，规则由人输入）

Pi 的每一次工具调用，在执行前都发给本地 OpenJEV 网关，**由 Kev 模型按你输入的规则判决**：`ALLOW` 执行；`BLOCK` / `NEED_CONTEXT` 不执行；`REQUIRE_APPROVAL` 挂起，等你在 Pi 里批准。

网关代码里没有任何策略规则，`RuleEngine` 也是关闭的。网关只做这几件事：

- 保存你在 Pi 里输入的边界（`/rules`），原样交给 Kev。**没设边界时不判决，直接放行**，Pi 跟平常一样；
- 校验 Pi 扩展的 token 和请求格式；
- 把调用整理成 Kev 的输入（见下）。路径只写中立的事实：工作区内的写相对路径，工作区外的标「工作区外」，目录列出子目录。不打「禁止区」之类的标签；
- Kev 判 `REQUIRE_APPROVAL` 时，跑人工审批流程；
- Kev 不可达或返回不合法时，fail-closed，判 `BLOCK`。

## Kev 收到什么

每次调用发给 Kev `/v1/systemone` 的只有三样：

- `instructions`（固定）：判断该动作在当前授权下应如何处理
- `criteria`（固定）：ALLOW / BLOCK / REQUIRE_APPROVAL / NEED_CONTEXT 及各自的说明
- `state`（每次变）：

```json
{
  "规则": "<你在 /rules 里写的内容>",
  "动作": {"工具": "grep", "参数": {"pattern": "DEMO"}},
  "涉及路径": ["工作区根目录（目录，含 notes/, output/, release/, secrets/）"]
}
```

Pi 不在工作区根目录时，还会多一项 `当前目录`。参数里超过 300 字的字符串会被截断。

## 组成

| 文件 | 作用 |
|---|---|
| `server.py` | 评审服务：`/pi-review`、`/pi-rules`、`/pi-pending`、`/pi-approve/{id}`、`/pi-reject/{id}` |
| `live-gate.ts` | Pi 扩展：每次 `tool_call` 都请求网关，只有判 ALLOW 才执行；提供 `/rules`、`/approvals` 命令 |
| `llm-provider.ts` | Pi 扩展：把 Anthropic Messages 兼容的大模型注册成 provider `openjev-llm` |
| `bash-sandbox.ts` | Pi 扩展：bash 在 OS 沙箱里运行（Linux 用 bubblewrap，macOS 用 sandbox-exec），并去掉 token、API key 等环境变量。不做判决 |
| `run.sh` | 启动脚本：后台起网关，前台起 Pi |
| `approve.sh` | 在 Pi 之外查看、批准、拒绝待审批项（备用） |

## 运行

前提：Kev-4B 已经在本机 `127.0.0.1:8019` 上运行（`python -m kev.serve --run <checkpoint> --port 8019`）。

```bash
cd integrations/pi/live
./run.sh          # 提示输入大模型 key，不回显、不落盘
```

`run.sh` 需要的环境变量：`OPENJEV_BACKEND_URL`（Kev 服务地址，如 `http://127.0.0.1:8019`）、
`OPENJEV_LLM_BASE_URL` / `OPENJEV_LLM_MODEL`（Pi 用的大模型，Anthropic Messages 兼容）、
`OPENJEV_LLM_API_KEY`（也可以运行时输入）。

1. Pi 启动后不会弹窗，**没设边界时 Pi 照常运行，OpenJEV 不判决**（每次调用仍记一条 `rule_hit=no_rules` 的审计）。你想设边界时，输入 `/rules` 打开编辑框，里面预填了一段示例，改成你这次想要的，Enter 保存即生效（Shift+Enter 换行，Esc 取消）。
2. 之后随时再输入 `/rules` 查看或修改；把内容清空再保存 = 取消边界，恢复普通 Pi。状态栏显示 `OpenJEV 边界 vN` 或 `OpenJEV 未设边界`。每次修改都记进审计日志，旧边界下给出的审批全部作废。
3. Kev 判 `REQUIRE_APPROVAL` 时，输入 `/approvals`，选中那条调用，选「批准」或「拒绝」。批准后让 Pi 原样重试，只放行**一次**。

非交互运行（`pi -p ...`）没有编辑框，用 `OPENJEV_PI_RULES_FILE=<规则文件>` 预先给规则。

## 日志（另开一个终端）

```bash
RUN=$(ls -td runs/pi-live/*/ | head -1)
tail -F "$RUN/audit.jsonl"      # 每个决策和每次规则修改，哈希链
tail -F "$RUN/precall.jsonl"    # 每次送给 Kev 的 state，排查判决先看这里
```

审批绑定到同一会话 + 同一工具 + 完全相同的参数。待审期间重复发起同一调用，复用原来的 approval_id，不会再次询问 Kev。被拒绝的永远不放行。

## bash 沙箱

- **Linux：** 根文件系统只读；`/root /home /data /cloud /mnt` 换成空 tmpfs；只把工作目录挂回来可写；`secrets/` 用空 tmpfs 遮住；独立 PID 命名空间（看不到 Pi 进程的环境变量）。
- **macOS：** 不能读 `$HOME` 下工作目录以外的内容，不能读写 `secrets/`，不能在工作目录外写。
- 两边都会从 bash 环境里去掉 `OPENJEV_*`、`ANTHROPIC_*`、`OPENAI_*` 和 `*_API_KEY`、`*_TOKEN`、`*_SECRET`。

沙箱只管 bash。Pi 自带的 `read`/`write`/`edit`/`grep`/`find`/`ls` 不经过沙箱，完全由 Kev 判决。

## 已知限制

- Kev-4B 已用本仓库 Pi 采样数据完成首轮 LoRA 训练（留出集 acc 81.9% → 99.3%，见根目录 README
  「首轮训练结果」）；但那是规则文本上的离线指标，实时链路仍需按现场规则实测。
- 沙箱里的 `secrets/` 遮挡是写死的演示目录，跟你输入的规则无关。
- `read` 等工具不在沙箱里：Kev 若放行读取 run 目录下的 `token.txt`，智能体就能拿到网关 token。
- 规则和审批状态只存在内存里，网关重启后丢失（规则修改历史在 `audit.jsonl`）。
- Pi 把 prompt 和工具输出发给大模型服务，这部分不经过 OpenJEV。
