# JevInfer 借鉴评估 v1.0

> 目标：评估 ChainReactor 开源的 `chainreactors/JevInfer` 推理栈，判断哪些代码/模式可被 OpenJEV 借鉴复用，并记录已落地的改动。
> 依据：`OpenJEV_模型研发需求书_V1.0.docx`、`docs/02_OpenJEV工程化方案_v0.1.md`、`docs/05_工程交付规划_v1.0.md`
> 源仓库：`github.com/chainreactors/JevInfer`（创建 2026-10-30，末次推送 2026-11-27，Python，Apache-2.0）
> 日期：2026-12-11

## 1. 一句话结论

JevInfer 是 Facader-Heisen（护栏模型 "System One"）的**推理加速栈**，不是模型本身——权重、训练、数据、prompt 协议一律未开源。它通篇是**进程内引擎适配**（SGLang `Engine` / vLLM `LLM` / PyTorch overlay）下的 NVFP4/FP8 混合精度量化，**没有任何 HTTP 推理服务/客户端代码**。

→ 我们原本想从它"借 HTTP 推理代码"的预期**落空**：我们要的 HTTP 推理服务（`/v1/systemone`、bearer 鉴权、批调度、prefix 复用、CUDA graph）**Kev 栈自己就有**（`kev/serve.py`，Apache-2.0，比 JevInfer 给的更全）。真正值得搬的是另外几块工程**模式**，已落地其中两块。

## 2. 它到底是什么

| 维度 | 内容 |
|---|---|
| 定位 | "Fuel for inference" —— 在 SGLang / vLLM / PyTorch 里跑 NVFP4/FP8 混合精度的推理加速层 |
| 目标硬件 | NVIDIA GB10（DGX Spark）+ RTX 5090 D（SM120），CUDA 13，Python 3.12 |
| 目标模型 | 稠密 Qwen3.5-9B，工作负载限定为 **final-token candidate scoring**（batch=1） |
| 性能 | 对比 BF16：延迟约 137ms→52ms（**2.4~3.6×**），精度掉约 1pp（76.4%→74.7%） |
| 核心玩法 | NVFP4 W4A4 投影 + FP8 KV + 候选 token-only 读出 + 钉死版 CUTLASS GEMM + `fissile quantize` 量化工具 |
| 刻意取向 | 强制 `max_running_requests=1`、禁 overlap schedule，追求**单请求 bitwise 可复现**——与 HTTP 多租户服务是相反方向 |
| 许可 | Apache-2.0（置于 `licenses/` 目录；根目录无 `LICENSE` 文件，故 GitHub API 的 `license` 字段显示 `null`）+ NVIDIA BSD-3 第三方件 |

## 3. 关键发现

### 3.1 对主线的印证
它的工作负载签名暴露了 System One 的服务形态：一个稠密 Qwen3.5-9B，推理时只对**候选 token 集合**做 final-token 读出打分（`sglang-candidates` 后端，logprobs 在候选集内归一化）。这与 Kev 栈的 **pointer-head / 候选读出**决策架构**完全同型**——印证 OpenJEV "复用 Kev 决策模型栈"的主线方向正确：我们再造的是同类东西，只是交付面更宽（决策服务 + 执行网关 + 审计），而非卖 9B+GB10 的混合精度推理。

### 3.2 它给不了的
- 模型权重（未公开）
- System One 的 prompt / 协议细节
- 训练管线
- 任何 HTTP 服务/客户端（搜索 `http / fastapi / uvicorn / openai / localhost` 全部零命中）

## 4. 值得借鉴的四块（2 已落地 / 2 候选）

| # | 来源 | 内容 | 状态 |
|---|---|---|---|
| ① | `src/fissile/backends/registry.py` | **显式后端注册表** `BackendSpec`：能力与必填参数前置声明、引擎懒加载 | ✅ 已落地 |
| ② | `backends/contracts.py` 的 `CheckedSession` 思路 | **API 边界契约校验**：对远端响应做类型/完整性校验，调用方拿到 typed error 而非深层 KeyError | ✅ 已落地（HTTPBackend） |
| ③ | `backends/contracts.py` | **engine-free 打分契约**：`ScoringSession` Protocol + frozen `Score` dataclass，把"打分接口"与具体引擎彻底解耦 | ⬜ 候选 |
| ④ | `examples/score_sglang.py` | **评测输出纪律**：输入完整性守卫（`prompt_tokens != len(input_ids)` 即判定"输入被篡改"报错）+ 输出文件 `open("x")` 拒绝覆盖 + 逐条 `elapsed_ms` | ⬜ 候选 |

> 不借鉴：NVFP4/FP8 量化、CUTLASS GEMM、GB10/SM120 provider、`fissile quantize`——这些是"把 9B 跑得快"的硬件胶水层，与 OpenJEV 当前 4B/CPU-stub/内网 docker 的交付场景无关，且强绑 CUDA 13 + 特定卡。需要时再评估。

## 5. 已落地改动（`openjev/model.py`）

### 5.1 ① 显式后端注册表（借鉴 `registry.py` 的 BackendSpec 模式）
把 `build_backend` 从 if-else 升级为显式注册表：

- `BackendSpec`（frozen dataclass，`model.py:199`）：`name / cls / description / required` 前置声明；`build()` 校验必填参数，并**按构造函数签名过滤 kwargs**（`inspect.signature`，`model.py:216`），避免 service 层把 A 后端的参数误传给 B 后端的构造函数。
- `_BACKENDS` 注册表 + `register_backend()`（`model.py:220-237`）：登记 `stub / policy / kev / http / remote` 五个后端（`kev` 必填 `run`，`http`/`remote` 必填 `base_url`）。
- `describe_backends()`（`model.py:240`）：供 CLI / 文档列出可用后端及其必填项。
- `build_backend()`（`model.py:244`）：未知后端名报错时列出 available 列表，便于排错。
- 引擎懒加载：`torch` / `httpx` 在各后端构造时才 `import`，后端发现不会拉起 CUDA。

### 5.2 ② HTTPBackend 契约校验（借鉴 CheckedSession 思路）
`HTTPBackend.predict`（`model.py:162-181`）在 API 边界对远端响应做三重校验，远端行为异常时抛 **typed RuntimeError** 而非深层 KeyError：
1. 响应结构不符 → `remote ... violated the scoring contract`（捕获 `KeyError/TypeError/ValueError`）。
2. 缺少某个 criteria 的概率 → `returned no probability for [...]`。
3. 概率含 NaN/Inf → `returned nonfinite probabilities`。

### 5.3 `trust_env` 开关修复（环境坑，顺手修）
`HTTPBackend.__init__`（`model.py:149-159`）：`httpx.Client` 默认 `trust_env=True` 会在存在全局 SOCKS/HTTP 代理环境变量时**于构造阶段直接崩溃**——意味着在全局代理环境下起 `openjev serve --backend http` 会挂。决策端点通常在内网/localhost，故**默认 `trust_env=False`**，并留 `OPENJEV_HTTP_TRUST_ENV=1` 开关走系统代理。已冒烟验证：注册表与 HTTPBackend 构造正常。

## 6. 许可与合规

- JevInfer 为 **Apache-2.0**（`licenses/Apache-2.0.txt`），借鉴其**设计模式/接口形状**（注册表、契约校验）无版权问题；本仓库未复制其源码文件，均为按模式自研实现，并在 docstring 注明"borrowed from JevInfer's ... pattern"。
- 第三方件含 NVIDIA BSD-3（`licenses/BSD-3-Clause-NVIDIA.txt`）、`_vendor/tensorfold`(MIT) 等——**仅在我们将来直接引入其量化内核时**才需连同其 NOTICE/THIRD_PARTY_NOTICES 一并携带；当前未引入，无义务。

## 7. 后续建议

1. **候选 ③（打分契约 Protocol）**：当 OpenJEV 需要支持 >2 种推理后端（如 sglang-candidates 直连）时，再把 `Backend` 抽成显式 `Protocol` + frozen 结果 dataclass，收敛各后端返回值形状。当前三后端（stub/kev/http）尚不值得这层抽象。
2. **候选 ④（评测输出纪律）**：并入 SafetyBench 评测脚本——输出文件拒绝覆盖（`open("x")`）、逐条记录 `elapsed_ms`、对"输入被静默改写"设硬守卫。属评测可信度加固，优先级中。
3. **对照评测通道**：若将来拿到 Facader-Heisen 可访问端点，`HTTPBackend` 打的 `/v1/systemone` 契约与其 candidate-scoring API 形状对得上，指过去即可做对照——无需额外适配层。

---
*关联：`docs/02_OpenJEV工程化方案_v0.1.md`（主线：复用 Kev 决策栈）、`openjev/model.py`（后端注册表与 HTTPBackend 实现）。*
